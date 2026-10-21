#!/usr/bin/env python3
# tripwheel/runtime.py

"""Runtime state and operations for coordination plans."""

import dataclasses
import typing

from tripwheel.effect import (
    PlanEffect,
    PlanEffectApplicationError,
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
__date__ = "2026-10-21T16:21:16+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class PlanLogicalContextMissingError(TripwheelBaseException):
    """A plan condition requires a logical context that was not supplied."""


class PlanActionNotDefinedError(ValueError, TripwheelBaseException):
    """The requested action does not occur in the plan."""


class TriggerBaselineInitializationError(RuntimeError, TripwheelBaseException):
    """An edge-trigger baseline could not be sampled on node entry."""

    node_id: PlanNodeID
    arc: PlanArc

    def __init__(self, node_id: PlanNodeID, arc: PlanArc) -> None:
        self.node_id = node_id
        self.arc = arc
        super().__init__(f"Cannot initialize edge triggers for {node_id}")


@dataclasses.dataclass(frozen=True, slots=True)
class ApplicabilityDelta:
    became_applicable: tuple[PlanArc, ...]
    became_inapplicable: tuple[PlanArc, ...]


@dataclasses.dataclass(frozen=True, slots=True)
class ApplicabilityResynchronization:
    applicable_arcs: tuple[PlanArc, ...]


class ApplicabilityTrackingError(RuntimeError, TripwheelBaseException):
    """The applicability baseline could not be refreshed."""


class PlanExecution[TVAL]:
    """Runtime state for one execution of a plan."""

    _plan: Plan
    _logic: LogicalContext[TVAL] | None
    _current_node_id: PlanNodeID
    _apply_effect: typing.Callable[[PlanEffect], None] | None
    _edge_trigger_satisfaction: list[bool | None]
    _track_applicability: bool
    _applicability_baseline: tuple[PlanArc, ...] | None

    def __init__(
        self,
        plan: Plan,
        logic: LogicalContext[TVAL] | None = None,
        apply_effect: typing.Callable[[PlanEffect], None] | None = None,
        *,
        track_applicability: bool = False,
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
        self._track_applicability = track_applicability
        self._applicability_baseline = None
        self._enter_node(plan.initial)
        self._initialize_edge_triggers()
        if track_applicability:
            self._refresh_applicability()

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

    def _invalidate_applicability(self) -> None:
        if self._track_applicability:
            self._applicability_baseline = None

    def _refresh_applicability(
        self,
    ) -> ApplicabilityDelta | ApplicabilityResynchronization | None:
        if not self._track_applicability:
            return None
        previous = self._applicability_baseline
        try:
            current = self._sample_applicability()
        except Exception as error:
            self._invalidate_applicability()
            raise ApplicabilityTrackingError() from error
        self._applicability_baseline = current
        if previous is None:
            return ApplicabilityResynchronization(current)
        became_applicable = tuple(
            arc for arc in current if arc not in previous
        )
        became_inapplicable = tuple(
            arc for arc in previous if arc not in current
        )
        if not became_applicable and not became_inapplicable:
            return None
        return ApplicabilityDelta(became_applicable, became_inapplicable)

    def _sample_applicability(self) -> tuple[PlanArc, ...]:
        applicable = []
        for arc in self._plan.arcs:
            if arc.source != self._current_node_id:
                continue
            if arc.guard is not None and not self._satisfied(arc.guard):
                continue
            applicable.append(arc)
        return tuple(applicable)

    def _apply_arc(self, arc: PlanArc) -> PlanArc:
        if (effect := arc.effect) is not None:
            if self._apply_effect is None:
                raise PlanEffectMechanismMissingError(effect)
            try:
                self._apply_effect(effect)
            except Exception as error:
                raise PlanEffectApplicationError(effect) from error

        self._enter_node(arc.destination)
        try:
            self._initialize_edge_triggers()
        except Exception as error:
            self._invalidate_applicability()
            raise TriggerBaselineInitializationError(
                arc.destination, arc
            ) from error
        return arc

    def _satisfied(self, proposition: Proposition) -> bool:
        if self._logic is None:
            raise PlanLogicalContextMissingError(proposition)
        return self._logic(proposition)

    def _enter_node(self, node_id: PlanNodeID) -> None:
        satisfaction = [None] * len(self._plan.arcs)
        self._current_node_id = node_id
        self._edge_trigger_satisfaction = satisfaction

    def _initialize_edge_triggers(self) -> None:
        satisfaction = list(self._edge_trigger_satisfaction)
        for index, arc in enumerate(self._plan.arcs):
            if arc.source != self._current_node_id or arc.trigger is None:
                continue
            if arc.trigger.mode is TriggerMode.POLLED_EDGE:
                satisfaction[index] = self._satisfied(arc.trigger.condition)
        self._edge_trigger_satisfaction = satisfaction

    def _poll_triggered_arcs(self) -> tuple[PlanArc, ...]:
        triggered_arcs = []
        satisfaction_history = list(self._edge_trigger_satisfaction)
        for index, arc in enumerate(self._plan.arcs):
            if arc.source != self._current_node_id or arc.trigger is None:
                continue

            satisfied = self._satisfied(arc.trigger.condition)
            if arc.trigger.mode is TriggerMode.POLLED_EDGE:
                previous_satisfaction = self._edge_trigger_satisfaction[index]
                satisfaction_history[index] = satisfied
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

        self._edge_trigger_satisfaction = satisfaction_history
        return tuple(triggered_arcs)
