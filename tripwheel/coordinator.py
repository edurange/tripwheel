#!/usr/bin/env python3
# tripwheel/coordinator.py

"""Registration of plans and services across coordination drivers."""

import collections.abc
import dataclasses
import typing

from tripwheel.driver import (
    ActionInapplicable,
    AdvancementResult,
    CoordinationResult,
    DEFAULT_OBSERVATION_BUFFER_SIZE,
    ExecutionOperationError,
    InputKey,
    ObservationSubscription,
    PlanExecutionID,
    SerialDriver,
    TransitionCompleted,
)
from tripwheel.effect import PlanEffect
from tripwheel.exceptions import TripwheelBaseException
from tripwheel.plan import Plan, PlanAction, PlanArc, PlanNodeID
from tripwheel.references import (
    CoordinatorID,
    CoordinatorKey,
    DriverHandle,
    DriverID,
)
from tripwheel.scheduler import FIFOScheduler
from tripwheel.service import Service, ServiceDefinition
from tripwheel.util.immutable_mapping import ImmutableMapping
from tripwheel.util.proposition import LogicalContext

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-26T15:01:17+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class DriverIDUnavailableError(TripwheelBaseException):
    """A driver identifier is reserved or already registered."""


class CoordinatorIDUnavailableError(TripwheelBaseException):
    """A coordinator identifier has already been allocated."""


class SchedulingNotConfiguredError(TripwheelBaseException):
    """The coordinator has no configured scheduler."""


class SchedulingConfigurationError(ValueError, TripwheelBaseException):
    """A scheduled turn must have a positive evaluation bound."""


class DriverAlreadyManagedError(TripwheelBaseException):
    """The same driver instance is already managed by this coordinator."""


class DriverHandleNotFoundError(TripwheelBaseException):
    """Driver handle does not identify a managed driver."""


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class SchedulingTurnResult(CoordinationResult[CoordinatorKey]):
    evaluated: tuple[CoordinatorKey, ...] = ()


