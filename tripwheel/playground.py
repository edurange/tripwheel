#!/usr/bin/env python3
# tripwheel/playground.py

"""Small demonstrations of tripwheel behavior."""

import sys
import time

from tripwheel.coordinator import Coordinator
from tripwheel.driver import (
    AdvancementStopCondition,
    ObservationSubscriptionExpiredError,
    PlanExecutionID,
    SerialDriver,
    TransitionCompleted,
)
from tripwheel.plan import (
    Plan,
    PlanAction,
    PlanArc,
    PlanNode,
    PlanNodeGroup,
    PlanNodeID,
    PlanNodeLabel,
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
from tripwheel.runner import CoordinatorRunner, InputPoller
from tripwheel.runtime import PlanExecution
from tripwheel.scheduler import FIFOScheduler
from tripwheel.service import (
    Service,
    ServiceDefinition,
    ServiceID,
    ServiceStateLabel,
)
from tripwheel.util.logic import BOOLEAN_LOGIC
from tripwheel.util.proposition import (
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
__date__ = "2026-10-27T01:49:59+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


PYTHON_EXECUTABLE_PATH = sys.executable
MAX_DEMONSTRATION_CYCLES = 12


class _IntermittentValue:
    value: bool
    available: bool

    def __init__(self, value: bool) -> None:
        self.value = value
        self.available = True

    def read(self) -> bool:
        if not self.available:
            raise OSError("source unavailable")
        return self.value


class _MutableValue:
    value: bool

    def __init__(self, value: bool) -> None:
        self.value = value

    def read(self) -> bool:
        return self.value


class _RunnerInputChangeSimulation:
    mutable_value: _MutableValue
    service: Service
    destination_node_id: PlanNodeID
    checks: int

    def __init__(
        self,
        mutable_value: _MutableValue,
        service: Service,
        destination_node_id: PlanNodeID,
    ) -> None:
        self.mutable_value = mutable_value
        self.service = service
        self.destination_node_id = destination_node_id
        self.checks = 0

    def change_during_idle(self, _idle_interval: float) -> None:
        self.mutable_value.value = True

    def stop_requested(self) -> bool:
        self.checks += 1
        reached = self.service.current_node_id() == self.destination_node_id
        return reached or self.checks >= MAX_DEMONSTRATION_CYCLES


def demo_coordinator_polls_executions_on_multiple_drivers() -> None:
    print("Demo: coordinator polls executions on multiple drivers")
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    proposition = ConstantProposition(True)
    trigger = PlanTrigger(proposition, TriggerMode.LEVEL)
    arc = PlanArc(
        initial_node_id, destination_node_id, action, trigger=trigger
    )
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    execution_id = PlanExecutionID("qux")
    coordinator = Coordinator()
    first_reference = coordinator.add_plan(
        plan, context, execution_id=execution_id
    )
    second_driver = coordinator.add_driver()
    second_reference = coordinator.add_plan(
        plan, context, execution_id=execution_id, driver=second_driver
    )

    expected_transitions = (
        TransitionCompleted(first_reference, arc),
        TransitionCompleted(second_reference, arc),
    )
    observed_transitions = coordinator.poll_triggers().successes

    print(f"{observed_transitions=}")
    print(f"{expected_transitions=}")
    success = observed_transitions == expected_transitions
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_transitions " + eq_string + " expected_transitions")

    print(f"({type(coordinator).__name__}): ", end="")
    if success:
        print("Both drivers advanced their executions")
    else:
        print("Coordinator did not observe the expected transitions")
    print("\n")


def demo_coordinator_queues_changed_external_input() -> None:
    print("Demo: Coordinator queues changed input without advancing service")
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    mutable_value = _MutableValue(False)
    interpretation = FluentInterpretation({proposition: mutable_value.read})
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    initial_node_id = PlanNodeID("baz")
    destination_node_id = PlanNodeID("qux")
    action = PlanAction("quux")
    trigger = PlanTrigger(proposition, TriggerMode.LEVEL)
    arc = PlanArc(
        initial_node_id, destination_node_id, action, trigger=trigger
    )
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    service_id = ServiceID("corge")
    definition = ServiceDefinition(service_id, plan)
    coordinator = Coordinator(scheduler=FIFOScheduler)
    driver = coordinator.add_driver()
    service = coordinator.add_service(
        definition, context, driver=driver, input_keys=(proposition,)
    )
    execution_reference = (driver, PlanExecutionID(service_id.value))
    coordinator.run_scheduled_turn()

    mutable_value.value = True
    coordinator.schedule_inputs_changed(proposition)
    observed_pending = coordinator.scheduled_pending()
    observed_node_id = service.current_node_id()
    expected_pending = (execution_reference,)

    print(f"{observed_pending=}")
    print(f"{expected_pending=}")
    pending_success = observed_pending == expected_pending
    eq_string = "=="
    if not pending_success:
        eq_string = "!="
    print("observed_pending " + eq_string + " expected_pending")

    print(f"{initial_node_id=}")
    print(f"{observed_node_id=}")
    state_success = observed_node_id == initial_node_id
    eq_string = "=="
    if not state_success:
        eq_string = "!="
    print("observed_node_id " + eq_string + " initial_node_id")

    success = pending_success and state_success
    print(f"({type(coordinator).__name__}): ", end="")
    if success:
        print("Changed input queued the service without advancing its plan")
    else:
        print("Changed input was not deferred as expected")
    print()


def demo_coordinator_queues_cross_driver_dependent_after_transition() -> None:
    print("Demo: Coordinator queues a registered execution on another driver")
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    canonical_arc = PlanArc(initial_node_id, destination_node_id, action)
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(canonical_arc,),
        initial=initial_node_id,
    )
    coordinator = Coordinator(scheduler=FIFOScheduler)
    source_driver = coordinator.add_driver()
    dependent_driver = coordinator.add_driver()
    service_id = ServiceID("qux")
    definition = ServiceDefinition(service_id, plan, controls=(action,))
    source_service = coordinator.add_service(definition, driver=source_driver)
    source_reference = (source_driver, PlanExecutionID(service_id.value))
    dependent_node_id = PlanNodeID("quux")
    dependent_plan = Plan(
        nodes=(PlanNode(dependent_node_id),),
        arcs=(),
        initial=dependent_node_id,
    )
    execution_reference = coordinator.add_plan(
        dependent_plan,
        execution_id=PlanExecutionID("corge"),
        driver=dependent_driver,
        input_keys=(source_reference,),
    )
    coordinator.run_scheduled_turn(max_evaluations=2)

    observed_arc = source_service.request_control(action)
    observed_references = coordinator.scheduled_pending()

    print(f"{observed_arc=}")
    print(f"{canonical_arc=}")
    transition_success = observed_arc == canonical_arc
    eq_string = "=="
    if not transition_success:
        eq_string = "!="
    print("observed_arc " + eq_string + " canonical_arc")

    print(f"{execution_reference=}")
    print(f"{observed_references=}")
    admission_success = execution_reference in observed_references
    membership_string = "in"
    if not admission_success:
        membership_string = "not in"
    print("execution_reference " + membership_string + " observed_references")

    success = transition_success and admission_success
    print(f"({type(coordinator).__name__}): ", end="")
    if success:
        print("Source transition queued registered execution on other driver")
    else:
        print("Source transition did not queue the registered execution")
    print()


def demo_coordinator_requeues_scheduled_progress_behind_waiting_work() -> None:
    print("Demo: Coordinator requeues scheduled progress behind waiting work")
    first_node_id = PlanNodeID("foo")
    second_node_id = PlanNodeID("bar")
    arc = PlanArc(
        first_node_id,
        second_node_id,
        PlanAction("baz"),
        trigger=PlanTrigger(ConstantProposition(True)),
    )
    plan = Plan(
        nodes=(PlanNode(first_node_id), PlanNode(second_node_id)),
        arcs=(arc,),
        initial=first_node_id,
    )
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    coordinator = Coordinator(scheduler=FIFOScheduler)
    first_reference = coordinator.add_plan(
        plan, context, execution_id=PlanExecutionID("qux")
    )
    second_reference = coordinator.add_plan(
        plan, context, execution_id=PlanExecutionID("quux")
    )
    expected_pending = (second_reference, first_reference)

    coordinator.run_scheduled_turn()
    observed_pending = coordinator.scheduled_pending()

    print(f"{observed_pending=}")
    print(f"{expected_pending=}")
    success = observed_pending == expected_pending
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_pending " + eq_string + " expected_pending")

    print(f"({type(coordinator).__name__}): ", end="")
    if success:
        print("Successful scheduled progression joined the back of the queue")
    else:
        print("Scheduling did not retain FIFO order after progression")
    print()


def demo_coordinator_runner_advances_after_external_change() -> None:
    print("Demo: CoordinatorRunner advances a service after an input changes")
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    value = _MutableValue(False)
    polled_inputs = {proposition: value.read}
    context = LogicalContext(
        BOOLEAN_LOGIC, FluentInterpretation(polled_inputs)
    )
    initial_node_id = PlanNodeID("baz")
    destination_node_id = PlanNodeID("qux")
    action = PlanAction("quux")
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        action,
        trigger=PlanTrigger(proposition, TriggerMode.LEVEL),
    )
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    definition = ServiceDefinition(ServiceID("corge"), plan)
    coordinator = Coordinator(scheduler=FIFOScheduler)
    service = coordinator.add_service(
        definition, context, input_keys=(proposition,)
    )
    poller = InputPoller(polled_inputs)
    simulation = _RunnerInputChangeSimulation(
        value, service, destination_node_id
    )
    runner = CoordinatorRunner(
        coordinator, poller.poll, wait=simulation.change_during_idle
    )

    runner.run(simulation.stop_requested, idle_interval=0.001)
    observed_node_id = service.current_node_id()

    print(f"{observed_node_id=}")
    print(f"{destination_node_id=}")
    success = observed_node_id == destination_node_id
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_node_id " + eq_string + " destination_node_id")

    print(f"({type(runner).__name__}): ", end="")
    if success:
        print("Runner detected the input change and advanced the service")
    else:
        print("Runner did not advance the service to its destination")
    print()


