#!/usr/bin/env python3
# tests/unit/test_driver.py

"""Tests for driver-owned plan execution and serial progression."""

import pytest

from tripwheel.driver import (
    DriverOperationInProgressError,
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
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-17T17:58:37+00:00"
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


@pytest.fixture
def empty_context() -> LogicalContext[bool]:
    return LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)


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
    assert driver.notify_change((foo_proposition,)) == ()
    assert driver.current_node_id(execution_id) == initial_id
    baz_fact.value = True
    assert driver.notify_change((baz_proposition,)) == ((execution_id, arc),)
    assert driver.current_node_id(execution_id) == final_id


def test_driver_creates_and_addresses_independent_executions(
    empty_context: LogicalContext[bool],
) -> None:
    initial_id = PlanNodeID("foo")
    final_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(initial_id, final_id, action)
    plan = _two_node_plan(arc)
    first_id = PlanExecutionID("qux")
    second_id = PlanExecutionID("quux")
    driver = SerialDriver()
    driver.create_execution(first_id, plan, empty_context)
    driver.create_execution(second_id, plan, empty_context)

    assert driver.request_action(first_id, action) == arc
    assert driver.current_node_id(first_id) == final_id
    assert driver.is_terminal(first_id)
    assert driver.current_node_id(second_id) == initial_id
    assert not driver.is_terminal(second_id)


def test_driver_recovers_after_failed_effect(
    empty_context: LogicalContext[bool],
) -> None:
    initial_id = PlanNodeID("foo")
    final_id = PlanNodeID("bar")
    action = PlanAction("baz")

    effect = _StubEffect()
    arc = PlanArc(initial_id, final_id, action, effect=effect)
    plan = _two_node_plan(arc)
    execution_id = PlanExecutionID("qux")
    driver = SerialDriver()

    driver.create_execution(execution_id, plan, empty_context, _fail_effect)
    with pytest.raises(PlanEffectApplicationError):
        driver.request_action(execution_id, action)
    assert driver.current_node_id(execution_id) == initial_id
    assert driver.notify_change() == ()


def test_driver_rejects_duplicate_and_unknown_execution_ids(
    empty_context: LogicalContext[bool],
) -> None:
    arc = PlanArc(PlanNodeID("foo"), PlanNodeID("bar"), PlanAction("baz"))
    plan = _two_node_plan(arc)
    execution_id = PlanExecutionID("qux")
    missing_id = PlanExecutionID("quux")
    driver = SerialDriver()
    driver.create_execution(execution_id, plan, empty_context)

    with pytest.raises(PlanExecutionAlreadyExistsError):
        driver.create_execution(execution_id, plan, empty_context)
    with pytest.raises(PlanExecutionNotFoundError):
        driver.current_node_id(missing_id)
    with pytest.raises(PlanExecutionNotFoundError):
        driver.request_action(missing_id, arc.action)
    assert driver.current_node_id(execution_id) == arc.source


def test_driver_rejects_reentrant_progression(
    empty_context: LogicalContext[bool],
) -> None:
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
        execution_id, plan, empty_context, reentrant_effect.apply
    )

    with pytest.raises(PlanEffectApplicationError) as error:
        driver.request_action(execution_id, action)
    assert isinstance(error.value.__cause__, DriverOperationInProgressError)
    assert driver.current_node_id(execution_id) == initial_id
    assert driver.notify_change() == ()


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
    missing_context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    fact = _MutableValue(False)
    valid_context = _context_from_fact(proposition, fact)

    with pytest.raises(UnknownAtomicPropositionError):
        driver.create_execution(execution_id, plan, missing_context)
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
    assert driver.notify_change((baz_proposition,)) == ()
    foo_fact.value = True
    first_transitions = driver.notify_change((foo_proposition,))
    assert first_transitions == ((execution_id, first_arc),)
    second_transitions = driver.notify_change((baz_proposition,))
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
    first_fact = _MutableValue(True)
    second_fact = _MutableValue(True)
    first_id = PlanExecutionID("first")
    second_id = PlanExecutionID("second")
    driver = SerialDriver()
    driver.create_execution(
        first_id,
        _two_node_plan(first_arc),
        _context_from_fact(foo_proposition, first_fact),
        change_keys=(foo_proposition,),
    )
    driver.create_execution(
        second_id,
        _two_node_plan(second_arc),
        _context_from_fact(baz_proposition, second_fact),
        change_keys=(baz_proposition,),
    )

    assert driver.notify_change(("unobserved",)) == ()
    assert driver.notify_change(()) == ()
    assert driver.notify_change((foo_proposition,)) == ((first_id, first_arc),)
    assert driver.current_node_id(second_id) == second_arc.source
    assert driver.notify_change((baz_proposition,)) == (
        (second_id, second_arc),
    )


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
    fact = _MutableValue(True)
    context = _context_from_fact(proposition, fact)
    execution_id = PlanExecutionID("garply")
    driver = SerialDriver()
    driver.create_execution(execution_id, plan, context)

    assert driver.notify_change() == ((execution_id, first_arc),)
    assert driver.current_node_id(execution_id) == middle_id
    assert driver.notify_change() == ((execution_id, second_arc),)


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
    fact = _MutableValue(True)
    context = LogicalContext(
        BOOLEAN_LOGIC, FluentInterpretation({proposition: fact.read})
    )
    first_id = PlanExecutionID("corge")
    second_id = PlanExecutionID("grault")
    driver = SerialDriver()
    driver.create_execution(first_id, plan, context)
    driver.create_execution(second_id, plan, context)

    assert driver.notify_change() == ((first_id, arc), (second_id, arc))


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

    assert driver.notify_change() == ()
    fact.value = True
    assert driver.notify_change() == ((execution_id, arc),)
    assert driver.notify_change() == ()
    assert driver.current_node_id(execution_id) == final_id