class Coordinator:
    """Register plan executions and services under one management scope."""

    _next_id_number: typing.ClassVar[int] = 0
    _allocated_ids: typing.ClassVar[set[CoordinatorID]] = set()

    _id: CoordinatorID
    _drivers: dict[DriverID, SerialDriver]
    _services: dict[CoordinatorKey, Service]
    _next_driver_number: int
    _scheduler: FIFOScheduler | None
    _input_change_subscriptions: dict[DriverHandle, ObservationSubscription]
    _scheduled_turn_in_progress: bool

    def __init__(
        self,
        *,
        coordinator_id: CoordinatorID | None = None,
        scheduler: collections.abc.Callable[[], FIFOScheduler] | None = None,
    ) -> None:
        scheduler_instance = None
        if scheduler is not None:
            scheduler_instance = scheduler()
        selected_id = coordinator_id
        if selected_id is None:
            while True:
                selected_id = CoordinatorID(
                    f"coordinator-{Coordinator._next_id_number}"
                )
                Coordinator._next_id_number += 1
                if selected_id not in Coordinator._allocated_ids:
                    break
        if selected_id in Coordinator._allocated_ids:
            raise CoordinatorIDUnavailableError(selected_id)
        Coordinator._allocated_ids.add(selected_id)
        self._id = selected_id
        self._drivers = {}
        self._services = {}
        self._next_driver_number = 0
        self._scheduler = scheduler_instance
        self._input_change_subscriptions = {}
        self._scheduled_turn_in_progress = False

    @property
    def id(self) -> CoordinatorID:
        return self._id

    def add_driver(
        self,
        factory: collections.abc.Callable[[], SerialDriver] = SerialDriver,
        *,
        driver_id: DriverID | None = None,
    ) -> DriverHandle:
        selected_id = driver_id
        if selected_id is None:
            while True:
                selected_id = DriverID(f"driver-{self._next_driver_number}")
                self._next_driver_number += 1
                if selected_id not in self._drivers:
                    break
        if selected_id in self._drivers:
            raise DriverIDUnavailableError(selected_id)
        driver = factory()
        for managed_driver in self._drivers.values():
            if driver is managed_driver:
                raise DriverAlreadyManagedError(selected_id)
        self._drivers[selected_id] = driver
        handle = DriverHandle(self.id, selected_id)
        if self._scheduler is not None:
            self._input_change_subscriptions[handle] = (
                driver.subscribe_observations()
            )
            self._scheduler._watch_driver(
                handle, driver.subscribe_observations()
            )
        return handle

    def add_plan[TVAL](
        self,
        plan: Plan,
        context: LogicalContext[TVAL] | None = None,
        *,
        execution_id: PlanExecutionID,
        driver: DriverHandle | None = None,
        apply_effect: typing.Callable[[PlanEffect], None] | None = None,
        input_keys: collections.abc.Iterable[InputKey] = (),
        track_applicability: bool = False,
    ) -> CoordinatorKey:
        selected_handle, selected_driver = self._select_driver(driver)
        selected_driver.create_execution(
            execution_id,
            plan,
            context,
            apply_effect,
            input_keys,
            track_applicability=track_applicability,
        )
        reference = (selected_handle, execution_id)
        if self._scheduler is not None:
            self._scheduler._admit(reference)
        return reference

    def add_service[TVAL](
        self,
        definition: ServiceDefinition,
        context: LogicalContext[TVAL] | None = None,
        *,
        execution_id: PlanExecutionID | None = None,
        driver: DriverHandle | None = None,
        apply_effect: typing.Callable[[PlanEffect], None] | None = None,
        input_keys: collections.abc.Iterable[InputKey] = (),
        track_applicability: bool = False,
    ) -> Service:
        selected_handle, selected_driver = self._select_driver(driver)
        selected_id = execution_id
        if selected_id is None:
            selected_id = PlanExecutionID(definition.id.value)
        service = Service(
            definition,
            selected_driver,
            selected_id,
            context,
            apply_effect,
            input_keys,
            track_applicability=track_applicability,
        )
        reference = (selected_handle, selected_id)
        self._services[reference] = service
        if self._scheduler is not None:
            self._scheduler._admit(reference)
        return service

    def scheduled_pending(self) -> tuple[CoordinatorKey, ...]:
        scheduler = self._require_scheduler()
        self._admit_execution_dependents(scheduler)
        return scheduler.pending()

    def run_scheduled_turn(
        self, *, max_evaluations: int = 1, raise_on_exception: bool = True
    ) -> SchedulingTurnResult:
        scheduler = self._require_scheduler()
        if max_evaluations < 1:
            raise SchedulingConfigurationError(
                f"max_evaluations must be positive, got {max_evaluations}"
            )
        if self._scheduled_turn_in_progress:
            return SchedulingTurnResult(evaluated=())
        self._scheduled_turn_in_progress = True
        try:
            evaluated = []
            successes = []
            failures = []
            exceptions = []
            for _ in range(max_evaluations):
                self._admit_execution_dependents(scheduler)
                reference = scheduler._next_pending()
                if reference is None:
                    break
                evaluated.append(reference)
                advancement = self.advance(
                    reference,
                    max_transitions=1,
                    stop_on_revisit=False,
                    raise_on_exception=False,
                )
                successes.extend(advancement.successes)
                failures.extend(advancement.failures)
                exceptions.extend(advancement.exceptions)
        finally:
            self._scheduled_turn_in_progress = False
        result = SchedulingTurnResult(
            successes=tuple(successes),
            failures=tuple(failures),
            exceptions=tuple(exceptions),
            evaluated=tuple(evaluated),
        )
        if raise_on_exception:
            result.raise_for_exceptions()
        return result

    def poll_triggers(
        self, *, raise_on_exception: bool = True
    ) -> CoordinationResult[CoordinatorKey]:
        return self._poll_drivers(None, raise_on_exception=raise_on_exception)

    def notify_inputs_changed(
        self, *changed_inputs: InputKey, raise_on_exception: bool = True
    ) -> CoordinationResult[CoordinatorKey]:
        result = self._poll_drivers(
            changed_inputs, raise_on_exception=raise_on_exception
        )
        return result

    def schedule_inputs_changed(self, *changed_inputs: InputKey) -> None:
        scheduler = self._require_scheduler()
        self._admit_input_dependents(scheduler, *changed_inputs)

    def references(self) -> tuple[CoordinatorKey, ...]:
        references = []
        for driver_id, driver in self._drivers.items():
            handle = DriverHandle(self.id, driver_id)
            for execution_id in driver.execution_ids():
                references.append((handle, execution_id))
        return tuple(references)

    def registrations(
        self,
    ) -> collections.abc.Mapping[CoordinatorKey, Service | None]:
        registrations = {}
        for reference in self.references():
            registrations[reference] = self._services.get(reference)
        return ImmutableMapping(registrations)

    def services(self) -> tuple[Service, ...]:
        return tuple(self._services.values())

    def advance(
        self,
        reference: CoordinatorKey,
        *,
        max_transitions: int | None = None,
        stop_nodes: collections.abc.Iterable[PlanNodeID] = (),
        stop_on_revisit: bool = True,
        stop_if_initial: bool = True,
        timeout: float | None = None,
        raise_on_exception: bool = True,
    ) -> AdvancementResult[CoordinatorKey]:
        handle, execution_id = reference
        driver_result = self._driver_for(handle).advance(
            execution_id,
            max_transitions=max_transitions,
            stop_nodes=stop_nodes,
            stop_on_revisit=stop_on_revisit,
            stop_if_initial=stop_if_initial,
            timeout=timeout,
            raise_on_exception=False,
        )
        coordination = self._qualify_result(handle, driver_result)
        result = AdvancementResult(
            successes=coordination.successes,
            failures=coordination.failures,
            exceptions=coordination.exceptions,
            stopping_conditions=driver_result.stopping_conditions,
        )
        if raise_on_exception:
            result.raise_for_exceptions()
        return result

    def request_action(
        self, reference: CoordinatorKey, action: PlanAction
    ) -> PlanArc | None:
        handle, execution_id = reference
        return self._driver_for(handle).request_action(execution_id, action)

    def request_action_result(
        self, reference: CoordinatorKey, action: PlanAction
    ) -> CoordinationResult[CoordinatorKey]:
        handle, execution_id = reference
        driver_result = self._driver_for(handle).request_action_result(
            execution_id, action
        )
        return self._qualify_result(handle, driver_result)

    def subscribe_observations(
        self,
        driver: DriverHandle | None = None,
        *,
        max_pending: int = DEFAULT_OBSERVATION_BUFFER_SIZE,
    ) -> ObservationSubscription:
        _, selected_driver = self._select_driver(driver)
        return selected_driver.subscribe_observations(max_pending=max_pending)

    def _require_scheduler(self) -> FIFOScheduler:
        if self._scheduler is None:
            raise SchedulingNotConfiguredError(
                f"Coordinator {self.id.value} has no configured scheduler"
            )
        return self._scheduler

    def _admit_execution_dependents(self, scheduler: FIFOScheduler) -> None:
        changed_inputs = []
        for handle, subscription in self._input_change_subscriptions.items():
            for observation in subscription.drain():
                if isinstance(observation, TransitionCompleted):
                    changed_inputs.append((handle, observation.execution_id))
        if changed_inputs:
            self._admit_input_dependents(scheduler, *changed_inputs)

    def _admit_input_dependents(
        self, scheduler: FIFOScheduler, *changed_inputs: InputKey
    ) -> None:
        for driver_id, driver in self._drivers.items():
            handle = DriverHandle(self.id, driver_id)
            for execution_id in driver.dependent_execution_ids(
                *changed_inputs
            ):
                scheduler._admit((handle, execution_id))

    def _select_driver(
        self, handle: DriverHandle | None
    ) -> tuple[DriverHandle, SerialDriver]:
        selected_handle = handle
        if selected_handle is None:
            default_id = DriverID("default")
            if default_id in self._drivers:
                selected_handle = DriverHandle(self.id, default_id)
            else:
                selected_handle = self.add_driver(driver_id=default_id)
        return selected_handle, self._driver_for(selected_handle)

    def _driver_for(self, handle: DriverHandle) -> SerialDriver:
        if handle.coordinator_id != self.id:
            raise DriverHandleNotFoundError(
                f"Driver {handle.driver_id} belongs to coordinator "
                f"{handle.coordinator_id}, not {self.id}"
            )
        try:
            return self._drivers[handle.driver_id]
        except KeyError as error:
            raise DriverHandleNotFoundError(
                f"Driver {handle.driver_id} is not registered with this "
                "coordinator"
            ) from error

    def _poll_drivers(
        self,
        keys: tuple[InputKey, ...] | None,
        *,
        raise_on_exception: bool,
    ) -> CoordinationResult[CoordinatorKey]:
        successes = []
        exceptions = []
        for driver_id, driver in self._drivers.items():
            handle = DriverHandle(self.id, driver_id)
            if keys is None:
                driver_result = driver.poll_triggers(raise_on_exception=False)
            else:
                driver_result = driver.notify_inputs_changed(
                    *keys, raise_on_exception=False
                )
            qualified = self._qualify_result(handle, driver_result)
            successes.extend(qualified.successes)
            exceptions.extend(qualified.exceptions)
        result = CoordinationResult(
            successes=tuple(successes), exceptions=tuple(exceptions)
        )
        if raise_on_exception:
            result.raise_for_exceptions()
        return result

    def _qualify_result(
        self,
        handle: DriverHandle,
        driver_result: CoordinationResult[PlanExecutionID],
    ) -> CoordinationResult[CoordinatorKey]:
        successes = []
        failures = []
        exceptions = []
        for success in driver_result.successes:
            successes.append(
                TransitionCompleted(
                    (handle, success.execution_id),
                    success.arc,
                    success.request_id,
                )
            )
        for failure in driver_result.failures:
            failures.append(
                ActionInapplicable(
                    (handle, failure.execution_id),
                    failure.action,
                    failure.node_id,
                    failure.request_id,
                )
            )
        for exception in driver_result.exceptions:
            exceptions.append(
                ExecutionOperationError(
                    (handle, exception.execution_id),
                    exception.error,
                    exception.request_id,
                )
            )
        result = CoordinationResult(
            successes=tuple(successes),
            failures=tuple(failures),
            exceptions=tuple(exceptions),
        )
        return result
