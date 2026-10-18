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
__date__ = "2026-10-18T17:53:38+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class PlanExecutionAlreadyExistsError(TripwheelBaseException):
    """A driver already manages an execution under this identity."""


class PlanExecutionNotFoundError(TripwheelBaseException):
    """The driver does not manage the requested execution."""


class DriverOperationInProgressError(TripwheelBaseException):
    """An operation was requested while the driver was already operating."""


@dataclasses.dataclass(frozen=True, slots=True)
class PlanExecutionID(Symbol):
    pass


class SerialDriver:
    """Construct and advance plan executions for a single caller."""

    _executions: dict[PlanExecutionID, PlanExecution[typing.Any]]
    _subscriptions: dict[collections.abc.Hashable, set[PlanExecutionID]]
    _operation_in_progress: bool

    def __init__(self) -> None:
        self._executions = {}
        self._subscriptions = {}
        self._operation_in_progress = False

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
        finally:
            self._leave_operation()
        return arc

    def notify_change(
        self,
        changes: (
            collections.abc.Iterable[collections.abc.Hashable] | None
        ) = None,
    ) -> tuple[tuple[PlanExecutionID, PlanArc], ...]:
        self._enter_operation()
        try:
            affected = None
            if changes is not None:
                affected = set()
                for change in changes:
                    affected.update(self._subscriptions.get(change, ()))
            transitions = []
            for execution_id, execution in self._executions.items():
                if affected is not None and execution_id not in affected:
                    continue
                if (arc := execution.apply_triggered_action()) is not None:
                    transitions.append((execution_id, arc))
        finally:
            self._leave_operation()
        return tuple(transitions)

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