def demo_fluent_interpretation_reflects_changed_source_value() -> None:
    print("Demo: FluentInterpretation reflects a changed source value")
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    canonical_initial_value = False
    mutable_value = _MutableValue(canonical_initial_value)
    interpretation = FluentInterpretation({proposition: mutable_value.read})
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)

    observed_initial_value = context.evaluate(proposition)
    canonical_value = True
    mutable_value.value = canonical_value
    observed_value = context.evaluate(proposition)

    print(f"{canonical_initial_value=}")
    print(f"{observed_initial_value=}")
    initial_success = observed_initial_value == canonical_initial_value
    eq_string = "=="
    if not initial_success:
        eq_string = "!="
    print("observed_initial_value " + eq_string + " canonical_initial_value")

    print(f"{canonical_value=}")
    print(f"{observed_value=}")
    changed_success = observed_value == canonical_value
    eq_string = "=="
    if not changed_success:
        eq_string = "!="
    print("observed_value " + eq_string + " canonical_value")

    success = initial_success and changed_success
    print(f"({type(interpretation).__name__}): ", end="")
    if success:
        print("Re-evaluation reflects the changed source value")
    else:
        print("Re-evaluation did not reflect the changed source value")
    print()


def demo_input_poller_reports_changed_sample() -> None:
    print("Demo: InputPoller establishes baseline and reports changed sample")
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    mutable_value = _MutableValue(False)
    poller = InputPoller({proposition: mutable_value.read})

    expected_initial_changes = ()
    observed_initial_changes = poller.poll()
    mutable_value.value = True
    expected_changes = (proposition,)
    observed_changes = poller.poll()

    print(f"{observed_initial_changes=}")
    print(f"{expected_initial_changes=}")
    initial_success = observed_initial_changes == expected_initial_changes
    eq_string = "=="
    if not initial_success:
        eq_string = "!="
    print(
        "observed_initial_changes " + eq_string + " expected_initial_changes"
    )

    print(f"{observed_changes=}")
    print(f"{expected_changes=}")
    changed_success = observed_changes == expected_changes
    eq_string = "=="
    if not changed_success:
        eq_string = "!="
    print("observed_changes " + eq_string + " expected_changes")

    success = initial_success and changed_success
    print(f"({type(poller).__name__}): ", end="")
    if success:
        print("Initial sample established baseline; sample reported its key")
    else:
        print("Input sampling did not establish or report expected changes")
    print()


