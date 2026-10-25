#!/usr/bin/env python3
# tripwheel/driver.py

"""Externally driven, serial progression of independent plans."""

import collections.abc
import dataclasses
import enum
import math
import time
import typing

from tripwheel.effect import PlanEffect
from tripwheel.exceptions import TripwheelBaseException
from tripwheel.plan import Plan, PlanAction, PlanArc, PlanNodeID
from tripwheel.runtime import (
    ApplicabilityDelta,
    ApplicabilityResynchronization,
    ApplicabilityTrackingError,
    PlanExecution,
    TriggerBaselineInitializationError,
)
from tripwheel.util.proposition import LogicalContext
from tripwheel.util.symbol import Symbol

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-25T16:38:30+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


type DriverObservation = (
    ActionInapplicable[PlanExecutionID]
    | ActionRequested[PlanExecutionID]
    | ApplicabilityChanged[PlanExecutionID]
    | ApplicabilityResynchronized[PlanExecutionID]
    | ExecutionOperationError[PlanExecutionID]
    | TransitionCompleted[PlanExecutionID]
)
type InputKey = collections.abc.Hashable

DEFAULT_OBSERVATION_BUFFER_SIZE = 1024


class PlanExecutionAlreadyExistsError(TripwheelBaseException):
    """A driver already manages an execution under this identity."""


class PlanExecutionNotFoundError(TripwheelBaseException):
    """The driver does not manage the requested execution."""


class DriverOperationInProgressError(TripwheelBaseException):
    """An operation was requested while the driver was already operating."""


class AdvancementConfigurationError(ValueError, TripwheelBaseException):
    """Advancement must have a guaranteed finite transition bound."""


class ObservationSubscriptionConfigurationError(
    ValueError, TripwheelBaseException
):
    """An observation subscription must have a positive buffer capacity."""


class ObservationSubscriptionExpiredError(TripwheelBaseException):
    """An observation subscription lost buffered records on overflow."""


class ExecutionOperationError[IDTYPE](RuntimeError, TripwheelBaseException):
    """An exception arising while progressing an identified execution."""

    execution_id: IDTYPE
    error: Exception
    request_id: "ActionRequestID | None"

    def __init__(
        self,
        execution_id: IDTYPE,
        error: Exception,
        request_id: "ActionRequestID | None" = None,
    ) -> None:
        self.execution_id = execution_id
        self.error = error
        self.request_id = request_id
        super().__init__(execution_id)
        self.__cause__ = error


class CoordinationExceptionsError(ExceptionGroup, TripwheelBaseException):
    """Exception group retaining the complete coordination result."""

    result: "CoordinationResult[typing.Any]"

    def __new__(
        cls, result: "CoordinationResult[typing.Any]"
    ) -> "CoordinationExceptionsError":
        group = super().__new__(
            cls,
            f"Coordination exceptions: {len(result.exceptions)}",
            result.exceptions,
        )
        return group

    def __init__(self, result: "CoordinationResult[typing.Any]") -> None:
        self.result = result

    def derive(
        self, exceptions: collections.abc.Sequence[Exception]
    ) -> "CoordinationExceptionsError":
        result = dataclasses.replace(self.result, exceptions=tuple(exceptions))
        return CoordinationExceptionsError(result)


@dataclasses.dataclass(frozen=True, slots=True)
class ActionRequestID:
    value: int


@dataclasses.dataclass(frozen=True, slots=True)
class ActionRequested[IDTYPE]:
    execution_id: IDTYPE
    action: PlanAction
    request_id: ActionRequestID


@dataclasses.dataclass(frozen=True, slots=True)
class TransitionCompleted[IDTYPE]:
    execution_id: IDTYPE
    arc: PlanArc
    request_id: ActionRequestID | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class ActionInapplicable[IDTYPE]:
    execution_id: IDTYPE
    action: PlanAction
    node_id: PlanNodeID
    request_id: ActionRequestID


@dataclasses.dataclass(frozen=True, slots=True)
class CoordinationResult[IDTYPE]:
    successes: tuple[TransitionCompleted[IDTYPE], ...] = ()
    failures: tuple[ActionInapplicable[IDTYPE], ...] = ()
    exceptions: tuple[ExecutionOperationError[IDTYPE], ...] = ()

    def raise_for_exceptions(self) -> None:
        if self.exceptions:
            raise CoordinationExceptionsError(self)


