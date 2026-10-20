#!/usr/bin/env python3
# tripwheel/runtime.py

"""Runtime state and operations for coordination plans."""

import typing

from tripwheel.effect import (
    PlanEffect,
    PlanEffectApplicationError,
    PlanEffectCommitError,
    PlanEffectMechanismMissingError,
)
from tripwheel.exceptions import TripwheelBaseException
from tripwheel.plan import (
    Plan,
    PlanAction,
    PlanArc,
    PlanNodeID,
    TriggerMode,
)
from tripwheel.util.proposition import LogicalContext, Proposition

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-19T23:34:17+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class PlanLogicalContextMissingError(TripwheelBaseException):
    """A plan condition requires a logical context that was not supplied."""


class PlanActionNotDefinedError(ValueError, TripwheelBaseException):
    """The requested action does not occur in the plan."""


class PlanExecution[TVAL]:
    """Runtime state for one execution of a plan."""

    _plan: Plan
    _logic: LogicalContext[TVAL] | None
    _current_node_id: PlanNodeID
    _apply_effect: typing.Callable[[PlanEffect], None] | None
    _edge_trigger_satisfaction: list[bool | None]

    def __init__(
        self,
        plan: Plan,
        logic: LogicalContext[TVAL] | None = None,
        apply_effect: typing.Callable[[PlanEffect], None] | None = None,
    ) -> None:
        if logic is None:
            for arc in plan.arcs:
                if arc.guard is not None:
                    raise PlanLogicalContextMissingError(arc.guard)
                if arc.trigger is not None:
                    raise PlanLogicalContextMissingError(arc.trigger.condition)

        self._plan = plan
        self._logic = logic
        self._apply_effect = apply_effect
        self._enter_node(plan.initial)

    @property
    def current_node_id(self) -> PlanNodeID:
        return self._current_node_id

    def applicable_arcs(self, action: PlanAction) -> tuple[PlanArc, ...]:
        applicable_arcs = []
        for arc in self._plan.arcs:
            if arc.source != self._current_node_id or arc.action != action:
                continue
            if arc.guard is not None and not self._satisfied(arc.guard):
                continue
            applicable_arcs.append(arc)

        return tuple(applicable_arcs)

    def select_arc(self, action: PlanAction) -> PlanArc | None:
        return next(iter(self.applicable_arcs(action)), None)

    def apply_action(self, action: PlanAction) -> PlanArc | None:
        if not any(arc.action == action for arc in self._plan.arcs):
            raise PlanActionNotDefinedError(action)
        if (selected_arc := self.select_arc(action)) is None:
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
        if (effect := arc.effect) is not None:
            if self._apply_effect is None:
                raise PlanEffectMechanismMissingError(effect)
            try:
                self._apply_effect(effect)
            except Exception as error:
                raise PlanEffectApplicationError(effect) from error

        try:
            self._enter_node(arc.destination)
        except Exception as error:
            if effect is not None:
                raise PlanEffectCommitError(effect) from error
            raise
        return arc

    def _satisfied(self, proposition: Proposition) -> bool:
        if self._logic is None:
            raise PlanLogicalContextMissingError(proposition)
        return self._logic(proposition)

    def _enter_node(self, node_id: PlanNodeID) -> None:
        edge_trigger_satisfaction = [None] * len(self._plan.arcs)
        for index, arc in enumerate(self._plan.arcs):
            if arc.source != node_id or arc.trigger is None:
                continue
            if arc.trigger.mode is TriggerMode.POLLED_EDGE:
                edge_trigger_satisfaction[index] = self._satisfied(
                    arc.trigger.condition
                )

        self._current_node_id = node_id
        self._edge_trigger_satisfaction = edge_trigger_satisfaction

    def _poll_triggered_arcs(self) -> tuple[PlanArc, ...]:
        triggered_arcs = []
        for index, arc in enumerate(self._plan.arcs):
            if arc.source != self._current_node_id or arc.trigger is None:
                continue

            satisfied = self._satisfied(arc.trigger.condition)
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

            if arc.guard is not None and not self._satisfied(arc.guard):
                continue

            triggered_arcs.append(arc)

        return tuple(triggered_arcs)
