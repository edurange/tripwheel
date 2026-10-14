#!/usr/bin/env python3
# tripwheel/playground.py

"""Small demonstrations of tripwheel behavior."""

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
    Conjunction,
    ConstantProposition,
    Disjunction,
    FluentInterpretation,
    LogicalContext,
    Predicate,
    Valuation,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-14T17:08:37+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


def demo_logical_context_evaluates_assigned_atomic_proposition() -> None:
    print("Demo: LogicalContext evaluates an assigned atomic proposition")
    foo_predicate = Predicate("Foo")
    proposition = foo_predicate("bar")
    canonical_value = True
    context = LogicalContext(
        BOOLEAN_LOGIC, Valuation((proposition, canonical_value))
    )

    observed_value = context.evaluate(proposition)
    
    print(f"{canonical_value=}")
    print(f"{observed_value=}")
    success = observed_value == canonical_value
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_value " + eq_string + " canonical_value")
    
    print(f"({type(context).__name__}): ", end="")
    if success:
        print("Atomic proposition has its assigned truth value")
    else:
        print("Atomic proposition differs from its assigned truth value")
    print()


def demo_plan_execution_advances_to_action_destination_node() -> None:
    print("Demo: PlanExecution advances to an action's destination node")
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(PlanArc(initial_node_id, destination_node_id, action),),
        initial=initial_node_id,
    )
    execution = PlanExecution(
        plan, LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    )

    execution.apply_action(action)
    observed_node_id = execution.current_node_id
    
    print(f"{destination_node_id=}")
    print(f"{observed_node_id=}")
    success = observed_node_id == destination_node_id
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_node_id " + eq_string + " destination_node_id")

    print(f"({type(execution).__name__}): ", end="")
    if success:
        print("Action advances to the destination node")
    else:
        print("Action did not advance to the destination node")
    print()


class _MutableValue:
    def __init__(self, value: bool) -> None:
        self.value = value

    def read(self) -> bool:
        return self.value


def demo_fluent_interpretation_reflects_changed_source_value() -> None:
    print("Demo: FluentInterpretation reflects a changed source value")
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    mutable_value = _MutableValue(False)
    interpretation = FluentInterpretation((proposition, mutable_value.read))
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)

    context.evaluate(proposition)
    canonical_value = True
    mutable_value.value = canonical_value
    observed_value = context.evaluate(proposition)

    print(f"{canonical_value=}")
    print(f"{observed_value=}")
    success = observed_value == canonical_value
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_value " + eq_string + " canonical_value")

    print(f"({type(interpretation).__name__}): ", end="")
    if success:
        print("Re-evaluation reflects the changed source value")
    else:
        print("Re-evaluation did not reflect the changed source value")
    print()


def demo_logical_context_evaluates_conjunction_with_false_operand() -> None:
    print("Demo: LogicalContext evaluates a conjunction with a false operand")
    conjunction = Conjunction(
        ConstantProposition(True), ConstantProposition(False)
    )
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)

    expected_value = False
    observed_value = context.evaluate(conjunction)

    print(f"{expected_value=}")
    print(f"{observed_value=}")
    success = observed_value == expected_value
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_value " + eq_string + " expected_value")

    print(f"({type(context).__name__}): ", end="")
    if success:
        print("Conjunction with a false operand evaluates to false")
    else:
        print("Conjunction with a false operand did not evaluate to false")
    print()


def demo_logical_context_evaluates_disjunction_with_true_operand() -> None:
    print("Demo: LogicalContext evaluates a disjunction with a true operand")
    disjunction = Disjunction(
        ConstantProposition(True), ConstantProposition(False)
    )
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)

    expected_value = True
    observed_value = context.evaluate(disjunction)

    print(f"{expected_value=}")
    print(f"{observed_value=}")
    success = observed_value == expected_value
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_value " + eq_string + " expected_value")

    print(f"({type(context).__name__}): ", end="")
    if success:
        print("Disjunction with a true operand evaluates to true")
    else:
        print("Disjunction with a true operand did not evaluate to true")
    print()


