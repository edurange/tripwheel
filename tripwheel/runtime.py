#!/usr/bin/env python3
# tripwheel/runtime.py

"""Runtime state and operations for coordination plans."""

import typing

from tripwheel.plan import (
    Plan,
    PlanAction,
    PlanArc,
    PlanNodeID,
    TriggerMode,
)
from tripwheel.util.proposition import LogicalContext
from tripwheel.realization import (
    RealizationAcquisitionError,
    RealizationCommitError,
    RealizationMechanismMissingError,
    RealizationRequest,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-15T18:53:11+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class PlanExecution[TVAL]:
    """Runtime state for one execution of a plan."""

    _plan: Plan
    _logic: LogicalContext[TVAL]
    _current_node_id: PlanNodeID
    _acquire: typing.Callable[[RealizationRequest], None] | None
    _edge_trigger_satisfaction: list[bool | None]

    def __init__(
        self,
        plan: Plan,
        logic: LogicalContext[TVAL],
        acquire: typing.Callable[[RealizationRequest], None] | None = None,
    ) -> None:
        self._plan = plan
        self._logic = logic
        self._acquire = acquire
        self._enter_node(plan.initial)

    @property
    def current_node_id(self) -> PlanNodeID:
        return self._current_node_id

    def applicable_arcs(self, action: PlanAction) -> tuple[PlanArc, ...]:
        applicable_arcs = []
        for arc in self._plan.arcs:
            if arc.source != self._current_node_id or arc.action != action:
                continue
            if arc.guard is not None and not self._logic(arc.guard):
                continue
            applicable_arcs.append(arc)

        return tuple(applicable_arcs)

    def select_arc(self, action: PlanAction) -> PlanArc | None:
        return next(iter(self.applicable_arcs(action)), None)

    def apply_action(self, action: PlanAction) -> PlanArc | None:
        selected_arc = self.select_arc(action)
        if selected_arc is None:
            return None

        return self._apply_arc(selected_arc)

    def apply_triggered_action(self) -> PlanArc | None:
        selected_arc = next(iter(self._poll_triggered_arcs()), None)
        if selected_arc is None:
            return None

        return self._apply_arc(selected_arc)

    def is_terminal(self) -> bool:
        return self._current_node_id in self._plan.terminal_node_ids

    def _apply_arc(self, arc: PlanArc) -> PlanArc:
        request = arc.realization_request
        if request is not None:
            if self._acquire is None:
                raise RealizationMechanismMissingError(request)
            try:
                self._acquire(request)
            except Exception as error:
                raise RealizationAcquisitionError(request) from error

        try:
            self._enter_node(arc.destination)
        except Exception as error:
            if request is not None:
                raise RealizationCommitError(request) from error
            raise
        return arc

    def _enter_node(self, node_id: PlanNodeID) -> None:
        edge_trigger_satisfaction = [None] * len(self._plan.arcs)
        for index, arc in enumerate(self._plan.arcs):
            if arc.source != node_id or arc.trigger is None:
                continue
            if arc.trigger.mode is TriggerMode.POLLED_EDGE:
                edge_trigger_satisfaction[index] = self._logic(
                    arc.trigger.condition
                )

        self._current_node_id = node_id
        self._edge_trigger_satisfaction = edge_trigger_satisfaction

    def _poll_triggered_arcs(self) -> tuple[PlanArc, ...]:
        triggered_arcs = []
        for index, arc in enumerate(self._plan.arcs):
            if arc.source != self._current_node_id or arc.trigger is None:
                continue

            satisfied = self._logic(arc.trigger.condition)
            if arc.trigger.mode is TriggerMode.POLLED_EDGE:
                previous_satisfaction = self._edge_trigger_satisfaction[index]
                self._edge_trigger_satisfaction[index] = satisfied
                if (
                    previous_satisfaction is None
                    or previous_satisfaction
                    or not satisfied
                ):
                    continue
            elif not satisfied:
                continue

            if arc.guard is not None and not self._logic(arc.guard):
                continue

            triggered_arcs.append(arc)

        return tuple(triggered_arcs)