def demo_logical_context_evaluates_assigned_atomic_proposition() -> None:
    print("Demo: LogicalContext evaluates an assigned atomic proposition")
    foo_predicate = Predicate("Foo")
    proposition = foo_predicate("bar")
    canonical_value = True
    context = LogicalContext(
        BOOLEAN_LOGIC, Valuation({proposition: canonical_value})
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


def demo_observation_subscription_expires_on_overflow() -> None:
    print("Demo: Observation subscription reports buffer overflow on drain")
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(initial_node_id, destination_node_id, action)
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    execution_id = PlanExecutionID("qux")
    driver = SerialDriver()
    driver.create_execution(execution_id, plan)
    subscription = driver.subscribe_observations(max_pending=1)

    driver.request_action(execution_id, action)
    observed_error = None
    try:
        subscription.drain()
    except ObservationSubscriptionExpiredError as error:
        observed_error = error

    expected_error_type = ObservationSubscriptionExpiredError.__name__
    observed_error_type = None
    if observed_error:
        observed_error_type = type(observed_error).__name__

    print(f"{observed_error_type=}")
    print(f"{expected_error_type=}")
    success = isinstance(observed_error, ObservationSubscriptionExpiredError)
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_error_type " + eq_string + " expected_error_type")

    print(f"({type(subscription).__name__}): ", end="")
    if success:
        print("Overflow expired subscription instead of growing unbounded")
    else:
        print("Buffer overflow was not reported as subscription expiration")
    print()


def demo_plan_execution_advances_on_polled_rising_edge() -> None:
    print("Demo: PlanExecution advances when an edge is detected upon polling")
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    predicate = Predicate("Qux")
    proposition = predicate("quux")
    mutable_value = _MutableValue(False)
    interpretation = FluentInterpretation({proposition: mutable_value.read})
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
    execution = PlanExecution(plan)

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
    execution = PlanExecution(plan, apply_effect=acquirer.acquire)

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


def demo_serial_driver_advances_to_selected_node() -> None:
    print("Demo: SerialDriver advances through two arcs to a selected node")
    initial_node_id = PlanNodeID("foo")
    intermediate_node_id = PlanNodeID("bar")
    canonical_stop_node_id = PlanNodeID("baz")
    final_node_id = PlanNodeID("qux")
    trigger = PlanTrigger(ConstantProposition(True), TriggerMode.LEVEL)
    first_arc = PlanArc(
        initial_node_id,
        intermediate_node_id,
        PlanAction("quux"),
        trigger=trigger,
    )
    second_arc = PlanArc(
        intermediate_node_id,
        canonical_stop_node_id,
        PlanAction("corge"),
        trigger=trigger,
    )
    third_arc = PlanArc(
        canonical_stop_node_id,
        final_node_id,
        PlanAction("grault"),
        trigger=trigger,
    )
    plan = Plan(
        nodes=(
            PlanNode(initial_node_id),
            PlanNode(intermediate_node_id),
            PlanNode(canonical_stop_node_id),
            PlanNode(final_node_id),
        ),
        arcs=(first_arc, second_arc, third_arc),
        initial=initial_node_id,
    )
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    execution_id = PlanExecutionID("garply")
    driver = SerialDriver()
    driver.create_execution(execution_id, plan, context)

    driver.advance(execution_id, stop_nodes=(canonical_stop_node_id,))
    observed_node_id = driver.current_node_id(execution_id)

    print(f"{canonical_stop_node_id=}")
    print(f"{observed_node_id=}")
    success = observed_node_id == canonical_stop_node_id
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_node_id " + eq_string + " canonical_stop_node_id")

    print(f"({type(driver).__name__}): ", end="")
    if success:
        print("Advancement returned at the requested node")
    else:
        print("Advancement did not stop at the requested node")
    print()


def demo_serial_driver_advances_two_plans_after_shared_fact_changes() -> None:
    print("Demo: SerialDriver advances two plans after a shared fact changes")
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    fact = _MutableValue(False)
    interpretation = FluentInterpretation({proposition: fact.read})
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    trigger = PlanTrigger(proposition, TriggerMode.LEVEL)

    first_action = PlanAction("quux")
    first_initial_id = PlanNodeID("baz")
    first_destination_id = PlanNodeID("qux")
    first_arc = PlanArc(
        first_initial_id,
        first_destination_id,
        first_action,
        trigger=trigger,
    )
    first_plan = Plan(
        nodes=(PlanNode(first_initial_id), PlanNode(first_destination_id)),
        arcs=(first_arc,),
        initial=first_initial_id,
    )

    second_action = PlanAction("garply")
    second_initial_id = PlanNodeID("corge")
    second_destination_id = PlanNodeID("grault")
    second_arc = PlanArc(
        second_initial_id,
        second_destination_id,
        second_action,
        trigger=trigger,
    )
    second_plan = Plan(
        nodes=(PlanNode(second_initial_id), PlanNode(second_destination_id)),
        arcs=(second_arc,),
        initial=second_initial_id,
    )

    first_execution_id = PlanExecutionID("waldo")
    second_execution_id = PlanExecutionID("fred")
    driver = SerialDriver()
    driver.create_execution(first_execution_id, first_plan, context)
    driver.create_execution(second_execution_id, second_plan, context)

    fact.value = True
    driver.poll_triggers()
    observed_first_node_id = driver.current_node_id(first_execution_id)
    observed_second_node_id = driver.current_node_id(second_execution_id)

    print(f"{observed_first_node_id=}")
    print(f"{first_destination_id=}")
    first_success = observed_first_node_id == first_destination_id
    eq_string = "=="
    if not first_success:
        eq_string = "!="
    print("observed_first_node_id " + eq_string + " first_destination_id")

    print(f"{observed_second_node_id=}")
    print(f"{second_destination_id=}")
    second_success = observed_second_node_id == second_destination_id
    eq_string = "=="
    if not second_success:
        eq_string = "!="
    print("observed_second_node_id " + eq_string + " second_destination_id")

    success = first_success and second_success
    print(f"({type(driver).__name__}): ", end="")
    if success:
        print("Both plans advanced in response to the shared fact")
    else:
        print("The plans did not both advance as expected")
    print()


def demo_serial_driver_correlates_action_observations() -> None:
    print("Demo: SerialDriver correlates an action request with transition")
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(initial_node_id, destination_node_id, action)
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    execution_id = PlanExecutionID("qux")
    driver = SerialDriver()
    driver.create_execution(execution_id, plan)
    subscription = driver.subscribe_observations()

    driver.request_action(execution_id, action)
    request_observation, transition_observation = subscription.drain()
    observed_request_id = request_observation.request_id
    observed_transition_request_id = transition_observation.request_id

    print(f"{observed_request_id=}")
    print(f"{observed_transition_request_id=}")
    success = observed_transition_request_id == observed_request_id
    eq_string = "=="
    if not success:
        eq_string = "!="
    print(
        "observed_transition_request_id " + eq_string + " observed_request_id"
    )

    print(f"({type(driver).__name__}): ", end="")
    if success:
        print("The completed transition identifies its originating request")
    else:
        print("The transition does not identify the observed request")
    print()


def demo_serial_driver_notifies_subscribed_execution() -> None:
    print("Demo: SerialDriver responds to a subscribed change")
    foo_predicate = Predicate("Foo")
    foo_bar_proposition = foo_predicate("bar")
    baz_predicate = Predicate("Baz")
    baz_qux_proposition = baz_predicate("qux")
    foo_bar_fact = _MutableValue(False)
    baz_qux_fact = _MutableValue(False)
    interpretation = FluentInterpretation(
        {
            foo_bar_proposition: foo_bar_fact.read,
            baz_qux_proposition: baz_qux_fact.read,
        }
    )
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)

    first_initial_id = PlanNodeID("initial-first")
    first_final_id = PlanNodeID("final-first")
    first_action = PlanAction("first-action")
    first_trigger = PlanTrigger(foo_bar_proposition)
    first_arc = PlanArc(
        first_initial_id, first_final_id, first_action, trigger=first_trigger
    )
    first_plan = Plan(
        nodes=(PlanNode(first_initial_id), PlanNode(first_final_id)),
        arcs=(first_arc,),
        initial=first_initial_id,
    )

    second_initial_id = PlanNodeID("initial-second")
    second_final_id = PlanNodeID("final-second")
    second_action = PlanAction("second-action")
    second_trigger = PlanTrigger(baz_qux_proposition)
    second_arc = PlanArc(
        second_initial_id,
        second_final_id,
        second_action,
        trigger=second_trigger,
    )
    second_plan = Plan(
        nodes=(PlanNode(second_initial_id), PlanNode(second_final_id)),
        arcs=(second_arc,),
        initial=second_initial_id,
    )

    first_execution_id = PlanExecutionID("first")
    second_execution_id = PlanExecutionID("second")
    driver = SerialDriver()
    driver.create_execution(
        first_execution_id,
        first_plan,
        context,
        input_keys=(foo_bar_proposition,),
    )
    driver.create_execution(
        second_execution_id,
        second_plan,
        context,
        input_keys=(baz_qux_proposition,),
    )

    foo_bar_fact.value = True
    baz_qux_fact.value = True
    driver.notify_inputs_changed(foo_bar_proposition)
    observed_first_node_id = driver.current_node_id(first_execution_id)
    observed_second_node_id = driver.current_node_id(second_execution_id)

    print(f"{first_final_id=}")
    print(f"{observed_first_node_id=}")
    first_success = observed_first_node_id == first_final_id
    eq_string = "=="
    if not first_success:
        eq_string = "!="
    print("observed_first_node_id " + eq_string + " first_final_id")

    print(f"{second_initial_id=}")
    print(f"{observed_second_node_id=}")
    second_success = observed_second_node_id == second_initial_id
    eq_string = "=="
    if not second_success:
        eq_string = "!="
    print("observed_second_node_id " + eq_string + " second_initial_id")

    success = first_success and second_success
    print(f"({type(driver).__name__}): ", end="")
    if success:
        print("Only the subscribed execution advanced")
    else:
        print("Selective notification did not produce the expected states")
    print()


