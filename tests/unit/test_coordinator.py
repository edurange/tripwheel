#!/usr/bin/env python3
# tests/unit/test_coordinator.py

"""Tests for coordination of plan executions and services."""

import pytest

from tripwheel.coordinator import Coordinator
from tripwheel.driver import (
    ApplicabilityChanged,
    ExecutionOperationError,
    CoordinationExceptionsError,
    PlanExecutionAlreadyExistsError,
    PlanExecutionID,
    SerialDriver,
    TransitionCompleted,
)
from tripwheel.effect import PlanEffect
from tripwheel.plan import (
    Plan,
    PlanAction,
    PlanArc,
    PlanNode,
    PlanNodeID,
    PlanTrigger,
)
from tripwheel.service import ServiceDefinition, ServiceID
from tripwheel.util.logic import BOOLEAN_LOGIC
from tripwheel.util.proposition import LogicalContext, Predicate, Valuation

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-23T01:12:34+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


def _two_node_plan() -> tuple[Plan, PlanArc]:
    stopped_id = PlanNodeID("stopped")
    running_id = PlanNodeID("running")
    start_action = PlanAction("start")
    start_arc = PlanArc(stopped_id, running_id, start_action)
    plan = Plan(
        nodes=(PlanNode(stopped_id), PlanNode(running_id)),
        arcs=(start_arc,),
        initial=stopped_id,
    )
    return plan, start_arc


class _StubEffect(PlanEffect):
    pass


def _fail_effect(_effect: PlanEffect) -> None:
    raise OSError("cannot apply")


def test_coordinator_accepts_explicit_service_execution_id() -> None:
    plan, start_arc = _two_node_plan()
    definition = ServiceDefinition(ServiceID("worker"), plan)
    first_id = PlanExecutionID("first-worker")
    second_id = PlanExecutionID("second-worker")
    coordinator = Coordinator()

    first_service = coordinator.add_service(definition, execution_id=first_id)
    second_service = coordinator.add_service(
        definition, execution_id=second_id
    )

    default_driver = coordinator.default_driver
    assert first_service is not second_service
    assert coordinator.services() == (first_service, second_service)
    assert coordinator.references() == (
        (default_driver, first_id),
        (default_driver, second_id),
    )
    assert default_driver.current_node_id(first_id) == start_arc.source
    assert default_driver.current_node_id(second_id) == start_arc.source


def test_coordinator_forwards_input_notifications() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    waiting_id = PlanNodeID("waiting")
    ready_id = PlanNodeID("ready")
    advance_action = PlanAction("advance")
    trigger = PlanTrigger(proposition)
    arc = PlanArc(waiting_id, ready_id, advance_action, trigger=trigger)
    plan = Plan(
        nodes=(PlanNode(waiting_id), PlanNode(ready_id)),
        arcs=(arc,),
        initial=waiting_id,
    )
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    execution_id = PlanExecutionID("worker")
    coordinator = Coordinator()

    reference = coordinator.add_plan(
        plan, context, execution_id=execution_id, input_keys=(proposition,)
    )

    driver = coordinator.default_driver
    assert reference == (driver, execution_id)
    assert coordinator.notify_inputs_changed("unrelated").successes == ()
    assert driver.current_node_id(execution_id) == waiting_id
    results = coordinator.notify_inputs_changed(proposition)
    assert results.successes == (TransitionCompleted(reference, arc),)
    assert driver.current_node_id(execution_id) == ready_id


def test_coordinator_forwards_plan_applicability_tracking() -> None:
    plan, start_arc = _two_node_plan()
    execution_id = PlanExecutionID("worker")
    coordinator = Coordinator()
    coordinator.add_plan(
        plan, execution_id=execution_id, track_applicability=True
    )
    driver = coordinator.default_driver
    subscription = driver.subscribe_observations()

    assert driver.request_action(execution_id, start_arc.action) == start_arc
    observations = subscription.drain()
    assert len(observations) == 3
    assert isinstance(observations[2], ApplicabilityChanged)
    assert observations[2].execution_id == execution_id
    assert observations[2].became_inapplicable == (start_arc,)


