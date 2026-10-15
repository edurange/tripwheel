#!/usr/bin/env python3
# tests/unit/test_runtime.py

"""Unit tests for action selection and plan traversal."""

import pytest

from tripwheel.plan import (
    Plan,
    PlanAction,
    PlanArc,
    PlanNode,
    PlanNodeID,
    PlanTrigger,
    TriggerMode,
)
from tripwheel.runtime import PlanExecution
from tripwheel.util.proposition import (
    BOOLEAN_LOGIC,
    EMPTY_VALUATION,
    ConstantProposition,
    FluentInterpretation,
    LogicalContext,
    Predicate,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-15T02:46:20+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class _MutableValue:
    def __init__(self, value: bool) -> None:
        self.value = value

    def read(self) -> bool:
        return self.value


@pytest.fixture
def empty_context() -> LogicalContext[bool]:
    return LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)


def _two_node_plan(arc: PlanArc) -> Plan:
    plan = Plan(
        nodes=(PlanNode(arc.source), PlanNode(arc.destination)),
        arcs=(arc,),
        initial=arc.source,
    )
    return plan


def test_apply_action_traverses_matching_arc(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(initial_node_id, destination_node_id, action)
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_action(action) == arc
    assert execution.current_node_id == destination_node_id


def test_apply_action_ignores_unavailable_action(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    arc = PlanArc(initial_node_id, destination_node_id, PlanAction("baz"))
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_action(PlanAction("qux")) is None
    assert execution.current_node_id == initial_node_id


def test_unsatisfied_guard_prevents_action_traversal(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        action,
        guard=ConstantProposition(False),
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_action(action) is None
    assert execution.current_node_id == initial_node_id


def test_satisfied_guard_allows_action_traversal(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        action,
        guard=ConstantProposition(True),
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_action(action) == arc
    assert execution.current_node_id == destination_node_id


def test_select_arc_prefers_first_applicable_in_declaration_order(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    first_destination_id = PlanNodeID("bar")
    second_destination_id = PlanNodeID("baz")
    action = PlanAction("qux")
    first_arc = PlanArc(initial_node_id, first_destination_id, action)
    second_arc = PlanArc(initial_node_id, second_destination_id, action)
    plan = Plan(
        nodes=(
            PlanNode(initial_node_id),
            PlanNode(first_destination_id),
            PlanNode(second_destination_id),
        ),
        arcs=(first_arc, second_arc),
        initial=initial_node_id,
    )
    execution = PlanExecution(plan, empty_context)

    assert execution.select_arc(action) == first_arc


def test_select_arc_skips_earlier_arc_with_unsatisfied_guard(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    first_destination_id = PlanNodeID("bar")
    second_destination_id = PlanNodeID("baz")
    action = PlanAction("qux")
    first_arc = PlanArc(
        initial_node_id,
        first_destination_id,
        action,
        guard=ConstantProposition(False),
    )
    second_arc = PlanArc(initial_node_id, second_destination_id, action)
    plan = Plan(
        nodes=(
            PlanNode(initial_node_id),
            PlanNode(first_destination_id),
            PlanNode(second_destination_id),
        ),
        arcs=(first_arc, second_arc),
        initial=initial_node_id,
    )
    execution = PlanExecution(plan, empty_context)

    assert execution.select_arc(action) == second_arc


def test_satisfied_level_trigger_advances(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("baz"),
        trigger=PlanTrigger(ConstantProposition(True), TriggerMode.LEVEL),
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_triggered_action() == arc
    assert execution.current_node_id == destination_node_id


def test_unsatisfied_level_trigger_does_not_advance(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("baz"),
        trigger=PlanTrigger(ConstantProposition(False), TriggerMode.LEVEL),
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_triggered_action() is None
    assert execution.current_node_id == initial_node_id


def test_level_trigger_remains_available_after_guard_is_satisfied() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    predicate = Predicate("Foo")
    guard = predicate("baz")
    mutable_guard = _MutableValue(False)
    context = LogicalContext(
        BOOLEAN_LOGIC, FluentInterpretation((guard, mutable_guard.read))
    )
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("baz"),
        trigger=PlanTrigger(ConstantProposition(True), TriggerMode.LEVEL),
        guard=guard,
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, context)

    assert execution.apply_triggered_action() is None
    mutable_guard.value = True
    assert execution.apply_triggered_action() == arc
    assert execution.current_node_id == destination_node_id


def test_unsatisfied_guard_blocks_level_trigger(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("baz"),
        trigger=PlanTrigger(ConstantProposition(True), TriggerMode.LEVEL),
        guard=ConstantProposition(False),
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_triggered_action() is None
    assert execution.current_node_id == initial_node_id


def test_initially_satisfied_polled_edge_does_not_advance(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    trigger = PlanTrigger(ConstantProposition(True), TriggerMode.POLLED_EDGE)
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("baz"),
        trigger=trigger,
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_triggered_action() is None
    assert execution.current_node_id == initial_node_id


def test_polled_edge_advances_after_rising_satisfaction() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    mutable_value = _MutableValue(False)
    context = LogicalContext(
        BOOLEAN_LOGIC, FluentInterpretation((proposition, mutable_value.read))
    )
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("baz"),
        trigger=PlanTrigger(proposition, TriggerMode.POLLED_EDGE),
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, context)

    mutable_value.value = True
    assert execution.apply_triggered_action() == arc
    assert execution.current_node_id == destination_node_id


def test_polled_edge_is_consumed_while_guard_is_unsatisfied() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    trigger_predicate = Predicate("Foo")
    guard_predicate = Predicate("Qux")
    trigger_proposition = trigger_predicate("bar")
    guard_proposition = guard_predicate("baz")
    mutable_value = _MutableValue(False)
    mutable_guard = _MutableValue(False)
    interpretation = FluentInterpretation(
        (trigger_proposition, mutable_value.read),
        (guard_proposition, mutable_guard.read),
    )
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    action = PlanAction("baz")
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        action,
        trigger=PlanTrigger(trigger_proposition, TriggerMode.POLLED_EDGE),
        guard=guard_proposition,
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, context)

    mutable_value.value = True
    assert execution.apply_triggered_action() is None

    mutable_guard.value = True
    assert execution.apply_triggered_action() is None
    assert execution.current_node_id == initial_node_id


def test_polled_edge_ignores_change_in_other_state() -> None:
    initial_node_id = PlanNodeID("foo")
    second_node_id = PlanNodeID("bar")
    destination_node_id = PlanNodeID("baz")
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    mutable_value = _MutableValue(False)
    context = LogicalContext(
        BOOLEAN_LOGIC, FluentInterpretation((proposition, mutable_value.read))
    )
    depart_arc = PlanArc(initial_node_id, second_node_id, PlanAction("qux"))
    return_arc = PlanArc(second_node_id, initial_node_id, PlanAction("quux"))
    triggered_arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("baz"),
        trigger=PlanTrigger(proposition, TriggerMode.POLLED_EDGE),
    )
    plan = Plan(
        nodes=(
            PlanNode(initial_node_id),
            PlanNode(second_node_id),
            PlanNode(destination_node_id),
        ),
        arcs=(depart_arc, return_arc, triggered_arc),
        initial=initial_node_id,
    )
    execution = PlanExecution(plan, context)

    assert execution.apply_action(depart_arc.action) == depart_arc
    mutable_value.value = True
    assert execution.apply_action(return_arc.action) == return_arc
    assert execution.apply_triggered_action() is None
    assert execution.current_node_id == initial_node_id


def test_polled_edge_self_transition_reestablishes_baseline() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    mutable_value = _MutableValue(False)
    context = LogicalContext(
        BOOLEAN_LOGIC, FluentInterpretation((proposition, mutable_value.read))
    )
    self_arc = PlanArc(initial_node_id, initial_node_id, PlanAction("qux"))
    triggered_arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("baz"),
        trigger=PlanTrigger(proposition, TriggerMode.POLLED_EDGE),
    )
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(self_arc, triggered_arc),
        initial=initial_node_id,
    )
    execution = PlanExecution(plan, context)

    mutable_value.value = True
    assert execution.apply_action(self_arc.action) == self_arc
    assert execution.apply_triggered_action() is None
    assert execution.current_node_id == initial_node_id


def test_triggered_action_selects_first_satisfied_arc(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    first_destination_id = PlanNodeID("bar")
    second_destination_id = PlanNodeID("baz")
    action = PlanAction("qux")
    trigger = PlanTrigger(ConstantProposition(True), TriggerMode.LEVEL)
    first_arc = PlanArc(
        initial_node_id, first_destination_id, action, trigger=trigger
    )
    second_arc = PlanArc(
        initial_node_id, second_destination_id, action, trigger=trigger
    )
    plan = Plan(
        nodes=(
            PlanNode(initial_node_id),
            PlanNode(first_destination_id),
            PlanNode(second_destination_id),
        ),
        arcs=(first_arc, second_arc),
        initial=initial_node_id,
    )
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_triggered_action() == first_arc
    assert execution.current_node_id == first_destination_id


def test_triggered_action_skips_unsatisfied_trigger_with_same_action(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    first_destination_id = PlanNodeID("bar")
    second_destination_id = PlanNodeID("baz")
    action = PlanAction("qux")
    first_arc = PlanArc(
        initial_node_id,
        first_destination_id,
        action,
        trigger=PlanTrigger(ConstantProposition(False), TriggerMode.LEVEL),
    )
    second_arc = PlanArc(
        initial_node_id,
        second_destination_id,
        action,
        trigger=PlanTrigger(ConstantProposition(True), TriggerMode.LEVEL),
    )
    plan = Plan(
        nodes=(
            PlanNode(initial_node_id),
            PlanNode(first_destination_id),
            PlanNode(second_destination_id),
        ),
        arcs=(first_arc, second_arc),
        initial=initial_node_id,
    )
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_triggered_action() == second_arc
    assert execution.current_node_id == second_destination_id


def test_triggered_action_skips_guarded_arc_with_same_action(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    first_destination_id = PlanNodeID("bar")
    second_destination_id = PlanNodeID("baz")
    action = PlanAction("qux")
    trigger = PlanTrigger(ConstantProposition(True), TriggerMode.LEVEL)
    first_arc = PlanArc(
        initial_node_id,
        first_destination_id,
        action,
        trigger=trigger,
        guard=ConstantProposition(False),
    )
    second_arc = PlanArc(
        initial_node_id, second_destination_id, action, trigger=trigger
    )
    plan = Plan(
        nodes=(
            PlanNode(initial_node_id),
            PlanNode(first_destination_id),
            PlanNode(second_destination_id),
        ),
        arcs=(first_arc, second_arc),
        initial=initial_node_id,
    )
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_triggered_action() == second_arc
    assert execution.current_node_id == second_destination_id


def test_node_without_outgoing_arcs_is_not_implicitly_terminal(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    plan = Plan(
        nodes=(PlanNode(initial_node_id),), arcs=(), initial=initial_node_id
    )
    execution = PlanExecution(plan, empty_context)

    assert execution.is_terminal() is False


def test_execution_recognizes_declared_terminal_node(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    terminal_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(initial_node_id, terminal_node_id, action)
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(terminal_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
        terminal_node_ids=(terminal_node_id,),
    )
    execution = PlanExecution(plan, empty_context)

    assert execution.is_terminal() is False
    assert execution.apply_action(action) == arc
    assert execution.is_terminal() is True
