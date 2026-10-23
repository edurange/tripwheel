#!/usr/bin/env python3
# tripwheel/coordinator.py

"""Registration of plans and services across coordination drivers."""

import collections.abc
import typing

from tripwheel.driver import (
    CoordinationResult,
    ExecutionOperationError,
    InputKey,
    PlanExecutionID,
    SerialDriver,
    TransitionCompleted,
)
from tripwheel.effect import PlanEffect
from tripwheel.plan import Plan
from tripwheel.service import Service, ServiceDefinition
from tripwheel.util.immutable_mapping import ImmutableMapping
from tripwheel.util.proposition import LogicalContext

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-23T01:02:43+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


type CoordinatorKey = tuple[SerialDriver, PlanExecutionID]


class Coordinator:
    """Register plan executions and services under one management scope."""

    _default_driver: SerialDriver | None
    _registrations: dict[CoordinatorKey, Service | None]

    def __init__(self, driver: SerialDriver | None = None) -> None:
        self._default_driver = driver
        self._registrations = {}

    @property
    def default_driver(self) -> SerialDriver:
        if self._default_driver is None:
            self._default_driver = SerialDriver()
        return self._default_driver

    def add_plan[TVAL](
        self,
        plan: Plan,
        context: LogicalContext[TVAL] | None = None,
        *,
        execution_id: PlanExecutionID,
        driver: SerialDriver | None = None,
        apply_effect: typing.Callable[[PlanEffect], None] | None = None,
        input_keys: collections.abc.Iterable[InputKey] = (),
        track_applicability: bool = False,
    ) -> CoordinatorKey:
        selected_driver = driver
        if selected_driver is None:
            selected_driver = self.default_driver
        selected_driver.create_execution(
            execution_id,
            plan,
            context,
            apply_effect,
            input_keys,
            track_applicability=track_applicability,
        )
        reference = (selected_driver, execution_id)
        self._registrations[reference] = None
        return reference

    def add_service[TVAL](
        self,
        definition: ServiceDefinition,
        context: LogicalContext[TVAL] | None = None,
        *,
        execution_id: PlanExecutionID | None = None,
        driver: SerialDriver | None = None,
        apply_effect: typing.Callable[[PlanEffect], None] | None = None,
        input_keys: collections.abc.Iterable[InputKey] = (),
        track_applicability: bool = False,
    ) -> Service:
        selected_driver = driver
        if selected_driver is None:
            selected_driver = self.default_driver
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
        self._registrations[selected_driver, selected_id] = service
        return service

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

    def references(self) -> tuple[CoordinatorKey, ...]:
        return tuple(self._registrations)

    def registrations(
        self,
    ) -> collections.abc.Mapping[CoordinatorKey, Service | None]:
        return ImmutableMapping(self._registrations)

    def services(self) -> tuple[Service, ...]:
        services = []
        for service in self._registrations.values():
            if service is not None:
                services.append(service)
        return tuple(services)

    def _poll_drivers(
        self,
        keys: tuple[InputKey, ...] | None,
        *,
        raise_on_exception: bool,
    ) -> CoordinationResult[CoordinatorKey]:
        successes = []
        exceptions = []
        notified_drivers = set()
        for driver, _execution_id in self._registrations:
            if driver in notified_drivers:
                continue
            notified_drivers.add(driver)
            if keys is None:
                driver_result = driver.poll_triggers(raise_on_exception=False)
            else:
                driver_result = driver.notify_inputs_changed(
                    *keys, raise_on_exception=False
                )
            for exception in driver_result.exceptions:
                exceptions.append(
                    ExecutionOperationError(
                        (driver, exception.execution_id),
                        exception.error,
                        exception.request_id,
                    )
                )
            for success in driver_result.successes:
                successes.append(
                    TransitionCompleted(
                        (driver, success.execution_id),
                        success.arc,
                        success.request_id,
                    )
                )
        result = CoordinationResult(
            successes=tuple(successes), exceptions=tuple(exceptions)
        )
        if raise_on_exception:
            result.raise_for_exceptions()
        return result