def test_coordinator_forwards_service_applicability_tracking() -> None:
    plan, start_arc = _two_node_plan()
    definition = ServiceDefinition(
        ServiceID("worker"), plan, controls=(start_arc.action,)
    )
    coordinator = Coordinator()
    service = coordinator.add_service(definition, track_applicability=True)
    subscription = coordinator.default_driver.subscribe_observations()

    assert service.request_control(start_arc.action) == start_arc
    observations = subscription.drain()
    assert len(observations) == 3
    assert isinstance(observations[2], ApplicabilityChanged)
    assert observations[2].became_inapplicable == (start_arc,)


def test_coordinator_forwards_variadic_inputs_across_drivers() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    tuple_key = ("baz", "qux")
    other_key = "quux"
    initial_id = PlanNodeID("corge")
    final_id = PlanNodeID("grault")
    arc = PlanArc(
        initial_id,
        final_id,
        PlanAction("waldo"),
        trigger=PlanTrigger(proposition),
    )
    plan = Plan(
        nodes=(PlanNode(initial_id), PlanNode(final_id)),
        arcs=(arc,),
        initial=initial_id,
    )
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    execution_id = PlanExecutionID("fred")
    first_driver = SerialDriver()
    second_driver = SerialDriver()
    coordinator = Coordinator(first_driver)
    first_reference = coordinator.add_plan(
        plan, context, execution_id=execution_id, input_keys=(tuple_key,)
    )
    second_reference = coordinator.add_plan(
        plan,
        context,
        execution_id=execution_id,
        driver=second_driver,
        input_keys=(other_key,),
    )

    assert coordinator.notify_inputs_changed(*tuple_key).successes == ()
    assert first_driver.current_node_id(execution_id) == initial_id
    observed_results = coordinator.notify_inputs_changed(tuple_key, other_key)

    assert observed_results.successes == (
        TransitionCompleted(first_reference, arc),
        TransitionCompleted(second_reference, arc),
    )
    assert first_driver.current_node_id(execution_id) == final_id
    assert second_driver.current_node_id(execution_id) == final_id


def test_coordinator_leaves_duplicate_rejection_to_driver() -> None:
    plan, start_arc = _two_node_plan()
    service_id = ServiceID("worker")
    definition = ServiceDefinition(service_id, plan)
    execution_id = PlanExecutionID(service_id.value)
    coordinator = Coordinator()
    service = coordinator.add_service(definition)

    default_driver = coordinator.default_driver
    with pytest.raises(PlanExecutionAlreadyExistsError):
        coordinator.add_plan(plan, execution_id=execution_id)
    assert coordinator.services() == (service,)
    assert coordinator.references() == ((default_driver, execution_id),)
    assert default_driver.current_node_id(execution_id) == start_arc.source


def test_coordinator_polls_distinct_drivers() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    waiting_id = PlanNodeID("baz")
    ready_id = PlanNodeID("qux")
    advance_action = PlanAction("quux")
    arc = PlanArc(
        waiting_id, ready_id, advance_action, trigger=PlanTrigger(proposition)
    )
    plan = Plan(
        nodes=(PlanNode(waiting_id), PlanNode(ready_id)),
        arcs=(arc,),
        initial=waiting_id,
    )
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    first_driver = SerialDriver()
    second_driver = SerialDriver()
    execution_id = PlanExecutionID("corge")
    coordinator = Coordinator(first_driver)
    first_reference = coordinator.add_plan(
        plan, context, execution_id=execution_id, input_keys=(proposition,)
    )
    second_reference = coordinator.add_plan(
        plan,
        context,
        execution_id=execution_id,
        driver=second_driver,
        input_keys=(proposition,),
    )

    observed_transitions = coordinator.poll_triggers().successes

    assert observed_transitions == (
        TransitionCompleted(first_reference, arc),
        TransitionCompleted(second_reference, arc),
    )
    assert first_driver.current_node_id(execution_id) == ready_id
    assert second_driver.current_node_id(execution_id) == ready_id