def demo_serial_driver_reports_guarded_arc_becoming_applicable() -> None:
    print("Demo: SerialDriver reports a guarded arc becoming applicable")
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    fact = _MutableValue(False)
    interpretation = FluentInterpretation({proposition: fact.read})
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    initial_node_id = PlanNodeID("baz")
    destination_node_id = PlanNodeID("qux")
    action = PlanAction("quux")
    arc = PlanArc(
        initial_node_id, destination_node_id, action, guard=proposition
    )
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    execution_id = PlanExecutionID("corge")
    driver = SerialDriver()
    driver.create_execution(
        execution_id,
        plan,
        context,
        input_keys=(proposition,),
        track_applicability=True,
    )
    subscription = driver.subscribe_observations()
    expected_newly_applicable_arcs = (arc,)

    fact.value = True
    driver.notify_inputs_changed(proposition)
    observed_change = subscription.drain()[0]
    observed_newly_applicable_arcs = observed_change.became_applicable

    print(f"{expected_newly_applicable_arcs=}")
    print(f"{observed_newly_applicable_arcs=}")
    success = observed_newly_applicable_arcs == expected_newly_applicable_arcs
    eq_string = "=="
    if not success:
        eq_string = "!="
    print(
        "observed_newly_applicable_arcs "
        + eq_string
        + " expected_newly_applicable_arcs"
    )

    print(f"({type(driver).__name__}): ", end="")
    if success:
        print("The input change made the guarded arc applicable")
    else:
        print("The guarded arc did not appear as newly applicable")
    print()