class AdvancementStopCondition(enum.Enum):
    QUIESCENT = enum.auto()
    REVISITED_NODE = enum.auto()
    STOP_NODE = enum.auto()
    TIMEOUT = enum.auto()
    TRANSITION_LIMIT = enum.auto()


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class AdvancementResult[IDTYPE](CoordinationResult[IDTYPE]):
    stopping_conditions: frozenset[AdvancementStopCondition] = frozenset()


@dataclasses.dataclass(frozen=True, slots=True)
class ApplicabilityChanged[IDTYPE]:
    execution_id: IDTYPE
    became_applicable: tuple[PlanArc, ...]
    became_inapplicable: tuple[PlanArc, ...]
    request_id: ActionRequestID | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class ApplicabilityResynchronized[IDTYPE]:
    execution_id: IDTYPE
    applicable_arcs: tuple[PlanArc, ...]
    request_id: ActionRequestID | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class PlanExecutionID(Symbol):
    pass


class ObservationSubscription:
    """Buffer driver observations until drained, closed, or expired."""

    _driver: "SerialDriver"
    _pending: list[DriverObservation]
    _max_pending: int
    _expired: bool

    def __init__(
        self,
        driver: "SerialDriver",
        max_pending: int = DEFAULT_OBSERVATION_BUFFER_SIZE,
    ) -> None:
        if max_pending < 1:
            raise ObservationSubscriptionConfigurationError(max_pending)
        self._driver = driver
        self._pending = []
        self._max_pending = max_pending
        self._expired = False

    def drain(self) -> tuple[DriverObservation, ...]:
        if self._expired:
            raise ObservationSubscriptionExpiredError()
        observations = tuple(self._pending)
        self._pending.clear()
        return observations

    def close(self) -> None:
        self._driver._observation_subscriptions.discard(self)