def test_coordinator_polls_other_drivers_after_exception() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    trigger = PlanTrigger(proposition)
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    failed_arc = PlanArc(
        PlanNodeID("failed-start"),
        PlanNodeID("failed-finish"),
        PlanAction("advance"),
        trigger=trigger,
        effect=_StubEffect(),
    )
    successful_arc = PlanArc(
        PlanNodeID("success-start"),
        PlanNodeID("success-finish"),
        PlanAction("advance"),
        trigger=trigger,
    )
    failed_plan = Plan(
        nodes=(PlanNode(failed_arc.source), PlanNode(failed_arc.destination)),
        arcs=(failed_arc,),
        initial=failed_arc.source,
    )
    successful_plan = Plan(
        nodes=(
            PlanNode(successful_arc.source),
            PlanNode(successful_arc.destination),
        ),
        arcs=(successful_arc,),
        initial=successful_arc.source,
    )
    failed_id = PlanExecutionID("failed")
    successful_id = PlanExecutionID("successful")
    failed_driver = SerialDriver()
    successful_driver = SerialDriver()
    coordinator = Coordinator(failed_driver)
    coordinator.add_plan(
        failed_plan,
        context,
        execution_id=failed_id,
        apply_effect=_fail_effect,
    )
    coordinator.add_plan(
        successful_plan,
        context,
        execution_id=successful_id,
        driver=successful_driver,
    )
    subscription = successful_driver.subscribe_observations()

    with pytest.raises(CoordinationExceptionsError) as captured:
        coordinator.poll_triggers()

    result = captured.value.result
    exceptions = result.exceptions
    assert len(exceptions) == 1
    exception = exceptions[0]
    assert isinstance(exception, ExecutionOperationError)
    assert exception.execution_id == (failed_driver, failed_id)
    assert (
        successful_driver.current_node_id(successful_id)
        == successful_arc.destination
    )
    execution_id = (successful_driver, successful_id)
    assert result.successes == (
        TransitionCompleted(execution_id, successful_arc),
    )
    assert subscription.drain() == (
        TransitionCompleted(successful_id, successful_arc),
    )


def test_coordinator_polls_shared_driver_once() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    trigger = PlanTrigger(proposition)
    initial_id = PlanNodeID("baz")
    intermediate_id = PlanNodeID("qux")
    final_id = PlanNodeID("quux")
    first_arc = PlanArc(
        initial_id, intermediate_id, PlanAction("corge"), trigger=trigger
    )
    second_arc = PlanArc(
        intermediate_id, final_id, PlanAction("grault"), trigger=trigger
    )
    plan = Plan(
        nodes=(
            PlanNode(initial_id),
            PlanNode(intermediate_id),
            PlanNode(final_id),
        ),
        arcs=(first_arc, second_arc),
        initial=initial_id,
    )
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    execution_id = PlanExecutionID("garply")
    coordinator = Coordinator()
    reference = coordinator.add_plan(
        plan, context, execution_id=execution_id, input_keys=(proposition,)
    )
    other_execution_id = PlanExecutionID("waldo")
    other_reference = coordinator.add_plan(
        plan,
        context,
        execution_id=other_execution_id,
        input_keys=(proposition,),
    )

    observed_transitions = coordinator.poll_triggers().successes

    assert observed_transitions == (
        TransitionCompleted(reference, first_arc),
        TransitionCompleted(other_reference, first_arc),
    )
    assert (
        coordinator.default_driver.current_node_id(execution_id)
        == intermediate_id
    )
    assert (
        coordinator.default_driver.current_node_id(other_execution_id)
        == intermediate_id
    )


def test_coordinator_registers_plan_and_returns_service_directly() -> None:
    plan, start_arc = _two_node_plan()
    service_id = ServiceID("worker")
    definition = ServiceDefinition(
        service_id, plan, controls=(start_arc.action,)
    )
    plan_execution_id = PlanExecutionID("maintenance")
    service_execution_id = PlanExecutionID(service_id.value)
    coordinator = Coordinator()

    plan_reference = coordinator.add_plan(plan, execution_id=plan_execution_id)
    service = coordinator.add_service(definition)

    default_driver = coordinator.default_driver
    assert plan_reference == (default_driver, plan_execution_id)
    assert coordinator.references() == (
        plan_reference,
        (default_driver, service_execution_id),
    )
    assert coordinator.services() == (service,)
    assert service.id == service_id
    assert service.request_control(start_arc.action) == start_arc
    assert (
        default_driver.current_node_id(plan_execution_id) == start_arc.source
    )


