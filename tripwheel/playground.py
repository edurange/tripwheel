#!/usr/bin/env python3
# tripwheel/playground.py

"""Small demonstrations of tripwheel behavior."""

import sys
import time

from tripwheel.plan import (
    Plan,
    PlanAction,
    PlanArc,
    PlanNode,
    PlanNodeID,
    PlanTrigger,
    TriggerMode,
)
from tripwheel.process import (
    ProcessAcquirer,
    ProcessEffectHandler,
    ProcessExecution,
    ProcessExecutionAtom,
    ProcessReturnCodeSource,
    ProcessTermination,
)
from tripwheel.realization import (
    AcquireRealization,
    OperateRealization,
    ReleaseRealization,
    RealizationID,
    RealizationRegistry,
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
__date__ = "2026-10-16T06:11:21+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


# Run child programs with the same Python interpreter as this playground
PYTHON_EXECUTABLE_PATH = sys.executable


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
    predicate = Predicate("Qux")
    proposition = predicate("quux")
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


def demo_process_execution_reports_child_exit_status() -> None:
    print("Demo: ProcessExecution reports a child process's exit status")
    canonical_exit_code = 7
    execution_strings = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        f"raise SystemExit({canonical_exit_code})",
    )
    atom = ProcessExecutionAtom(execution_strings)
    execution = ProcessExecution(atom)

    try:
        observed_exit_code = execution.wait(timeout=5)
    finally:
        if execution.is_running():
            execution.kill()
            execution.wait(timeout=5)

    print(f"{canonical_exit_code=}")
    print(f"{observed_exit_code=}")
    success = observed_exit_code == canonical_exit_code
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_exit_code " + eq_string + " canonical_exit_code")

    print(f"({type(execution).__name__}): ", end="")
    if success:
        print("Child process exit status is reported correctly")
    else:
        print("Child process exit status differs from the supplied value")
    print()


def demo_realization_registry_preserves_execution_identity_on_lookup() -> None:
    print("Demo: RealizationRegistry retrieves the same execution object")
    execution_strings = (PYTHON_EXECUTABLE_PATH, "-c", "pass")
    atom = ProcessExecutionAtom(execution_strings)
    execution = ProcessExecution(atom)
    registry = RealizationRegistry()
    realization_id = RealizationID("foo")

    try:
        registry.bind(realization_id, execution)
        observed_execution = registry.lookup(realization_id)
    finally:
        if execution.is_running():
            execution.kill()
        execution.wait(timeout=5)

    print(f"{execution=}")
    print(f"{observed_execution=}")
    success = observed_execution is execution
    identity_string = "is"
    if not success:
        identity_string = "is not"
    print("observed_execution " + identity_string + " execution")

    print(f"({type(registry).__name__}): ", end="")
    if success:
        print("Lookup retrieves the original execution object")
    else:
        print("Lookup returned a different execution object")
    print()


def demo_plan_execution_retains_process_realization() -> None:
    print("Demo: PlanExecution retains a process after transition")
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    realization_id = RealizationID("baz")
    execution_strings = (PYTHON_EXECUTABLE_PATH, "-c", "pass")
    request_atom = ProcessExecutionAtom(execution_strings)
    request = AcquireRealization(realization_id, request_atom)
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("qux"),
        effect=request,
    )
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    registry = RealizationRegistry()
    acquirer = ProcessAcquirer(registry)
    execution = PlanExecution(
        plan, LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION), acquirer.acquire
    )

    try:
        execution.apply_action(arc.action)
        observed_execution = registry.lookup(realization_id)
    finally:
        managed_execution = registry.lookup(realization_id)
        if isinstance(managed_execution, ProcessExecution):
            if managed_execution.is_running():
                managed_execution.kill()
            managed_execution.wait(timeout=5)
            registry.release(realization_id)

    print(f"{observed_execution=}")
    success = isinstance(observed_execution, ProcessExecution)
    print(f"({type(execution).__name__}): ", end="")
    if success:
        print("Transition retains a process realization in the registry")
    else:
        print("Transition did not retain a process realization")
    print()


