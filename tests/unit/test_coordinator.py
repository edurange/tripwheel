#!/usr/bin/env python3
# tests/unit/test_coordinator.py

"""Tests for coordination of plan executions and services."""

import pytest

from tripwheel.coordinator import (
    Coordinator,
    CoordinatorID,
    CoordinatorIDUnavailableError,
    DriverAlreadyManagedError,
    DriverHandle,
    DriverHandleNotFoundError,
    DriverID,
    DriverIDUnavailableError,
)
from tripwheel.driver import (
    ActionInapplicable,
    ActionRequestID,
    ActionRequested,
    AdvancementResult,
    AdvancementStopCondition,
    ApplicabilityChanged,
    CoordinationExceptionsError,
    ExecutionOperationError,
    ObservationSubscriptionExpiredError,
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
__date__ = "2026-10-25T16:45:19+00:00"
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


def test_coordinator_accepts_explicit_identity() -> None:
    explicit_id = CoordinatorID("foo")
    coordinator = Coordinator(coordinator_id=explicit_id)

    assert coordinator.id == explicit_id
    del coordinator
    with pytest.raises(CoordinatorIDUnavailableError):
        Coordinator(coordinator_id=explicit_id)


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

    default_handle = DriverHandle(coordinator.id, DriverID("default"))
    assert first_service is not second_service
    assert coordinator.services() == (first_service, second_service)
    assert coordinator.references() == (
        (default_handle, first_id),
        (default_handle, second_id),
    )
    assert first_service.current_node_id() == start_arc.source
    assert second_service.current_node_id() == start_arc.source


def test_coordinator_advance_qualifies_exceptions() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    initial_id = PlanNodeID("baz")
    intermediate_id = PlanNodeID("qux")
    final_id = PlanNodeID("quux")
    trigger = PlanTrigger(proposition)
    first_arc = PlanArc(
        initial_id, intermediate_id, PlanAction("corge"), trigger=trigger
    )
    failed_arc = PlanArc(
        intermediate_id,
        final_id,
        PlanAction("grault"),
        trigger=trigger,
        effect=_StubEffect(),
    )
    plan = Plan(
        nodes=(
            PlanNode(initial_id),
            PlanNode(intermediate_id),
            PlanNode(final_id),
        ),
        arcs=(first_arc, failed_arc),
        initial=initial_id,
    )
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    coordinator = Coordinator()
    reference = coordinator.add_plan(
        plan,
        context,
        execution_id=PlanExecutionID("garply"),
        apply_effect=_fail_effect,
    )

    result = coordinator.advance(reference, raise_on_exception=False)

    assert result.successes == (TransitionCompleted(reference, first_arc),)
    assert len(result.exceptions) == 1
    assert result.exceptions[0].execution_id == reference
    assert result.stopping_conditions == frozenset()
    with pytest.raises(CoordinationExceptionsError) as captured:
        coordinator.advance(reference)
    assert captured.value.result.exceptions[0].execution_id == reference
    assert isinstance(captured.value.result, AdvancementResult)
    assert captured.value.result.stopping_conditions == frozenset()


def test_coordinator_advance_qualifies_transitions_and_stops() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    first_id = PlanNodeID("baz")
    second_id = PlanNodeID("qux")
    trigger = PlanTrigger(proposition)
    first_arc = PlanArc(
        first_id, second_id, PlanAction("quux"), trigger=trigger
    )
    second_arc = PlanArc(
        second_id, first_id, PlanAction("corge"), trigger=trigger
    )
    plan = Plan(
        nodes=(PlanNode(first_id), PlanNode(second_id)),
        arcs=(first_arc, second_arc),
        initial=first_id,
    )
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    execution_id = PlanExecutionID("grault")
    coordinator = Coordinator()
    first_reference = coordinator.add_plan(
        plan, context, execution_id=execution_id
    )
    second_driver = coordinator.add_driver()
    second_reference = coordinator.add_plan(
        plan, context, execution_id=execution_id, driver=second_driver
    )

    result = coordinator.advance(
        first_reference,
        max_transitions=2,
        stop_nodes=(first_id,),
        stop_if_initial=False,
    )

    assert result.successes == (
        TransitionCompleted(first_reference, first_arc),
        TransitionCompleted(first_reference, second_arc),
    )
    stopping_conditions = result.stopping_conditions
    assert AdvancementStopCondition.STOP_NODE in stopping_conditions
    assert AdvancementStopCondition.REVISITED_NODE in stopping_conditions
    assert AdvancementStopCondition.TRANSITION_LIMIT in stopping_conditions
    other_result = coordinator.advance(
        second_reference, stop_nodes=(first_id,)
    )
    assert other_result.successes == ()
    stopping_conditions = other_result.stopping_conditions
    assert AdvancementStopCondition.STOP_NODE in stopping_conditions


def test_coordinator_allocates_distinct_identities() -> None:
    first = Coordinator()
    second = Coordinator()

    assert first.id != second.id


def test_coordinator_allocates_driver_handles() -> None:
    coordinator = Coordinator()
    first_handle = coordinator.add_driver()
    second_handle = coordinator.add_driver(driver_id=DriverID("foo"))
    third_handle = coordinator.add_driver()

    assert first_handle == DriverHandle(coordinator.id, DriverID("driver-0"))
    assert second_handle == DriverHandle(coordinator.id, DriverID("foo"))
    assert third_handle == DriverHandle(coordinator.id, DriverID("driver-1"))
    assert first_handle != second_handle


def test_coordinator_creates_default_driver_on_first_use() -> None:
    plan, _arc = _two_node_plan()
    coordinator = Coordinator()
    execution_id = PlanExecutionID("foo")

    assert coordinator._drivers == {}

    reference = coordinator.add_plan(plan, execution_id=execution_id)

    assert reference == (
        DriverHandle(coordinator.id, DriverID("default")),
        execution_id,
    )
    assert DriverID("default") in coordinator._drivers
    with pytest.raises(DriverIDUnavailableError):
        coordinator.add_driver(driver_id=DriverID("default"))


def test_coordinator_explicitly_creates_default_driver() -> None:
    coordinator = Coordinator()
    plan, arc = _two_node_plan()
    execution_id = PlanExecutionID("foo")

    assert coordinator._drivers == {}

    handle = coordinator.add_driver(
        SerialDriver, driver_id=DriverID("default")
    )

    assert handle == DriverHandle(coordinator.id, DriverID("default"))
    assert DriverID("default") in coordinator._drivers

    reference = coordinator.add_plan(plan, execution_id=execution_id)

    assert reference == (handle, execution_id)
    assert coordinator.request_action(reference, arc.action) == arc
    assert len(coordinator._drivers) == 1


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

    assert reference == (
        DriverHandle(coordinator.id, DriverID("default")),
        execution_id,
    )
    assert coordinator.notify_inputs_changed("unrelated").successes == ()
    results = coordinator.notify_inputs_changed(proposition)
    assert results.successes == (TransitionCompleted(reference, arc),)


def test_coordinator_forwards_plan_applicability_tracking() -> None:
    plan, start_arc = _two_node_plan()
    execution_id = PlanExecutionID("foo")
    coordinator = Coordinator()
    reference = coordinator.add_plan(
        plan, execution_id=execution_id, track_applicability=True
    )
    subscription = coordinator.subscribe_observations()

    assert coordinator.request_action(reference, start_arc.action) == start_arc
    observations = subscription.drain()
    assert len(observations) == 3
    assert isinstance(observations[2], ApplicabilityChanged)
    assert observations[2].execution_id == execution_id
    assert observations[2].became_inapplicable == (start_arc,)


def test_coordinator_forwards_service_applicability_tracking() -> None:
    plan, start_arc = _two_node_plan()
    definition = ServiceDefinition(
        ServiceID("foo"), plan, controls=(start_arc.action,)
    )
    coordinator = Coordinator()
    service = coordinator.add_service(definition, track_applicability=True)
    subscription = coordinator.subscribe_observations()

    assert service.request_control(start_arc.action) == start_arc
    observations = subscription.drain()
    assert len(observations) == 3
    assert isinstance(observations[2], ApplicabilityChanged)
    assert observations[2].became_inapplicable == (start_arc,)


def test_coordinator_forwards_variadic_inputs_across_drivers() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    first_key = "baz"
    second_key = "qux"
    initial_id = PlanNodeID("quux")
    final_id = PlanNodeID("corge")
    trigger = PlanTrigger(proposition)
    arc = PlanArc(initial_id, final_id, PlanAction("grault"), trigger=trigger)
    plan = Plan(
        nodes=(PlanNode(initial_id), PlanNode(final_id)),
        arcs=(arc,),
        initial=initial_id,
    )
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    execution_id = PlanExecutionID("garply")
    coordinator = Coordinator()
    first_reference = coordinator.add_plan(
        plan, context, execution_id=execution_id, input_keys=(first_key,)
    )
    second_driver = coordinator.add_driver()
    second_reference = coordinator.add_plan(
        plan,
        context,
        execution_id=execution_id,
        driver=second_driver,
        input_keys=(second_key,),
    )

    observed_results = coordinator.notify_inputs_changed(first_key, second_key)

    assert observed_results.successes == (
        TransitionCompleted(first_reference, arc),
        TransitionCompleted(second_reference, arc),
    )


def test_coordinator_leaves_duplicate_rejection_to_driver() -> None:
    plan, start_arc = _two_node_plan()
    service_id = ServiceID("foo")
    definition = ServiceDefinition(service_id, plan)
    execution_id = PlanExecutionID(service_id.value)
    coordinator = Coordinator()
    service = coordinator.add_service(definition)
    default_handle = DriverHandle(coordinator.id, DriverID("default"))
    service_reference = (default_handle, execution_id)

    with pytest.raises(PlanExecutionAlreadyExistsError):
        coordinator.add_plan(plan, execution_id=execution_id)

    assert coordinator.services() == (service,)
    assert coordinator.references() == (service_reference,)
    assert service.current_node_id() == start_arc.source


def test_coordinator_passes_observation_subscription_capacity() -> None:
    plan, arc = _two_node_plan()
    coordinator = Coordinator()
    reference = coordinator.add_plan(plan, execution_id=PlanExecutionID("foo"))
    subscription = coordinator.subscribe_observations(max_pending=1)

    coordinator.request_action(reference, arc.action)
    with pytest.raises(ObservationSubscriptionExpiredError):
        subscription.drain()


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
    execution_id = PlanExecutionID("corge")
    coordinator = Coordinator()
    first_reference = coordinator.add_plan(
        plan, context, execution_id=execution_id, input_keys=(proposition,)
    )
    second_driver = coordinator.add_driver()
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
    coordinator = Coordinator()
    coordinator.add_plan(
        failed_plan,
        context,
        execution_id=failed_id,
        apply_effect=_fail_effect,
    )
    successful_driver = coordinator.add_driver()
    coordinator.add_plan(
        successful_plan,
        context,
        execution_id=successful_id,
        driver=successful_driver,
    )
    subscription = coordinator.subscribe_observations(successful_driver)

    with pytest.raises(CoordinationExceptionsError) as captured:
        coordinator.poll_triggers()

    result = captured.value.result
    exceptions = result.exceptions
    assert len(exceptions) == 1
    exception = exceptions[0]
    assert isinstance(exception, ExecutionOperationError)
    assert exception.execution_id == (
        DriverHandle(coordinator.id, DriverID("default")),
        failed_id,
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


def test_coordinator_qualifies_driver_handles_by_identity() -> None:
    first_coordinator = Coordinator()
    second_coordinator = Coordinator()
    first_handle = first_coordinator.add_driver(driver_id=DriverID("foo"))
    second_handle = second_coordinator.add_driver(driver_id=DriverID("foo"))

    assert first_handle != second_handle
    assert first_handle.coordinator_id == first_coordinator.id
    assert second_handle.coordinator_id == second_coordinator.id


def test_coordinator_registers_plan_and_returns_service_directly() -> None:
    plan, start_arc = _two_node_plan()
    service_id = ServiceID("foo")
    definition = ServiceDefinition(
        service_id, plan, controls=(start_arc.action,)
    )
    plan_execution_id = PlanExecutionID("bar")
    service_execution_id = PlanExecutionID(service_id.value)
    coordinator = Coordinator()

    plan_reference = coordinator.add_plan(plan, execution_id=plan_execution_id)
    service = coordinator.add_service(definition)

    default_handle = DriverHandle(coordinator.id, DriverID("default"))
    assert plan_reference == (default_handle, plan_execution_id)
    assert coordinator.references() == (
        plan_reference,
        (default_handle, service_execution_id),
    )
    assert coordinator.services() == (service,)
    assert service.id == service_id
    assert service.request_control(start_arc.action) == start_arc
    assert coordinator.request_action(plan_reference, start_arc.action) == (
        start_arc
    )


def test_coordinator_registers_same_execution_id_on_distinct_drivers() -> None:
    plan, start_arc = _two_node_plan()
    execution_id = PlanExecutionID("foo")
    coordinator = Coordinator()
    first_reference = coordinator.add_plan(plan, execution_id=execution_id)
    other_driver = coordinator.add_driver()
    second_reference = coordinator.add_plan(
        plan, execution_id=execution_id, driver=other_driver
    )

    assert first_reference == (
        DriverHandle(coordinator.id, DriverID("default")),
        execution_id,
    )
    assert second_reference == (other_driver, execution_id)
    assert coordinator.request_action(first_reference, start_arc.action) == (
        start_arc
    )
    assert coordinator.request_action(second_reference, start_arc.action) == (
        start_arc
    )


def test_coordinator_registration_snapshot() -> None:
    plan, _start_arc = _two_node_plan()
    definition = ServiceDefinition(ServiceID("foo"), plan)
    execution_id = PlanExecutionID("bar")
    coordinator = Coordinator()
    plan_reference = coordinator.add_plan(
        plan, execution_id=PlanExecutionID("baz")
    )
    first_driver = plan_reference[0]
    second_driver = coordinator.add_driver()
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
        plan, execution_id=PlanExecutionID("qux")
    )
    assert later_reference not in registrations
    assert coordinator.registrations()[later_reference] is None


def test_coordinator_rejects_duplicate_driver_ids() -> None:
    coordinator = Coordinator()
    coordinator.add_driver(driver_id=DriverID("driver-0"))

    with pytest.raises(DriverIDUnavailableError):
        coordinator.add_driver(driver_id=DriverID("driver-0"))
    assert coordinator.add_driver().driver_id == DriverID("driver-1")


def test_coordinator_rejects_reused_driver_instances() -> None:
    coordinator = Coordinator()
    standalone_driver = SerialDriver()
    factory = lambda: standalone_driver
    coordinator.add_driver(factory)

    with pytest.raises(DriverAlreadyManagedError):
        coordinator.add_driver(factory)


def test_coordinator_rejects_unknown_subscription_handles() -> None:
    coordinator = Coordinator()
    other = Coordinator()
    unknown = DriverHandle(coordinator.id, DriverID("foo"))
    foreign = DriverHandle(other.id, DriverID("foo"))

    with pytest.raises(DriverHandleNotFoundError) as captured:
        coordinator.subscribe_observations(unknown)
    assert isinstance(captured.value.__cause__, KeyError)

    with pytest.raises(DriverHandleNotFoundError):
        coordinator.subscribe_observations(foreign)

    assert coordinator._drivers == {}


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
    failed_id = PlanExecutionID("failed")
    completed_id = PlanExecutionID("completed")
    coordinator = Coordinator()
    coordinator.add_plan(
        failed_plan, context, execution_id=failed_id, apply_effect=_fail_effect
    )
    completed_driver = coordinator.add_driver()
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
    assert result.exceptions[0].execution_id == (
        DriverHandle(coordinator.id, DriverID("default")),
        failed_id,
    )


def test_coordinator_service_can_select_another_driver() -> None:
    plan, start_arc = _two_node_plan()
    service_id = ServiceID("foo")
    execution_id = PlanExecutionID(service_id.value)
    definition = ServiceDefinition(service_id, plan)
    coordinator = Coordinator()
    alternate_driver = coordinator.add_driver()

    service = coordinator.add_service(definition, driver=alternate_driver)

    assert coordinator.services() == (service,)
    assert coordinator.references() == ((alternate_driver, execution_id),)
    assert service.current_node_id() == start_arc.source


def test_coordinator_skips_reserved_automatic_identity() -> None:
    next_number = Coordinator._next_id_number
    reserved_id = CoordinatorID(f"coordinator-{next_number}")
    Coordinator(coordinator_id=reserved_id)

    coordinator = Coordinator()

    assert coordinator.id == CoordinatorID(f"coordinator-{next_number + 1}")


def test_coordinator_subscribes_before_first_execution() -> None:
    plan, arc = _two_node_plan()
    coordinator = Coordinator()
    execution_id = PlanExecutionID("foo")

    assert coordinator._drivers == {}

    subscription = coordinator.subscribe_observations()

    assert DriverID("default") in coordinator._drivers

    reference = coordinator.add_plan(plan, execution_id=execution_id)
    assert coordinator.request_action(reference, arc.action) == arc
    assert subscription.drain() == (
        ActionRequested(execution_id, arc.action, ActionRequestID(0)),
        TransitionCompleted(execution_id, arc, ActionRequestID(0)),
    )