def demo_plan_execution_rejects_action_with_unsatisfied_guard() -> None:
    print("Demo: PlanExecution rejects an action with an unsatisfied guard")
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    guard = ConstantProposition(False)
    arc = PlanArc(initial_node_id, destination_node_id, action, guard=guard)
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    execution = PlanExecution(
        plan, LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    )

    execution.apply_action(action)
    observed_node_id = execution.current_node_id

    print(f"{initial_node_id=}")
    print(f"{observed_node_id=}")
    success = observed_node_id == initial_node_id
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_node_id " + eq_string + " initial_node_id")

    print(f"({type(execution).__name__}): ", end="")
    if success:
        print("Unsatisfied guard prevents traversal")
    else:
        print("Action advanced despite an unsatisfied guard")
    print()


def demo_plan_execution_advances_on_satisfied_level_trigger() -> None:
    print("Demo: PlanExecution advances on a satisfied level trigger")
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    trigger = PlanTrigger(ConstantProposition(True), TriggerMode.LEVEL)
    arc = PlanArc(
        initial_node_id, destination_node_id, action, trigger=trigger
    )
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    execution = PlanExecution(
        plan, LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    )

    execution.apply_triggered_action()
    observed_node_id = execution.current_node_id

    print(f"{destination_node_id=}")
    print(f"{observed_node_id=}")
    success = observed_node_id == destination_node_id
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_node_id " + eq_string + " destination_node_id")

    print(f"({type(execution).__name__}): ", end="")
    if success:
        print("Satisfied level trigger advances to the destination node")
    else:
        print("Level trigger did not advance to the destination node")
    print()


def demo_plan_execution_ignores_initially_satisfied_edge_condition() -> None:
    print("Demo: PlanExecution ignores an initially satisfied edge condition")
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    trigger = PlanTrigger(ConstantProposition(True), TriggerMode.POLLED_EDGE)
    arc = PlanArc(
        initial_node_id, destination_node_id, action, trigger=trigger
    )
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    execution = PlanExecution(
        plan, LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    )

    execution.apply_triggered_action()
    observed_node_id = execution.current_node_id

    print(f"{initial_node_id=}")
    print(f"{observed_node_id=}")
    success = observed_node_id == initial_node_id
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_node_id " + eq_string + " initial_node_id")

    print(f"({type(execution).__name__}): ", end="")
    if success:
        print("Initial edge satisfaction does not advance the plan")
    else:
        print("Plan advanced without an observed rising edge")
    print()


def demo_plan_execution_advances_on_polled_rising_edge() -> None:
    print("Demo: PlanExecution advances when an edge is detected upon polling")
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    mutable_value = _MutableValue(False)
    interpretation = FluentInterpretation((proposition, mutable_value.read))
    trigger = PlanTrigger(proposition, TriggerMode.POLLED_EDGE)
    arc = PlanArc(
        initial_node_id, destination_node_id, action, trigger=trigger
    )
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    execution = PlanExecution(
        plan, LogicalContext(BOOLEAN_LOGIC, interpretation)
    )

    mutable_value.value = True
    execution.apply_triggered_action()
    observed_node_id = execution.current_node_id

    print(f"{destination_node_id=}")
    print(f"{observed_node_id=}")
    success = observed_node_id == destination_node_id
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_node_id " + eq_string + " destination_node_id")

    print(f"({type(execution).__name__}): ", end="")
    if success:
        print("Observed rising edge advances to the destination node")
    else:
        print("Rising edge did not advance to the destination node")
    print()


if __name__ == "__main__":
    demo_logical_context_evaluates_assigned_atomic_proposition()
    demo_plan_execution_advances_to_action_destination_node()
    demo_fluent_interpretation_reflects_changed_source_value()
    demo_logical_context_evaluates_conjunction_with_false_operand()
    demo_logical_context_evaluates_disjunction_with_true_operand()
    demo_plan_execution_rejects_action_with_unsatisfied_guard()
    demo_plan_execution_advances_on_satisfied_level_trigger()
    demo_plan_execution_ignores_initially_satisfied_edge_condition()
    demo_plan_execution_advances_on_polled_rising_edge()