def demo_process_effect_handler_terminates_registered_process() -> None:
    print("Demo: ProcessEffectHandler terminates a registered process")
    execution_strings = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        "import threading; threading.Event().wait()",
    )
    atom = ProcessExecutionAtom(execution_strings)
    execution = ProcessExecution(atom)
    registry = RealizationRegistry()
    realization_id = RealizationID("foo")
    registry.bind(realization_id, execution)
    handler = ProcessEffectHandler(registry)
    effect = OperateRealization(realization_id, ProcessTermination(timeout=5))
    expected_running = False

    try:
        handler.apply(effect)
        observed_running = execution.is_running()
    finally:
        if execution.is_running():
            execution.kill()
        execution.wait(timeout=5)
        registry.release(realization_id)

    print(f"{expected_running=}")
    print(f"{observed_running=}")
    success = observed_running == expected_running
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_running " + eq_string + " expected_running")

    print(f"({type(handler).__name__}): ", end="")
    if success:
        print("Process termination was confirmed")
    else:
        print("Process remained running after termination")
    print()


def demo_process_effect_handler_releases_registered_execution() -> None:
    print("Demo: ProcessEffectHandler releases a registered execution")
    execution_strings = (PYTHON_EXECUTABLE_PATH, "-c", "pass")
    atom = ProcessExecutionAtom(execution_strings)
    execution = ProcessExecution(atom)
    registry = RealizationRegistry()
    realization_id = RealizationID("foo")
    registry.bind(realization_id, execution)
    handler = ProcessEffectHandler(registry)
    effect = ReleaseRealization(realization_id)
    expected_binding = None

    try:
        handler.apply(effect)
        observed_binding = registry.lookup(realization_id)
    finally:
        if execution.is_running():
            execution.kill()
        execution.wait(timeout=5)

    print(f"{expected_binding=}")
    print(f"{observed_binding=}")
    success = observed_binding is expected_binding
    identity_string = "is"
    if not success:
        identity_string = "is not"
    print("observed_binding " + identity_string + " expected_binding")

    print(f"({type(handler).__name__}): ", end="")
    if success:
        print("Release removed the realization binding")
    else:
        print("Realization binding was retained")
    print()


def demo_process_execution_polls_child_exit_code() -> None:
    print("Demo: ProcessExecution polls a child process's exit code")
    canonical_exit_code = 7
    execution_strings = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        f"raise SystemExit({canonical_exit_code})",
    )
    atom = ProcessExecutionAtom(execution_strings)
    execution = ProcessExecution(atom)

    try:
        deadline = time.monotonic() + 5
        observed_exit_code = execution.poll_return_code()
        while observed_exit_code is None and time.monotonic() < deadline:
            time.sleep(0.01)
            observed_exit_code = execution.poll_return_code()
    finally:
        if execution.is_running():
            execution.kill()
        execution.wait(timeout=5)

    print(f"{canonical_exit_code=}")
    print(f"{observed_exit_code=}")
    success = observed_exit_code == canonical_exit_code
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_exit_code " + eq_string + " canonical_exit_code")

    print(f"({type(execution).__name__}): ", end="")
    if success:
        print("Polling observed the child process exit code")
    else:
        print("Polling did not observe the expected exit code")
    print()


def demo_process_return_code_source_polls_registered_execution() -> None:
    print("Demo: ProcessReturnCodeSource polls a registered process exit")
    canonical_exit_code = 7
    execution_strings = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        f"raise SystemExit({canonical_exit_code})",
    )
    atom = ProcessExecutionAtom(execution_strings)
    execution = ProcessExecution(atom)
    registry = RealizationRegistry()
    realization_id = RealizationID("foo")
    registry.bind(realization_id, execution)
    source = ProcessReturnCodeSource(registry, realization_id)

    try:
        execution.wait(timeout=5)
        observed_exit_code = source.poll_return_code()
    finally:
        if execution.is_running():
            execution.kill()
        execution.wait(timeout=5)
        registry.release(realization_id)

    print(f"{canonical_exit_code=}")
    print(f"{observed_exit_code=}")
    success = observed_exit_code == canonical_exit_code
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_exit_code " + eq_string + " canonical_exit_code")

    print(f"({type(source).__name__}): ", end="")
    if success:
        print("Polled the return code through the realization identity")
    else:
        print("Did not observe the expected return code")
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
    demo_process_execution_reports_child_exit_status()
    demo_realization_registry_preserves_execution_identity_on_lookup()
    demo_plan_execution_retains_process_realization()
    demo_process_effect_handler_terminates_registered_process()
    demo_process_effect_handler_releases_registered_execution()
    demo_process_execution_polls_child_exit_code()
    demo_process_return_code_source_polls_registered_execution()
