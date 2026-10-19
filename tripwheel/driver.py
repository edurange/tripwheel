#!/usr/bin/env python3
# tripwheel/driver.py

"""Externally driven, serial progression of independent plans."""

import collections.abc
import dataclasses
import typing

from tripwheel.effect import PlanEffect
from tripwheel.exceptions import TripwheelBaseException
from tripwheel.plan import Plan, PlanAction, PlanArc, PlanNodeID
from tripwheel.runtime import PlanExecution
from tripwheel.util.proposition import LogicalContext
from tripwheel.util.symbol import Symbol

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-19T17:19:56+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


type DriverTransition = tuple[PlanExecutionID, PlanArc]


class PlanExecutionAlreadyExistsError(TripwheelBaseException):
    """A driver already manages an execution under this identity."""


class PlanExecutionNotFoundError(TripwheelBaseException):
    """The driver does not manage the requested execution."""


class DriverOperationInProgressError(TripwheelBaseException):
    """An operation was requested while the driver was already operating."""


class ExecutionNotificationError(TripwheelBaseException):
    """One execution failed during a best-effort change notification."""

    def __init__(
        self,
        driver: "SerialDriver",
        execution_id: "PlanExecutionID",
        error: Exception,
    ) -> None:
        self.driver = driver
        self.execution_id = execution_id
        self.error = error
        super().__init__(execution_id)
        self.__cause__ = error


class NotificationFailuresError(TripwheelBaseException):
    """A notification completed with one or more execution failures."""

    def __init__(self, result: "NotificationResult[typing.Any]") -> None:
        self.result = result
        super().__init__(f"Notification failures: {len(result.failures)}")
        self.__cause__ = ExceptionGroup(
            "Execution notification failures", result.failures
        )


@dataclasses.dataclass(frozen=True, slots=True)
class PlanExecutionID(Symbol):
    pass


@dataclasses.dataclass(frozen=True, slots=True)
class NotificationResult[IDTYPE]:
    transitions: tuple[tuple[IDTYPE, PlanArc], ...]
    failures: tuple[ExecutionNotificationError, ...]

    def raise_for_failures(self) -> None:
        if self.failures:
            raise NotificationFailuresError(self)


class TransitionSubscription:
    """Buffer completed driver transitions for independent consumption."""

    _driver: "SerialDriver"
    _pending: list[DriverTransition]

    def __init__(self, driver: "SerialDriver") -> None:
        self._driver = driver
        self._pending = []

    def drain(self) -> tuple[DriverTransition, ...]:
        completed = tuple(self._pending)
        self._pending.clear()
        return completed

    def close(self) -> None:
        self._driver._transition_subscriptions.discard(self)


class SerialDriver:
    """Construct and advance plan executions for a single caller."""

    _executions: dict[PlanExecutionID, PlanExecution[typing.Any]]
    _subscriptions: dict[collections.abc.Hashable, set[PlanExecutionID]]
    _operation_in_progress: bool
    _transition_subscriptions: set[TransitionSubscription]

    def __init__(self) -> None:
        self._executions = {}
        self._subscriptions = {}
        self._operation_in_progress = False
        self._transition_subscriptions = set()

    def subscribe_transitions(self) -> TransitionSubscription:
        subscription = TransitionSubscription(self)
        self._transition_subscriptions.add(subscription)
        return subscription

    def create_execution[TVAL](
        self,
        execution_id: PlanExecutionID,
        plan: Plan,
        logic: LogicalContext[TVAL] | None = None,
        apply_effect: typing.Callable[[PlanEffect], None] | None = None,
        change_keys: collections.abc.Iterable[collections.abc.Hashable] = (),
    ) -> None:
        self._enter_operation()
        try:
            if execution_id in self._executions:
                raise PlanExecutionAlreadyExistsError(execution_id)
            keys = set(change_keys)
            execution = PlanExecution(plan, logic, apply_effect)
            self._executions[execution_id] = execution
            for key in keys:
                subscribers = self._subscriptions.setdefault(key, set())
                subscribers.add(execution_id)
        finally:
            self._leave_operation()

    def current_node_id(self, execution_id: PlanExecutionID) -> PlanNodeID:
        return self._execution(execution_id).current_node_id

    def is_terminal(self, execution_id: PlanExecutionID) -> bool:
        return self._execution(execution_id).is_terminal()

    def request_action(
        self, execution_id: PlanExecutionID, action: PlanAction
    ) -> PlanArc | None:
        self._enter_operation()
        try:
            arc = self._execution(execution_id).apply_action(action)
            if arc is not None:
                self._record_transition((execution_id, arc))
        finally:
            self._leave_operation()
        return arc

    def notify_change(
        self,
        changes: (
            collections.abc.Iterable[collections.abc.Hashable] | None
        ) = None,
        *,
        raise_on_failure: bool = True,
    ) -> NotificationResult[PlanExecutionID]:
        self._enter_operation()
        try:
            affected = None
            if changes is not None:
                affected = set()
                for change in changes:
                    affected.update(self._subscriptions.get(change, ()))
            transitions = []
            failures = []
            for execution_id, execution in self._executions.items():
                if affected is not None and execution_id not in affected:
                    continue
                try:
                    arc = execution.apply_triggered_action()
                except Exception as error:
                    failures.append(
                        ExecutionNotificationError(self, execution_id, error)
                    )
                    continue
                if arc is not None:
                    transition = (execution_id, arc)
                    transitions.append(transition)
                    self._record_transition(transition)
        finally:
            self._leave_operation()
        result = NotificationResult(tuple(transitions), tuple(failures))
        if raise_on_failure:
            result.raise_for_failures()
        return result

    def _record_transition(self, transition: DriverTransition) -> None:
        for subscription in self._transition_subscriptions:
            subscription._pending.append(transition)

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