def demo_serial_driver_reports_inapplicable_action() -> None:
    print("Demo: SerialDriver reports a defined but inapplicable action")
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    forward_action = PlanAction("baz")
    reverse_action = PlanAction("qux")
    forward_arc = PlanArc(initial_node_id, destination_node_id, forward_action)
    reverse_arc = PlanArc(destination_node_id, initial_node_id, reverse_action)
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(forward_arc, reverse_arc),
        initial=initial_node_id,
    )
    execution_id = PlanExecutionID("quux")
    driver = SerialDriver()
    driver.create_execution(execution_id, plan)

    canonical_action = reverse_action
    result = driver.request_action_result(execution_id, canonical_action)
    observed_action = result.failures[0].action

    print(f"{canonical_action=}")
    print(f"{observed_action=}")
    success = observed_action == canonical_action
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_action " + eq_string + " canonical_action")

    print(f"({type(driver).__name__}): ", end="")
    if success:
        print("Defined but unavailable action is reported as inapplicable")
    else:
        print("Inapplicable action was not reported as requested")
    print()


def demo_serial_driver_resynchronizes_after_guard_read_failure() -> None:
    print("Demo: SerialDriver resynchronizes after a guard read failure")
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    fact = _IntermittentValue(True)
    interpretation = FluentInterpretation({proposition: fact.read})
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    initial_node_id = PlanNodeID("baz")
    first_destination_id = PlanNodeID("qux")
    second_destination_id = PlanNodeID("quux")
    unguarded_arc = PlanArc(
        initial_node_id, first_destination_id, PlanAction("corge")
    )
    guarded_arc = PlanArc(
        initial_node_id,
        second_destination_id,
        PlanAction("grault"),
        guard=proposition,
    )
    plan = Plan(
        nodes=(
            PlanNode(initial_node_id),
            PlanNode(first_destination_id),
            PlanNode(second_destination_id),
        ),
        arcs=(unguarded_arc, guarded_arc),
        initial=initial_node_id,
    )
    execution_id = PlanExecutionID("garply")
    driver = SerialDriver()
    driver.create_execution(
        execution_id, plan, context, track_applicability=True
    )
    expected_applicable_arcs = (unguarded_arc, guarded_arc)

    fact.available = False
    driver.poll_triggers(raise_on_exception=False)
    subscription = driver.subscribe_observations()
    fact.available = True
    driver.poll_triggers()
    resynchronization = subscription.drain()[0]
    observed_applicable_arcs = resynchronization.applicable_arcs

    print(f"{expected_applicable_arcs=}")
    print(f"{observed_applicable_arcs=}")
    success = observed_applicable_arcs == expected_applicable_arcs
    eq_string = "=="
    if not success:
        eq_string = "!="
    print(
        "observed_applicable_arcs " + eq_string + " expected_applicable_arcs"
    )

    print(f"({type(driver).__name__}): ", end="")
    if success:
        print("Recovery reports all currently applicable arcs")
    else:
        print("Recovered applicability snapshot is incomplete")
    print()