class SerialDriver:
    """Construct and advance plan executions for a single caller."""

    _clock: collections.abc.Callable[[], float]
    _executions: dict[PlanExecutionID, PlanExecution[typing.Any]]
    _input_dependents: dict[InputKey, set[PlanExecutionID]]
    _operation_in_progress: bool
    _observation_subscriptions: set[ObservationSubscription]
    _next_request_id: int

    def __init__(
        self, *, clock: collections.abc.Callable[[], float] = time.monotonic
    ) -> None:
        self._clock = clock
        self._executions = {}
        self._input_dependents = {}
        self._operation_in_progress = False
        self._observation_subscriptions = set()
        self._next_request_id = 0

    def create_execution[TVAL](
        self,
        execution_id: PlanExecutionID,
        plan: Plan,
        logic: LogicalContext[TVAL] | None = None,
        apply_effect: typing.Callable[[PlanEffect], None] | None = None,
        input_keys: collections.abc.Iterable[InputKey] = (),
        *,
        track_applicability: bool = False,
    ) -> None:
        self._enter_operation()
        try:
            if execution_id in self._executions:
                raise PlanExecutionAlreadyExistsError(execution_id)
            keys = set(input_keys)
            execution = PlanExecution(
                plan,
                logic,
                apply_effect,
                track_applicability=track_applicability,
            )
            self._executions[execution_id] = execution
            for key in keys:
                dependents = self._input_dependents.setdefault(key, set())
                dependents.add(execution_id)
        finally:
            self._leave_operation()

    def execution_ids(self) -> tuple[PlanExecutionID, ...]:
        return tuple(self._executions)

    def dependent_execution_ids(
        self, *changed_inputs: InputKey
    ) -> tuple[PlanExecutionID, ...]:
        affected = set()
        for input_key in changed_inputs:
            affected.update(self._input_dependents.get(input_key, ()))
        selected = tuple(
            execution_id
            for execution_id in self._executions
            if execution_id in affected
        )
        return selected

    def current_node_id(self, execution_id: PlanExecutionID) -> PlanNodeID:
        return self._execution(execution_id).current_node_id

    def is_terminal(self, execution_id: PlanExecutionID) -> bool:
        return self._execution(execution_id).is_terminal()

    def applicable_arcs(
        self, execution_id: PlanExecutionID, action: PlanAction
    ) -> tuple[PlanArc, ...]:
        return self._execution(execution_id).applicable_arcs(action)

    def request_action(
        self, execution_id: PlanExecutionID, action: PlanAction
    ) -> PlanArc | None:
        result = self.request_action_result(execution_id, action)
        if result.exceptions:
            raise result.exceptions[0].error
        arc = None
        if result.successes:
            arc = result.successes[0].arc
        return arc

    def request_action_result(
        self, execution_id: PlanExecutionID, action: PlanAction
    ) -> CoordinationResult[PlanExecutionID]:
        self._enter_operation()
        try:
            execution = self._execution(execution_id)
            request_id = ActionRequestID(self._next_request_id)
            self._next_request_id += 1
            self._record_observation(
                ActionRequested(execution_id, action, request_id)
            )
            node_id = execution.current_node_id
            try:
                arc = execution.apply_action(action)
            except TriggerBaselineInitializationError as error:
                success = TransitionCompleted(
                    execution_id, error.arc, request_id
                )
                exception = ExecutionOperationError(
                    execution_id, error, request_id
                )
                self._record_observation(success)
                self._record_observation(exception)
                result = CoordinationResult(
                    successes=(success,), exceptions=(exception,)
                )
            except Exception as error:
                exception = ExecutionOperationError(
                    execution_id, error, request_id
                )
                self._record_observation(exception)
                result = CoordinationResult(exceptions=(exception,))
            else:
                successes = ()
                failures = ()
                if arc is None:
                    failure = ActionInapplicable(
                        execution_id, action, node_id, request_id
                    )
                    self._record_observation(failure)
                    failures = (failure,)
                else:
                    success = TransitionCompleted(
                        execution_id, arc, request_id
                    )
                    self._record_observation(success)
                    successes = (success,)
                tracking_exception = self._refresh_execution_applicability(
                    execution_id, execution, request_id
                )
                exceptions = ()
                if tracking_exception is not None:
                    exceptions = (tracking_exception,)
                result = CoordinationResult(
                    successes=successes,
                    failures=failures,
                    exceptions=exceptions,
                )
        finally:
            self._leave_operation()
        return result

    def advance(
        self,
        execution_id: PlanExecutionID,
        *,
        max_transitions: int | None = None,
        stop_nodes: collections.abc.Iterable[PlanNodeID] = (),
        stop_on_revisit: bool = True,
        stop_if_initial: bool = True,
        timeout: float | None = None,
        raise_on_exception: bool = True,
    ) -> AdvancementResult[PlanExecutionID]:
        if max_transitions is not None and max_transitions < 1:
            raise AdvancementConfigurationError(max_transitions)
        if not stop_on_revisit and max_transitions is None:
            raise AdvancementConfigurationError("No finite transition bound")
        if timeout is not None and (
            not math.isfinite(timeout) or timeout <= 0
        ):
            raise AdvancementConfigurationError(timeout)

        self._enter_operation()
        try:
            execution = self._execution(execution_id)
            selected_nodes = set(stop_nodes)
            visited = {execution.current_node_id}
            stops = set()
            successes = []
            exceptions = []
            deadline = None
            if timeout is not None:
                deadline = self._clock() + timeout
            if stop_if_initial and execution.current_node_id in selected_nodes:
                stops.add(AdvancementStopCondition.STOP_NODE)
            while not stops:
                if deadline is not None and self._clock() >= deadline:
                    stops.add(AdvancementStopCondition.TIMEOUT)
                    break
                step = self._evaluate_triggered_execution(
                    execution_id, execution
                )
                successes.extend(step.successes)
                exceptions.extend(step.exceptions)
                if step.successes:
                    node_id = execution.current_node_id
                    if node_id in selected_nodes:
                        stops.add(AdvancementStopCondition.STOP_NODE)
                    if stop_on_revisit and node_id in visited:
                        stops.add(AdvancementStopCondition.REVISITED_NODE)
                    if (
                        max_transitions is not None
                        and len(successes) >= max_transitions
                    ):
                        stops.add(AdvancementStopCondition.TRANSITION_LIMIT)
                    visited.add(node_id)
                elif not step.exceptions:
                    stops.add(AdvancementStopCondition.QUIESCENT)
                if deadline is not None and self._clock() >= deadline:
                    stops.add(AdvancementStopCondition.TIMEOUT)
                if step.exceptions:
                    break
        finally:
            self._leave_operation()
        result = AdvancementResult(
            successes=tuple(successes),
            exceptions=tuple(exceptions),
            stopping_conditions=frozenset(stops),
        )
        if raise_on_exception:
            result.raise_for_exceptions()
        return result

    def poll_triggers(
        self, *, raise_on_exception: bool = True
    ) -> CoordinationResult[PlanExecutionID]:
        result = self._poll_triggered_executions(
            None, raise_on_exception=raise_on_exception
        )
        return result

    def notify_inputs_changed(
        self, *changed_inputs: InputKey, raise_on_exception: bool = True
    ) -> CoordinationResult[PlanExecutionID]:
        result = self._poll_triggered_executions(
            changed_inputs, raise_on_exception=raise_on_exception
        )
        return result

    def subscribe_observations(
        self, *, max_pending: int = DEFAULT_OBSERVATION_BUFFER_SIZE
    ) -> ObservationSubscription:
        subscription = ObservationSubscription(self, max_pending)
        self._observation_subscriptions.add(subscription)
        return subscription

    def _poll_triggered_executions(
        self,
        changed_inputs: collections.abc.Iterable[InputKey] | None,
        *,
        raise_on_exception: bool,
    ) -> CoordinationResult[PlanExecutionID]:
        self._enter_operation()
        try:
            selected = self.execution_ids()
            if changed_inputs is not None:
                selected = self.dependent_execution_ids(*changed_inputs)
            successes = []
            exceptions = []
            for execution_id in selected:
                execution = self._executions[execution_id]
                step = self._evaluate_triggered_execution(
                    execution_id, execution
                )
                successes.extend(step.successes)
                exceptions.extend(step.exceptions)
        finally:
            self._leave_operation()
        result = CoordinationResult(
            successes=tuple(successes), exceptions=tuple(exceptions)
        )
        if raise_on_exception:
            result.raise_for_exceptions()
        return result

    def _evaluate_triggered_execution(
        self,
        execution_id: PlanExecutionID,
        execution: PlanExecution[typing.Any],
    ) -> CoordinationResult[PlanExecutionID]:
        try:
            arc = execution.apply_triggered_action()
        except TriggerBaselineInitializationError as error:
            success = TransitionCompleted(execution_id, error.arc)
            exception = ExecutionOperationError(execution_id, error)
            self._record_observation(success)
            self._record_observation(exception)
            result = CoordinationResult(
                successes=(success,), exceptions=(exception,)
            )
        except Exception as error:
            exception = ExecutionOperationError(execution_id, error)
            self._record_observation(exception)
            result = CoordinationResult(exceptions=(exception,))
        else:
            successes = ()
            if arc is not None:
                success = TransitionCompleted(execution_id, arc)
                self._record_observation(success)
                successes = (success,)
            tracking_exception = self._refresh_execution_applicability(
                execution_id, execution
            )
            exceptions = ()
            if tracking_exception is not None:
                exceptions = (tracking_exception,)
            result = CoordinationResult(
                successes=successes, exceptions=exceptions
            )
        return result

    def _refresh_execution_applicability(
        self,
        execution_id: PlanExecutionID,
        execution: PlanExecution[typing.Any],
        request_id: ActionRequestID | None = None,
    ) -> ExecutionOperationError[PlanExecutionID] | None:
        try:
            report = execution._refresh_applicability()
        except ApplicabilityTrackingError as error:
            exception = ExecutionOperationError(
                execution_id, error, request_id
            )
            self._record_observation(exception)
            return exception
        if isinstance(report, ApplicabilityDelta):
            observation = ApplicabilityChanged(
                execution_id,
                report.became_applicable,
                report.became_inapplicable,
                request_id,
            )
            self._record_observation(observation)
        elif isinstance(report, ApplicabilityResynchronization):
            observation = ApplicabilityResynchronized(
                execution_id, report.applicable_arcs, request_id
            )
            self._record_observation(observation)
        return None

    def _record_observation(self, observation: DriverObservation) -> None:
        for subscription in tuple(self._observation_subscriptions):
            if len(subscription._pending) >= subscription._max_pending:
                subscription._expired = True
                subscription._pending.clear()
                subscription.close()
            else:
                subscription._pending.append(observation)

    def _execution(
        self, execution_id: PlanExecutionID
    ) -> PlanExecution[typing.Any]:
        if (execution := self._executions.get(execution_id)) is None:
            raise PlanExecutionNotFoundError(execution_id)
        return execution

    def _enter_operation(self) -> None:
        if self._operation_in_progress:
            raise DriverOperationInProgressError()
        self._operation_in_progress = True

    def _leave_operation(self) -> None:
        self._operation_in_progress = False