def test_coordinator_registers_same_execution_id_on_distinct_drivers() -> None:
    plan, start_arc = _two_node_plan()
    execution_id = PlanExecutionID("worker")
    default_driver = SerialDriver()
    other_driver = SerialDriver()
    coordinator = Coordinator(default_driver)

    first_reference = coordinator.add_plan(plan, execution_id=execution_id)
    second_reference = coordinator.add_plan(
        plan, execution_id=execution_id, driver=other_driver
    )

    assert first_reference == (default_driver, execution_id)
    assert second_reference == (other_driver, execution_id)
    assert (
        default_driver.request_action(execution_id, start_arc.action)
        == start_arc
    )
    assert (
        default_driver.current_node_id(execution_id) == start_arc.destination
    )
    assert other_driver.current_node_id(execution_id) == start_arc.source


def test_coordinator_registration_snapshot() -> None:
    plan, _start_arc = _two_node_plan()
    definition = ServiceDefinition(ServiceID("worker"), plan)
    execution_id = PlanExecutionID("instance")
    first_driver = SerialDriver()
    second_driver = SerialDriver()
    coordinator = Coordinator(first_driver)
    plan_reference = coordinator.add_plan(
        plan, execution_id=PlanExecutionID("plain")
    )
    first_service = coordinator.add_service(
        definition, execution_id=execution_id
    )
    second_service = coordinator.add_service(
        definition, execution_id=execution_id, driver=second_driver
    )
    registrations = coordinator.registrations()

    assert dict(registrations) == {
        plan_reference: None,
        (first_driver, execution_id): first_service,
        (second_driver, execution_id): second_service,
    }
    later_reference = coordinator.add_plan(
        plan, execution_id=PlanExecutionID("later")
    )
    assert later_reference not in registrations
    assert coordinator.registrations()[later_reference] is None


def test_coordinator_returns_partial_success_with_exceptions() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    trigger = PlanTrigger(proposition)
    failed_arc = PlanArc(
        PlanNodeID("failed-start"),
        PlanNodeID("failed-finish"),
        PlanAction("advance"),
        trigger=trigger,
        effect=_StubEffect(),
    )
    completed_arc = PlanArc(
        PlanNodeID("completed-start"),
        PlanNodeID("completed-finish"),
        PlanAction("advance"),
        trigger=trigger,
    )
    failed_plan = Plan(
        nodes=(PlanNode(failed_arc.source), PlanNode(failed_arc.destination)),
        arcs=(failed_arc,),
        initial=failed_arc.source,
    )
    completed_plan = Plan(
        nodes=(
            PlanNode(completed_arc.source),
            PlanNode(completed_arc.destination),
        ),
        arcs=(completed_arc,),
        initial=completed_arc.source,
    )
    failed_driver = SerialDriver()
    completed_driver = SerialDriver()
    failed_id = PlanExecutionID("failed")
    completed_id = PlanExecutionID("completed")
    coordinator = Coordinator(failed_driver)
    coordinator.add_plan(
        failed_plan, context, execution_id=failed_id, apply_effect=_fail_effect
    )
    coordinator.add_plan(
        completed_plan,
        context,
        execution_id=completed_id,
        driver=completed_driver,
    )

    result = coordinator.poll_triggers(raise_on_exception=False)

    execution_id = (completed_driver, completed_id)
    assert result.successes == (
        TransitionCompleted(execution_id, completed_arc),
    )
    assert len(result.exceptions) == 1
    assert result.exceptions[0].execution_id == (failed_driver, failed_id)


def test_coordinator_service_can_select_another_driver() -> None:
    plan, start_arc = _two_node_plan()
    service_id = ServiceID("worker")
    execution_id = PlanExecutionID(service_id.value)
    definition = ServiceDefinition(service_id, plan)
    alternate_driver = SerialDriver()
    coordinator = Coordinator()

    service = coordinator.add_service(definition, driver=alternate_driver)

    assert coordinator.services() == (service,)
    assert coordinator.references() == ((alternate_driver, execution_id),)
    assert alternate_driver.current_node_id(execution_id) == start_arc.source
