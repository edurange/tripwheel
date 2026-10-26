#!/usr/bin/env python3
# tests/unit/test_scheduler.py

"""Tests for FIFO scheduling of coordinator-managed executions."""

import pytest

from tripwheel.coordinator import (
    Coordinator,
    SchedulingConfigurationError,
    SchedulingNotConfiguredError,
    SchedulingTurnResult,
)
from tripwheel.driver import (
    ActionRequestID,
    CoordinationExceptionsError,
    CoordinationResult,
    PlanExecutionID,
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
    TriggerMode,
)
from tripwheel.scheduler import FIFOScheduler
from tripwheel.service import ServiceDefinition, ServiceID
from tripwheel.util.logic import BOOLEAN_LOGIC
from tripwheel.util.proposition import (
    FluentInterpretation,
    LogicalContext,
    Predicate,
    Valuation,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-26T15:17:00+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class _MutableValue:
    def __init__(self, value: bool) -> None:
        self.value = value

    def read(self) -> bool:
        return self.value


class _NestedTurnRequest:
    def __init__(self, coordinator: Coordinator) -> None:
        self.coordinator = coordinator
        self.result: SchedulingTurnResult | None = None

    def apply(self, _effect: PlanEffect) -> None:
        self.result = self.coordinator.run_scheduled_turn()


class _StubEffect(PlanEffect):
    pass


def _fail_effect(_effect: PlanEffect) -> None:
    raise OSError("cannot apply")


def _fail_destination_baseline() -> bool:
    raise OSError("baseline unavailable")


def test_scheduler_admits_external_input_changes() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    initial_id = PlanNodeID("baz")
    final_id = PlanNodeID("qux")
    action = PlanAction("quux")
    arc = PlanArc(
        initial_id,
        final_id,
        action,
        trigger=PlanTrigger(proposition, TriggerMode.LEVEL),
    )
    plan = Plan(
        nodes=(PlanNode(initial_id), PlanNode(final_id)),
        arcs=(arc,),
        initial=initial_id,
    )
    fact = _MutableValue(False)
    context = LogicalContext(
        BOOLEAN_LOGIC, FluentInterpretation({proposition: fact.read})
    )
    coordinator = Coordinator(scheduler=FIFOScheduler)
    plan_reference = coordinator.add_plan(
        plan,
        context,
        execution_id=PlanExecutionID("corge"),
        input_keys=(proposition,),
    )
    coordinator.run_scheduled_turn()
    assert coordinator.scheduled_pending() == ()

    fact.value = True
    coordinator.schedule_inputs_changed(proposition)

    assert coordinator.scheduled_pending() == (plan_reference,)
    turn = coordinator.run_scheduled_turn()
    assert turn.successes == (TransitionCompleted(plan_reference, arc),)


def test_scheduler_admits_executions_without_eager_progression() -> None:
    first_id = PlanNodeID("foo")
    final_id = PlanNodeID("bar")
    arc = PlanArc(first_id, final_id, PlanAction("baz"))
    plan = Plan(
        nodes=(PlanNode(first_id), PlanNode(final_id)),
        arcs=(arc,),
        initial=first_id,
    )
    coordinator = Coordinator(scheduler=FIFOScheduler)
    reference = coordinator.add_plan(plan, execution_id=PlanExecutionID("qux"))

    assert coordinator.scheduled_pending() == (reference,)
    turn = coordinator.run_scheduled_turn()
    assert turn.evaluated == (reference,)
    assert not turn.successes
    assert coordinator.scheduled_pending() == ()


def test_scheduler_continues_after_service_control() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    first_id = PlanNodeID("baz")
    second_id = PlanNodeID("qux")
    final_id = PlanNodeID("quux")
    action = PlanAction("corge")
    start_arc = PlanArc(first_id, second_id, action)
    triggered_arc = PlanArc(
        second_id,
        final_id,
        PlanAction("grault"),
        trigger=PlanTrigger(proposition),
    )
    plan = Plan(
        nodes=(PlanNode(first_id), PlanNode(second_id), PlanNode(final_id)),
        arcs=(start_arc, triggered_arc),
        initial=first_id,
    )
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    definition = ServiceDefinition(
        ServiceID("garply"), plan, controls=(action,)
    )
    coordinator = Coordinator(scheduler=FIFOScheduler)
    service = coordinator.add_service(definition, context)
    reference = coordinator.references()[0]
    coordinator.run_scheduled_turn()

    assert coordinator.scheduled_pending() == ()
    assert service.request_control(action) == start_arc
    assert coordinator.scheduled_pending() == (reference,)
    turn = coordinator.run_scheduled_turn()
    assert turn.successes == (TransitionCompleted(reference, triggered_arc),)
    assert service.current_node_id() == final_id


def test_scheduler_discards_pending_work_after_external_failure() -> None:
    first_id = PlanNodeID("foo")
    final_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(first_id, final_id, action, effect=_StubEffect())
    plan = Plan(
        nodes=(PlanNode(first_id), PlanNode(final_id)),
        arcs=(arc,),
        initial=first_id,
    )
    coordinator = Coordinator(scheduler=FIFOScheduler)
    reference = coordinator.add_plan(
        plan, execution_id=PlanExecutionID("qux"), apply_effect=_fail_effect
    )

    assert coordinator.scheduled_pending() == (reference,)
    result = coordinator.request_action_result(reference, action)
    assert len(result.exceptions) == 1
    assert coordinator.scheduled_pending() == ()


def test_scheduler_distributes_progress_across_drivers() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    first_id = PlanNodeID("baz")
    second_id = PlanNodeID("qux")
    first_arc = PlanArc(
        first_id,
        second_id,
        PlanAction("quux"),
        trigger=PlanTrigger(proposition),
    )
    second_arc = PlanArc(
        second_id,
        first_id,
        PlanAction("corge"),
        trigger=PlanTrigger(proposition),
    )
    plan = Plan(
        nodes=(PlanNode(first_id), PlanNode(second_id)),
        arcs=(first_arc, second_arc),
        initial=first_id,
    )
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    coordinator = Coordinator(scheduler=FIFOScheduler)
    execution_id = PlanExecutionID("grault")
    first_reference = coordinator.add_plan(
        plan, context, execution_id=execution_id
    )
    second_driver = coordinator.add_driver()
    second_reference = coordinator.add_plan(
        plan, context, execution_id=execution_id, driver=second_driver
    )

    assert coordinator.scheduled_pending() == (
        first_reference,
        second_reference,
    )
    first_turn = coordinator.run_scheduled_turn()
    assert first_turn.evaluated == (first_reference,)
    assert first_turn.successes == (
        TransitionCompleted(first_reference, first_arc),
    )
    assert coordinator.scheduled_pending() == (
        second_reference,
        first_reference,
    )

    second_turn = coordinator.run_scheduled_turn(max_evaluations=2)
    assert second_turn.evaluated == (second_reference, first_reference)
    assert second_turn.successes == (
        TransitionCompleted(second_reference, first_arc),
        TransitionCompleted(first_reference, second_arc),
    )
    assert coordinator.scheduled_pending() == (
        second_reference,
        first_reference,
    )


def test_scheduler_does_not_admit_unrelated_execution_on_transition() -> None:
    initial_id = PlanNodeID("foo")
    final_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(initial_id, final_id, action)
    plan = Plan(
        nodes=(PlanNode(initial_id), PlanNode(final_id)),
        arcs=(arc,),
        initial=initial_id,
    )
    coordinator = Coordinator(scheduler=FIFOScheduler)
    source = coordinator.add_plan(plan, execution_id=PlanExecutionID("qux"))
    unrelated = coordinator.add_plan(
        plan, execution_id=PlanExecutionID("quux")
    )
    coordinator.run_scheduled_turn(max_evaluations=2)

    coordinator.request_action(source, action)

    assert unrelated not in coordinator.scheduled_pending()


def test_scheduler_does_not_retry_failed_effects() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    first_id = PlanNodeID("baz")
    final_id = PlanNodeID("qux")
    arc = PlanArc(
        first_id,
        final_id,
        PlanAction("quux"),
        trigger=PlanTrigger(proposition),
        effect=_StubEffect(),
    )
    plan = Plan(
        nodes=(PlanNode(first_id), PlanNode(final_id)),
        arcs=(arc,),
        initial=first_id,
    )
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    coordinator = Coordinator(scheduler=FIFOScheduler)
    reference = coordinator.add_plan(
        plan,
        context,
        execution_id=PlanExecutionID("corge"),
        apply_effect=_fail_effect,
    )

    turn = coordinator.run_scheduled_turn(raise_on_exception=False)
    assert isinstance(turn, CoordinationResult)
    assert turn.evaluated == (reference,)
    assert len(turn.exceptions) == 1
    assert turn.exceptions[0].execution_id == reference
    assert coordinator.scheduled_pending() == ()
    with pytest.raises(CoordinationExceptionsError) as captured:
        turn.raise_for_exceptions()
    assert captured.value.result is turn
    assert captured.value.derive(captured.value.exceptions).result == turn


def test_scheduler_nested_turn_does_not_consume_pending_work() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    initial_id = PlanNodeID("baz")
    final_id = PlanNodeID("qux")
    arc = PlanArc(
        initial_id,
        final_id,
        PlanAction("quux"),
        trigger=PlanTrigger(proposition),
        effect=_StubEffect(),
    )
    plan = Plan(
        nodes=(PlanNode(initial_id), PlanNode(final_id)),
        arcs=(arc,),
        initial=initial_id,
    )
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    coordinator = Coordinator(scheduler=FIFOScheduler)
    nested = _NestedTurnRequest(coordinator)
    first = coordinator.add_plan(
        plan,
        context,
        execution_id=PlanExecutionID("corge"),
        apply_effect=nested.apply,
    )
    second = coordinator.add_plan(
        plan,
        context,
        execution_id=PlanExecutionID("grault"),
        apply_effect=nested.apply,
    )

    turn = coordinator.run_scheduled_turn()

    assert nested.result == SchedulingTurnResult(evaluated=())
    assert turn.successes == (TransitionCompleted(first, arc),)
    assert coordinator.scheduled_pending() == (second, first)


def test_scheduler_preserves_eager_input_notifications() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    first_id = PlanNodeID("baz")
    second_id = PlanNodeID("qux")
    final_id = PlanNodeID("quux")
    first_arc = PlanArc(
        first_id,
        second_id,
        PlanAction("corge"),
        trigger=PlanTrigger(proposition),
    )
    second_arc = PlanArc(
        second_id,
        final_id,
        PlanAction("grault"),
        trigger=PlanTrigger(proposition),
    )
    plan = Plan(
        nodes=(PlanNode(first_id), PlanNode(second_id), PlanNode(final_id)),
        arcs=(first_arc, second_arc),
        initial=first_id,
    )
    fact = _MutableValue(False)
    context = LogicalContext(
        BOOLEAN_LOGIC, FluentInterpretation({proposition: fact.read})
    )
    coordinator = Coordinator(scheduler=FIFOScheduler)
    reference = coordinator.add_plan(
        plan,
        context,
        execution_id=PlanExecutionID("garply"),
        input_keys=(proposition,),
    )
    coordinator.run_scheduled_turn()
    assert coordinator.scheduled_pending() == ()

    fact.value = True
    notifications = coordinator.notify_inputs_changed(proposition)
    assert notifications.successes == (
        TransitionCompleted(reference, first_arc),
    )
    assert coordinator.scheduled_pending() == (reference,)
    continuation = coordinator.run_scheduled_turn()
    assert continuation.successes == (
        TransitionCompleted(reference, second_arc),
    )


def test_scheduler_propagates_committed_transition_after_error() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    initial_id = PlanNodeID("baz")
    intermediate_id = PlanNodeID("qux")
    final_id = PlanNodeID("quux")
    action = PlanAction("corge")
    first_arc = PlanArc(initial_id, intermediate_id, action)
    second_arc = PlanArc(
        intermediate_id,
        final_id,
        PlanAction("grault"),
        trigger=PlanTrigger(proposition, TriggerMode.POLLED_EDGE),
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
    interpretation = FluentInterpretation(
        {proposition: _fail_destination_baseline}
    )
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    coordinator = Coordinator(scheduler=FIFOScheduler)
    source_reference = coordinator.add_plan(
        plan, context, execution_id=PlanExecutionID("garply")
    )
    dependent_node_id = PlanNodeID("waldo")
    dependent_plan = Plan(
        nodes=(PlanNode(dependent_node_id),),
        arcs=(),
        initial=dependent_node_id,
    )
    dependent = coordinator.add_plan(
        dependent_plan,
        execution_id=PlanExecutionID("fred"),
        input_keys=(source_reference,),
    )
    coordinator.run_scheduled_turn(max_evaluations=2)

    result = coordinator.request_action_result(source_reference, action)

    assert result.successes == (
        TransitionCompleted(source_reference, first_arc, ActionRequestID(0)),
    )
    assert len(result.exceptions) == 1
    assert dependent in coordinator.scheduled_pending()


def test_scheduler_rejects_operations_when_not_configured() -> None:
    coordinator = Coordinator()

    with pytest.raises(SchedulingNotConfiguredError):
        coordinator.scheduled_pending()
    with pytest.raises(SchedulingNotConfiguredError):
        coordinator.run_scheduled_turn()
    with pytest.raises(SchedulingNotConfiguredError):
        coordinator.schedule_inputs_changed()


def test_scheduler_requires_positive_turn_budget() -> None:
    coordinator = Coordinator(scheduler=FIFOScheduler)

    with pytest.raises(SchedulingConfigurationError):
        coordinator.run_scheduled_turn(max_evaluations=0)