def demo_serial_driver_stops_after_revisiting_node() -> None:
    print("Demo: SerialDriver bounds cyclic advancement by revisiting a node")
    initial_node_id = PlanNodeID("foo")
    second_node_id = PlanNodeID("bar")
    trigger = PlanTrigger(ConstantProposition(True), TriggerMode.LEVEL)
    forward_arc = PlanArc(
        initial_node_id, second_node_id, PlanAction("baz"), trigger=trigger
    )
    reverse_arc = PlanArc(
        second_node_id, initial_node_id, PlanAction("qux"), trigger=trigger
    )
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(second_node_id)),
        arcs=(forward_arc, reverse_arc),
        initial=initial_node_id,
    )
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    execution_id = PlanExecutionID("quux")
    driver = SerialDriver()
    driver.create_execution(execution_id, plan, context)
    expected_stopping_conditions = frozenset(
        {AdvancementStopCondition.REVISITED_NODE}
    )

    result = driver.advance(execution_id)
    observed_stopping_conditions = result.stopping_conditions

    print(f"{expected_stopping_conditions=}")
    print(f"{observed_stopping_conditions=}")
    success = observed_stopping_conditions == expected_stopping_conditions
    eq_string = "=="
    if not success:
        eq_string = "!="
    print(
        "observed_stopping_conditions "
        + eq_string
        + " expected_stopping_conditions"
    )

    print(f"({type(driver).__name__}): ", end="")
    if success:
        print("Cyclic advancement returned after revisiting a node")
    else:
        print("Cyclic advancement did not report the revisit bound")
    print()


