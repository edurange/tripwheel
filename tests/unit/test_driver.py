#!/usr/bin/env python3
# tests/unit/test_driver.py

"""Tests for driver-owned plan execution and serial progression."""

import pytest

from tripwheel.driver import (
    DriverOperationInProgressError,
    ExecutionNotificationError,
    NotificationFailuresError,
    PlanExecutionAlreadyExistsError,
    PlanExecutionID,
    PlanExecutionNotFoundError,
    SerialDriver,
)
from tripwheel.effect import PlanEffect, PlanEffectApplicationError
from tripwheel.plan import (
    Plan,
    PlanAction,
    PlanArc,
    PlanNode,
    PlanNodeID,
    PlanTrigger,
    TriggerMode,
)
from tripwheel.util.logic import BOOLEAN_LOGIC
from tripwheel.util.proposition import (
    EMPTY_VALUATION,
    AtomicProposition,
    Conjunction,
    FluentInterpretation,
    LogicalContext,
    Predicate,
    UnknownAtomicPropositionError,
    Valuation,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-19T17:25:09+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class _MutableValue:
    def __init__(self, value: bool) -> None:
        self.value = value

    def read(self) -> bool:
        return self.value


class _ReentrantEffect:
    def __init__(self, driver: SerialDriver) -> None:
        self.driver = driver

    def apply(self, _effect: PlanEffect) -> None:
        self.driver.notify_change()


class _StubEffect(PlanEffect):
    pass


def _context_from_fact(
    proposition: AtomicProposition, fact: _MutableValue
) -> LogicalContext[bool]:
    interpretation = FluentInterpretation({proposition: fact.read})
    return LogicalContext(BOOLEAN_LOGIC, interpretation)


def _fail_effect(_effect: PlanEffect) -> None:
    raise OSError("cannot apply")


def _two_node_plan(arc: PlanArc) -> Plan:
    plan = Plan(
        nodes=(PlanNode(arc.source), PlanNode(arc.destination)),
        arcs=(arc,),
        initial=arc.source,
        terminal_node_ids=(arc.destination,),
    )
    return plan


def test_closed_transition_subscription_retains_pending_observations() -> None:
    arc = PlanArc(PlanNodeID("start"), PlanNodeID("finish"), PlanAction("go"))
    plan = _two_node_plan(arc)
    first_id = PlanExecutionID("first")
    second_id = PlanExecutionID("second")
    driver = SerialDriver()
    driver.create_execution(first_id, plan)
    driver.create_execution(second_id, plan)
    subscription = driver.subscribe_transitions()

    assert driver.request_action(first_id, arc.action) == arc
    subscription.close()
    assert subscription.drain() == ((first_id, arc),)
    assert driver.request_action(second_id, arc.action) == arc
    assert subscription.drain() == ()


def test_compound_trigger_responds_to_independent_notifications() -> None:
    foo_predicate = Predicate("Foo")
    foo_proposition = foo_predicate("bar")
    baz_predicate = Predicate("Baz")
    baz_proposition = baz_predicate("qux")
    foo_fact = _MutableValue(False)
    baz_fact = _MutableValue(False)
    interpretation = FluentInterpretation(
        {foo_proposition: foo_fact.read, baz_proposition: baz_fact.read}
    )
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    initial_id = PlanNodeID("initial")
    final_id = PlanNodeID("final")
    arc = PlanArc(
        initial_id,
        final_id,
        PlanAction("advance"),
        trigger=PlanTrigger(Conjunction(foo_proposition, baz_proposition)),
    )
    execution_id = PlanExecutionID("compound")
    driver = SerialDriver()
    driver.create_execution(
        execution_id,
        _two_node_plan(arc),
        context,
        change_keys=(foo_proposition, baz_proposition),
    )

    foo_fact.value = True
    assert driver.notify_change((foo_proposition,)).transitions == ()
    assert driver.current_node_id(execution_id) == initial_id
    baz_fact.value = True
    assert driver.notify_change((baz_proposition,)).transitions == (
        (execution_id, arc),
    )
    assert driver.current_node_id(execution_id) == final_id


def test_driver_creates_and_addresses_independent_executions() -> None:
    initial_id = PlanNodeID("foo")
    final_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(initial_id, final_id, action)
    plan = _two_node_plan(arc)
    first_id = PlanExecutionID("qux")
    second_id = PlanExecutionID("quux")
    driver = SerialDriver()
    driver.create_execution(first_id, plan)
    driver.create_execution(second_id, plan)

    assert driver.request_action(first_id, action) == arc
    assert driver.current_node_id(first_id) == final_id
    assert driver.is_terminal(first_id)
    assert driver.current_node_id(second_id) == initial_id
    assert not driver.is_terminal(second_id)


def test_driver_recovers_after_failed_effect() -> None:
    initial_id = PlanNodeID("foo")
    final_id = PlanNodeID("bar")
    action = PlanAction("baz")

    effect = _StubEffect()
    arc = PlanArc(initial_id, final_id, action, effect=effect)
    plan = _two_node_plan(arc)
    execution_id = PlanExecutionID("qux")
    driver = SerialDriver()

    driver.create_execution(execution_id, plan, apply_effect=_fail_effect)
    with pytest.raises(PlanEffectApplicationError):
        driver.request_action(execution_id, action)
    assert driver.current_node_id(execution_id) == initial_id
    assert driver.notify_change().transitions == ()


def test_driver_rejects_duplicate_and_unknown_execution_ids() -> None:
    arc = PlanArc(PlanNodeID("foo"), PlanNodeID("bar"), PlanAction("baz"))
    plan = _two_node_plan(arc)
    execution_id = PlanExecutionID("qux")
    missing_id = PlanExecutionID("quux")
    driver = SerialDriver()
    driver.create_execution(execution_id, plan)

    with pytest.raises(PlanExecutionAlreadyExistsError):
        driver.create_execution(execution_id, plan)
    with pytest.raises(PlanExecutionNotFoundError):
        driver.current_node_id(missing_id)
    with pytest.raises(PlanExecutionNotFoundError):
        driver.request_action(missing_id, arc.action)
    assert driver.current_node_id(execution_id) == arc.source


def test_driver_rejects_reentrant_progression() -> None:
    initial_id = PlanNodeID("foo")
    final_id = PlanNodeID("bar")
    action = PlanAction("baz")

    effect = _StubEffect()
    arc = PlanArc(initial_id, final_id, action, effect=effect)
    plan = _two_node_plan(arc)
    execution_id = PlanExecutionID("qux")
    driver = SerialDriver()
    reentrant_effect = _ReentrantEffect(driver)
    driver.create_execution(
        execution_id, plan, apply_effect=reentrant_effect.apply
    )

    with pytest.raises(PlanEffectApplicationError) as error:
        driver.request_action(execution_id, action)
    assert isinstance(error.value.__cause__, DriverOperationInProgressError)
    assert driver.current_node_id(execution_id) == initial_id
    assert driver.notify_change().transitions == ()


def test_failed_construction_does_not_reserve_execution_id() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    arc = PlanArc(
        PlanNodeID("baz"),
        PlanNodeID("qux"),
        PlanAction("quux"),
        trigger=PlanTrigger(proposition, TriggerMode.POLLED_EDGE),
    )
    plan = _two_node_plan(arc)
    execution_id = PlanExecutionID("corge")
    driver = SerialDriver()
    unassigned_context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    valid_context = LogicalContext(
        BOOLEAN_LOGIC, Valuation({proposition: False})
    )

    with pytest.raises(UnknownAtomicPropositionError):
        driver.create_execution(execution_id, plan, unassigned_context)
    driver.create_execution(execution_id, plan, valid_context)
    assert driver.current_node_id(execution_id) == arc.source


def test_fixed_subscriptions_cover_subsequent_plan_states() -> None:
    foo_predicate = Predicate("Foo")
    foo_proposition = foo_predicate("bar")
    baz_predicate = Predicate("Baz")
    baz_proposition = baz_predicate("qux")
    foo_fact = _MutableValue(False)
    baz_fact = _MutableValue(False)
    interpretation = FluentInterpretation(
        {foo_proposition: foo_fact.read, baz_proposition: baz_fact.read}
    )
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    initial_id = PlanNodeID("corge")
    intermediate_id = PlanNodeID("grault")
    final_id = PlanNodeID("garply")
    first_arc = PlanArc(
        initial_id,
        intermediate_id,
        PlanAction("waldo"),
        trigger=PlanTrigger(foo_proposition),
    )
    second_arc = PlanArc(
        intermediate_id,
        final_id,
        PlanAction("fred"),
        trigger=PlanTrigger(baz_proposition),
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
    execution_id = PlanExecutionID("plugh")
    driver = SerialDriver()
    driver.create_execution(
        execution_id,
        plan,
        context,
        change_keys=(foo_proposition, baz_proposition),
    )

    baz_fact.value = True
    assert driver.notify_change((baz_proposition,)).transitions == ()
    foo_fact.value = True
    first_transitions = driver.notify_change((foo_proposition,)).transitions
    assert first_transitions == ((execution_id, first_arc),)
    second_transitions = driver.notify_change((baz_proposition,)).transitions
    assert second_transitions == ((execution_id, second_arc),)
    assert driver.current_node_id(execution_id) == final_id


def test_notify_change_advances_only_subscribed_executions() -> None:
    foo_predicate = Predicate("Foo")
    foo_proposition = foo_predicate("bar")
    baz_predicate = Predicate("Baz")
    baz_proposition = baz_predicate("qux")
    first_arc = PlanArc(
        PlanNodeID("first-initial"),
        PlanNodeID("first-final"),
        PlanAction("first-action"),
        trigger=PlanTrigger(foo_proposition),
    )
    second_arc = PlanArc(
        PlanNodeID("second-initial"),
        PlanNodeID("second-final"),
        PlanAction("second-action"),
        trigger=PlanTrigger(baz_proposition),
    )
    first_context = LogicalContext(
        BOOLEAN_LOGIC, Valuation({foo_proposition: True})
    )
    second_context = LogicalContext(
        BOOLEAN_LOGIC, Valuation({baz_proposition: True})
    )
    first_id = PlanExecutionID("first")
    second_id = PlanExecutionID("second")
    driver = SerialDriver()
    driver.create_execution(
        first_id,
        _two_node_plan(first_arc),
        first_context,
        change_keys=(foo_proposition,),
    )
    driver.create_execution(
        second_id,
        _two_node_plan(second_arc),
        second_context,
        change_keys=(baz_proposition,),
    )

    assert driver.notify_change(("unobserved",)).transitions == ()
    assert driver.notify_change(()).transitions == ()
    assert driver.notify_change((foo_proposition,)).transitions == (
        (first_id, first_arc),
    )
    assert driver.current_node_id(second_id) == second_arc.source
    assert driver.notify_change((baz_proposition,)).transitions == (
        (second_id, second_arc),
    )


def test_notify_change_continues_after_execution_failures() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    trigger = PlanTrigger(proposition)
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    first_arc = PlanArc(
        PlanNodeID("first-start"),
        PlanNodeID("first-finish"),
        PlanAction("advance"),
        trigger=trigger,
    )
    failed_arc = PlanArc(
        PlanNodeID("failed-start"),
        PlanNodeID("failed-finish"),
        PlanAction("advance"),
        trigger=trigger,
        effect=_StubEffect(),
    )
    last_arc = PlanArc(
        PlanNodeID("last-start"),
        PlanNodeID("last-finish"),
        PlanAction("advance"),
        trigger=trigger,
    )
    first_id = PlanExecutionID("first")
    failed_id = PlanExecutionID("failed")
    last_id = PlanExecutionID("last")
    driver = SerialDriver()
    driver.create_execution(first_id, _two_node_plan(first_arc), context)
    driver.create_execution(
        failed_id, _two_node_plan(failed_arc), context, _fail_effect
    )
    driver.create_execution(last_id, _two_node_plan(last_arc), context)
    subscription = driver.subscribe_transitions()

    with pytest.raises(NotificationFailuresError) as captured:
        driver.notify_change()

    result = captured.value.result
    failures = result.failures
    assert len(failures) == 1
    failure = failures[0]
    assert isinstance(failure, ExecutionNotificationError)
    assert failure.driver is driver
    assert failure.execution_id == failed_id
    assert isinstance(failure.error, PlanEffectApplicationError)
    assert driver.current_node_id(first_id) == first_arc.destination
    assert driver.current_node_id(failed_id) == failed_arc.source
    assert driver.current_node_id(last_id) == last_arc.destination
    assert result.transitions == ((first_id, first_arc), (last_id, last_arc))
    assert subscription.drain() == result.transitions


def test_notify_change_does_not_chase_newly_enabled_transitions() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    initial_id = PlanNodeID("baz")
    middle_id = PlanNodeID("qux")
    final_id = PlanNodeID("quux")
    first_arc = PlanArc(
        initial_id,
        middle_id,
        PlanAction("corge"),
        trigger=PlanTrigger(proposition),
    )
    second_arc = PlanArc(
        middle_id,
        final_id,
        PlanAction("grault"),
        trigger=PlanTrigger(proposition),
    )
    plan = Plan(
        nodes=(PlanNode(initial_id), PlanNode(middle_id), PlanNode(final_id)),
        arcs=(first_arc, second_arc),
        initial=initial_id,
    )
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    execution_id = PlanExecutionID("garply")
    driver = SerialDriver()
    driver.create_execution(execution_id, plan, context)

    assert driver.notify_change().transitions == ((execution_id, first_arc),)
    assert driver.current_node_id(execution_id) == middle_id
    assert driver.notify_change().transitions == ((execution_id, second_arc),)


def test_notify_change_observes_creation_order() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    arc = PlanArc(
        PlanNodeID("baz"),
        PlanNodeID("qux"),
        PlanAction("quux"),
        trigger=PlanTrigger(proposition),
    )
    plan = _two_node_plan(arc)
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    first_id = PlanExecutionID("corge")
    second_id = PlanExecutionID("grault")
    driver = SerialDriver()
    driver.create_execution(first_id, plan, context)
    driver.create_execution(second_id, plan, context)

    assert driver.notify_change().transitions == (
        (first_id, arc),
        (second_id, arc),
    )


def test_notify_change_reports_multiple_execution_failures() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    arc = PlanArc(
        PlanNodeID("start"),
        PlanNodeID("finish"),
        PlanAction("advance"),
        trigger=PlanTrigger(proposition),
        effect=_StubEffect(),
    )
    first_id = PlanExecutionID("first")
    second_id = PlanExecutionID("second")
    driver = SerialDriver()
    driver.create_execution(
        first_id, _two_node_plan(arc), context, _fail_effect
    )
    driver.create_execution(
        second_id, _two_node_plan(arc), context, _fail_effect
    )

    result = driver.notify_change(raise_on_failure=False)
    failures = result.failures
    assert len(failures) == 2
    first_failure, second_failure = failures
    assert isinstance(first_failure, ExecutionNotificationError)
    assert isinstance(second_failure, ExecutionNotificationError)
    assert first_failure.execution_id == first_id
    assert second_failure.execution_id == second_id
    assert isinstance(first_failure.error, PlanEffectApplicationError)
    assert isinstance(second_failure.error, PlanEffectApplicationError)
    assert result.transitions == ()

    with pytest.raises(NotificationFailuresError) as captured:
        result.raise_for_failures()
    assert captured.value.result is result


def test_notify_change_returns_partial_success_without_subscription() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    context = LogicalContext(BOOLEAN_LOGIC, Valuation({proposition: True}))
    trigger = PlanTrigger(proposition)
    failed_arc = PlanArc(
        PlanNodeID("failed-start"),
        PlanNodeID("failed-end"),
        PlanAction("advance"),
        trigger=trigger,
        effect=_StubEffect(),
    )
    completed_arc = PlanArc(
        PlanNodeID("completed-start"),
        PlanNodeID("completed-end"),
        PlanAction("advance"),
        trigger=trigger,
    )
    failed_id = PlanExecutionID("failed")
    completed_id = PlanExecutionID("completed")
    driver = SerialDriver()
    driver.create_execution(
        failed_id, _two_node_plan(failed_arc), context, _fail_effect
    )
    driver.create_execution(
        completed_id, _two_node_plan(completed_arc), context
    )

    result = driver.notify_change(raise_on_failure=False)

    assert result.transitions == ((completed_id, completed_arc),)
    assert len(result.failures) == 1
    assert result.failures[0].driver is driver
    assert result.failures[0].execution_id == failed_id
    assert isinstance(result.failures[0].error, PlanEffectApplicationError)


def test_notify_change_samples_each_plan_once() -> None:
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
    plan = _two_node_plan(arc)
    fact = _MutableValue(False)
    context = _context_from_fact(proposition, fact)
    execution_id = PlanExecutionID("corge")
    driver = SerialDriver()
    driver.create_execution(execution_id, plan, context)

    assert driver.notify_change().transitions == ()
    fact.value = True
    assert driver.notify_change().transitions == ((execution_id, arc),)
    assert driver.notify_change().transitions == ()
    assert driver.current_node_id(execution_id) == final_id


def test_transition_subscribers_observe_direct_actions_independently() -> None:
    arc = PlanArc(PlanNodeID("start"), PlanNodeID("finish"), PlanAction("go"))
    plan = _two_node_plan(arc)
    first_id = PlanExecutionID("first")
    second_id = PlanExecutionID("second")
    driver = SerialDriver()
    driver.create_execution(first_id, plan)
    driver.create_execution(second_id, plan)
    first_subscription = driver.subscribe_transitions()
    second_subscription = driver.subscribe_transitions()

    assert driver.request_action(first_id, PlanAction("unknown")) is None
    assert first_subscription.drain() == ()
    assert second_subscription.drain() == ()
    assert driver.request_action(first_id, arc.action) == arc
    assert first_subscription.drain() == ((first_id, arc),)
    assert second_subscription.drain() == ((first_id, arc),)
    assert driver.request_action(second_id, arc.action) == arc
    assert first_subscription.drain() == ((second_id, arc),)
    assert second_subscription.drain() == ((second_id, arc),)


def test_transition_subscription_ignores_unsatisfied_trigger() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    arc = PlanArc(
        PlanNodeID("start"),
        PlanNodeID("finish"),
        PlanAction("advance"),
        trigger=PlanTrigger(proposition),
    )
    fact = _MutableValue(False)
    execution_id = PlanExecutionID("worker")
    driver = SerialDriver()
    driver.create_execution(
        execution_id,
        _two_node_plan(arc),
        _context_from_fact(proposition, fact),
    )
    subscription = driver.subscribe_transitions()

    assert driver.notify_change().transitions == ()
    assert subscription.drain() == ()
    fact.value = True
    assert driver.notify_change().transitions == ((execution_id, arc),)
    assert subscription.drain() == ((execution_id, arc),)
