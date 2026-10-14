#!/usr/bin/env python3
# tests/unit/test_runtime.py

"""Unit tests for action selection and plan traversal."""

from tripwheel.plan import Plan, PlanAction, PlanArc, PlanNode, PlanNodeID
from tripwheel.runtime import PlanExecution
from tripwheel.util.proposition import (
    BOOLEAN_LOGIC,
    EMPTY_VALUATION,
    ConstantProposition,
    LogicalContext,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-14T20:18:42+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


def test_apply_action_traverses_matching_arc() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(initial_node_id, destination_node_id, action)
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    execution = PlanExecution(
        plan, LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    )

    assert execution.apply_action(action) == arc
    assert execution.current_node_id == destination_node_id


def test_apply_action_ignores_unavailable_action() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    arc = PlanArc(initial_node_id, destination_node_id, PlanAction("baz"))
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    execution = PlanExecution(
        plan, LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    )

    assert execution.apply_action(PlanAction("qux")) is None
    assert execution.current_node_id == initial_node_id


def test_unsatisfied_guard_prevents_action_traversal() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(
        initial_node_id, destination_node_id, action,
        guard=ConstantProposition(False),
    )
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    execution = PlanExecution(
        plan, LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    )

    assert execution.apply_action(action) is None
    assert execution.current_node_id == initial_node_id


def test_satisfied_guard_allows_action_traversal() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(
        initial_node_id, destination_node_id, action,
        guard=ConstantProposition(True),
    )
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    execution = PlanExecution(
        plan, LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    )

    assert execution.apply_action(action) == arc
    assert execution.current_node_id == destination_node_id


def test_select_arc_prefers_first_applicable_in_declaration_order() -> None:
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
    execution = PlanExecution(
        plan, LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    )

    assert execution.select_arc(action) == first_arc


def test_select_arc_skips_earlier_arc_with_unsatisfied_guard() -> None:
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
    execution = PlanExecution(
        plan, LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    )

    assert execution.select_arc(action) == second_arc