def demo_service_advances_on_exposed_control() -> None:
    print("Demo: Service advances on an exposed control")
    stopped_id = PlanNodeID("stopped")
    running_id = PlanNodeID("running")
    finished_id = PlanNodeID("finished")
    start_action = PlanAction("start")
    finish_action = PlanAction("finish")
    start_arc = PlanArc(stopped_id, running_id, start_action)
    finish_arc = PlanArc(running_id, finished_id, finish_action)
    plan = Plan(
        nodes=(
            PlanNode(stopped_id),
            PlanNode(running_id),
            PlanNode(finished_id),
        ),
        arcs=(start_arc, finish_arc),
        initial=stopped_id,
    )
    service_id = ServiceID("worker")
    execution_id = PlanExecutionID("worker-execution")
    definition = ServiceDefinition(service_id, plan, controls=(start_action,))
    driver = SerialDriver()
    service = Service(definition, driver, execution_id)

    service.request_control(start_action)
    observed_node_id = service.current_node_id()

    print(f"{running_id=}")
    print(f"{observed_node_id=}")
    success = observed_node_id == running_id
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_node_id " + eq_string + " running_id")

    print(f"({type(service).__name__}): ", end="")
    if success:
        print("Exposed control advances the service to its running state")
    else:
        print("Exposed control did not advance to the running state")
    print()


def demo_service_reports_applicable_controls_after_action() -> None:
    print("Demo: Service reports applicable controls after a state change")
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    start_action = PlanAction("baz")
    stop_action = PlanAction("qux")
    start_arc = PlanArc(initial_node_id, destination_node_id, start_action)
    stop_arc = PlanArc(destination_node_id, initial_node_id, stop_action)
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(start_arc, stop_arc),
        initial=initial_node_id,
    )
    definition = ServiceDefinition(
        ServiceID("quux"), plan, controls=(start_action, stop_action)
    )
    driver = SerialDriver()
    service = Service(definition, driver, PlanExecutionID("corge"))
    expected_controls = (stop_action,)

    service.request_control(start_action)
    observed_controls = service.applicable_controls()

    print(f"{expected_controls=}")
    print(f"{observed_controls=}")
    success = observed_controls == expected_controls
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_controls " + eq_string + " expected_controls")

    print(f"({type(service).__name__}): ", end="")
    if success:
        print("Applicable controls reflect the service's new state")
    else:
        print("Applicable controls do not reflect the new state")
    print()


def demo_service_reports_overlapping_state_labels() -> None:
    print("Demo: Service reports overlapping state-group labels")
    initial_id = PlanNodeID("initial")
    running_id = PlanNodeID("running")
    action = PlanAction("start")
    arc = PlanArc(initial_id, running_id, action)
    operational_group_label = PlanNodeLabel("operational")
    degraded_group_label = PlanNodeLabel("degraded")
    operational_group = PlanNodeGroup(operational_group_label, (running_id,))
    degraded_group = PlanNodeGroup(degraded_group_label, (running_id,))
    plan = Plan(
        nodes=(PlanNode(initial_id), PlanNode(running_id)),
        arcs=(arc,),
        initial=initial_id,
        node_groups=(operational_group, degraded_group),
    )
    available_label = ServiceStateLabel("available")
    degraded_label = ServiceStateLabel("degraded")
    group_state_labels = {
        operational_group_label: available_label,
        degraded_group_label: degraded_label,
    }
    service_id = ServiceID("worker")
    execution_id = PlanExecutionID("worker-execution")
    definition = ServiceDefinition(
        service_id,
        plan,
        controls=(action,),
        group_state_labels=group_state_labels,
    )
    driver = SerialDriver()
    service = Service(definition, driver, execution_id)
    expected_labels = (available_label, degraded_label)

    service.request_control(action)
    observed_labels = service.state_labels()

    print(f"{expected_labels=}")
    print(f"{observed_labels=}")
    success = observed_labels == expected_labels
    eq_string = "=="
    if not success:
        eq_string = "!="
    print("observed_labels " + eq_string + " expected_labels")

    print(f"({type(service).__name__}): ", end="")
    if success:
        print("Both overlapping classifications are reported")
    else:
        print("Overlapping state classifications were not preserved")
    print()


if __name__ == "__main__":
    demo_coordinator_polls_executions_on_multiple_drivers()
    demo_coordinator_queues_changed_external_input()
    demo_coordinator_queues_cross_driver_dependent_after_transition()
    demo_coordinator_requeues_scheduled_progress_behind_waiting_work()
    demo_coordinator_runner_advances_after_external_change()
    demo_fluent_interpretation_reflects_changed_source_value()
    demo_input_poller_reports_changed_sample()
    demo_logical_context_evaluates_assigned_atomic_proposition()
    demo_logical_context_evaluates_conjunction_with_false_operand()
    demo_logical_context_evaluates_disjunction_with_true_operand()
    demo_observation_subscription_expires_on_overflow()
    demo_plan_execution_advances_on_polled_rising_edge()
    demo_plan_execution_advances_on_satisfied_level_trigger()
    demo_plan_execution_advances_to_action_destination_node()
    demo_plan_execution_ignores_initially_satisfied_edge_condition()
    demo_plan_execution_rejects_action_with_unsatisfied_guard()
    demo_plan_execution_retains_process_realization()
    demo_process_effect_handler_releases_registered_execution()
    demo_process_effect_handler_terminates_registered_process()
    demo_process_execution_polls_child_exit_code()
    demo_process_execution_reports_child_exit_status()
    demo_process_return_code_source_polls_registered_execution()
    demo_realization_registry_preserves_execution_identity_on_lookup()
    demo_serial_driver_advances_to_selected_node()
    demo_serial_driver_advances_two_plans_after_shared_fact_changes()
    demo_serial_driver_correlates_action_observations()
    demo_serial_driver_notifies_subscribed_execution()
    demo_serial_driver_reports_guarded_arc_becoming_applicable()
    demo_serial_driver_reports_inapplicable_action()
    demo_serial_driver_resynchronizes_after_guard_read_failure()
    demo_serial_driver_stops_after_revisiting_node()
    demo_service_advances_on_exposed_control()
    demo_service_reports_applicable_controls_after_action()
    demo_service_reports_overlapping_state_labels()
