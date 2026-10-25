#!/usr/bin/env python3
# tests/unit/test_driver.py

"""Tests for driver-owned plan execution and serial progression."""

import pytest

from tripwheel.driver import (
    ActionInapplicable,
    ActionRequestID,
    ActionRequested,
    AdvancementConfigurationError,
    AdvancementStopCondition,
    ApplicabilityChanged,
    ApplicabilityResynchronized,
    CoordinationExceptionsError,
    CoordinationResult,
    DriverOperationInProgressError,
    ExecutionOperationError,
    ObservationSubscriptionConfigurationError,
    ObservationSubscriptionExpiredError,
    PlanExecutionAlreadyExistsError,
    PlanExecutionID,
    PlanExecutionNotFoundError,
    SerialDriver,
    TransitionCompleted,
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
from tripwheel.runtime import (
    ApplicabilityTrackingError,
    PlanActionNotDefinedError,
    TriggerBaselineInitializationError,
)
from tripwheel.util.logic import BOOLEAN_LOGIC
from tripwheel.util.proposition import (
    EMPTY_VALUATION,
    AtomicProposition,
    Conjunction,
    ConstantProposition,
    FluentInterpretation,
    LogicalContext,
    Predicate,
    UnknownAtomicPropositionError,
    Valuation,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-25T16:44:20+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class _MutableValue:
    def __init__(self, value: bool) -> None:
        self.value = value

    def read(self) -> bool:
        return self.value


class _IntermittentValue:
    def __init__(self, value: bool) -> None:
        self.value = value
        self.available = True

    def read(self) -> bool:
        if not self.available:
            raise OSError("source unavailable")
        return self.value


class _MonotonicReadings:
    def __init__(self, *readings: float) -> None:
        self._readings = iter(readings)

    def monotonic(self) -> float:
        return next(self._readings)


class _ReentrantEffect:
    def __init__(self, driver: SerialDriver) -> None:
        self.driver = driver

    def apply(self, _effect: PlanEffect) -> None:
        self.driver.poll_triggers()


class _StubEffect(PlanEffect):
    pass


def _context_from_fact(
    proposition: AtomicProposition, fact: _MutableValue
) -> LogicalContext[bool]:
    interpretation = FluentInterpretation({proposition: fact.read})
    return LogicalContext(BOOLEAN_LOGIC, interpretation)


def _fail_effect(_effect: PlanEffect) -> None:
    raise OSError("cannot apply")


def _fail_destination_baseline() -> bool:
    raise OSError("baseline unavailable")


def _plan_with_unavailable_destination_baseline(
    enter_trigger: PlanTrigger | None = None,
) -> tuple[Plan, PlanArc, LogicalContext[bool]]:
    initial_node_id = PlanNodeID("foo")
    middle_node_id = PlanNodeID("bar")
    final_node_id = PlanNodeID("baz")
    predicate = Predicate("Qux")
    proposition = predicate("quux")
    enter_arc = PlanArc(
        initial_node_id,
        middle_node_id,
        PlanAction("corge"),
        trigger=enter_trigger,
    )
    edge_trigger = PlanTrigger(proposition, TriggerMode.POLLED_EDGE)
    edge_arc = PlanArc(
        middle_node_id,
        final_node_id,
        PlanAction("grault"),
        trigger=edge_trigger,
    )
    plan = Plan(
        nodes=(
            PlanNode(initial_node_id),
            PlanNode(middle_node_id),
            PlanNode(final_node_id),
        ),
        arcs=(enter_arc, edge_arc),
        initial=initial_node_id,
    )
    interpretation = FluentInterpretation(
        {proposition: _fail_destination_baseline}
    )
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    return plan, enter_arc, context


def _two_node_plan(arc: PlanArc) -> Plan:
    plan = Plan(
        nodes=(PlanNode(arc.source), PlanNode(arc.destination)),
        arcs=(arc,),
        initial=arc.source,
        terminal_node_ids=(arc.destination,),
    )
    return plan


def test_action_reports_applicability_after_transition() -> None:
    stopped_id = PlanNodeID("stopped")
    running_id = PlanNodeID("running")
    start_arc = PlanArc(stopped_id, running_id, PlanAction("start"))
    stop_arc = PlanArc(running_id, stopped_id, PlanAction("stop"))
    plan = Plan(
        nodes=(PlanNode(stopped_id), PlanNode(running_id)),
        arcs=(start_arc, stop_arc),
        initial=stopped_id,
    )
    execution_id = PlanExecutionID("worker")
    driver = SerialDriver()
    driver.create_execution(execution_id, plan, track_applicability=True)
    subscription = driver.subscribe_observations()

    result = driver.request_action_result(execution_id, start_arc.action)

    assert result.successes == (
        TransitionCompleted(execution_id, start_arc, ActionRequestID(0)),
    )
    assert result.exceptions == ()
    observations = subscription.drain()
    assert len(observations) == 3
    assert isinstance(observations[0], ActionRequested)
    assert observations[1] == result.successes[0]
    applicability = observations[2]
    assert isinstance(applicability, ApplicabilityChanged)
    assert applicability.request_id == ActionRequestID(0)
    assert applicability.became_applicable == (stop_arc,)
    assert applicability.became_inapplicable == (start_arc,)


def test_action_result_reports_commit_and_baseline_error() -> None:
    plan, enter_arc, context = _plan_with_unavailable_destination_baseline()
    execution_id = PlanExecutionID("garply")
    driver = SerialDriver()
    driver.create_execution(execution_id, plan, context)
    subscription = driver.subscribe_observations()

    result = driver.request_action_result(execution_id, enter_arc.action)

    success = TransitionCompleted(execution_id, enter_arc, ActionRequestID(0))
    assert result.successes == (success,)
    assert result.failures == ()
    assert len(result.exceptions) == 1
    exception = result.exceptions[0]
    assert isinstance(exception.error, TriggerBaselineInitializationError)
    assert exception.error.arc == enter_arc
    assert isinstance(exception.error.__cause__, OSError)
    assert driver.current_node_id(execution_id) == enter_arc.destination
    assert subscription.drain() == (
        ActionRequested(execution_id, enter_arc.action, ActionRequestID(0)),
        success,
        exception,
    )


def test_advance_composes_stopping_conditions() -> None:
    first_id = PlanNodeID("foo")
    second_id = PlanNodeID("bar")
    trigger = PlanTrigger(ConstantProposition(True))
    first_arc = PlanArc(
        first_id, second_id, PlanAction("baz"), trigger=trigger
    )
    second_arc = PlanArc(
        second_id, first_id, PlanAction("qux"), trigger=trigger
    )
    plan = Plan(
        nodes=(PlanNode(first_id), PlanNode(second_id)),
        arcs=(first_arc, second_arc),
        initial=first_id,
    )
    execution_id = PlanExecutionID("quux")
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    driver = SerialDriver()
    driver.create_execution(execution_id, plan, context)
    subscription = driver.subscribe_observations()

    result = driver.advance(
        execution_id,
        stop_nodes=(first_id,),
        stop_if_initial=False,
        max_transitions=2,
    )

    expected_transitions = (
        TransitionCompleted(execution_id, first_arc),
        TransitionCompleted(execution_id, second_arc),
    )
    assert result.successes == expected_transitions
    assert result.stopping_conditions == frozenset(
        {
            AdvancementStopCondition.STOP_NODE,
            AdvancementStopCondition.REVISITED_NODE,
            AdvancementStopCondition.TRANSITION_LIMIT,
        }
    )
    assert driver.current_node_id(execution_id) == first_id
    assert subscription.drain() == expected_transitions


def test_advance_honors_initial_stop_node() -> None:
    initial_id = PlanNodeID("foo")
    destination_id = PlanNodeID("bar")
    arc = PlanArc(
        initial_id,
        destination_id,
        PlanAction("baz"),
        trigger=PlanTrigger(ConstantProposition(True)),
    )
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    execution_id = PlanExecutionID("qux")
    driver = SerialDriver()
    driver.create_execution(execution_id, _two_node_plan(arc), context)

    result = driver.advance(execution_id, stop_nodes=(initial_id,))

    assert result.successes == ()
    assert result.stopping_conditions == frozenset(
        {AdvancementStopCondition.STOP_NODE}
    )
    assert driver.current_node_id(execution_id) == initial_id
    observed = driver.advance(execution_id)
    assert observed.successes == (TransitionCompleted(execution_id, arc),)
    assert observed.stopping_conditions == frozenset(
        {AdvancementStopCondition.QUIESCENT}
    )


def test_advance_preserves_committed_transitions_after_error() -> None:
    trigger = PlanTrigger(ConstantProposition(True))
    plan, arc, context = _plan_with_unavailable_destination_baseline(trigger)
    execution_id = PlanExecutionID("foo")
    driver = SerialDriver()
    driver.create_execution(execution_id, plan, context)
    subscription = driver.subscribe_observations()

    observed = driver.advance(execution_id, raise_on_exception=False)
    assert isinstance(observed, CoordinationResult)
    success = TransitionCompleted(execution_id, arc)
    assert observed.successes == (success,)
    assert len(observed.exceptions) == 1
    exception = observed.exceptions[0]
    assert isinstance(exception.error, TriggerBaselineInitializationError)
    assert observed.stopping_conditions == frozenset()
    assert driver.current_node_id(execution_id) == arc.destination
    assert subscription.drain() == (success, exception)
    with pytest.raises(CoordinationExceptionsError) as captured:
        observed.raise_for_exceptions()
    assert captured.value.result is observed
    assert captured.value.derive(captured.value.exceptions).result == observed


def test_advance_rejects_reentrant_progression() -> None:
    initial_id = PlanNodeID("foo")
    destination_id = PlanNodeID("bar")
    arc = PlanArc(
        initial_id,
        destination_id,
        PlanAction("baz"),
        trigger=PlanTrigger(ConstantProposition(True)),
        effect=_StubEffect(),
    )
    execution_id = PlanExecutionID("qux")
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    driver = SerialDriver()
    reentrant_effect = _ReentrantEffect(driver)
    driver.create_execution(
        execution_id,
        _two_node_plan(arc),
        context,
        apply_effect=reentrant_effect.apply,
    )

    result = driver.advance(execution_id, raise_on_exception=False)

    assert result.successes == ()
    assert len(result.exceptions) == 1
    exception = result.exceptions[0]
    assert isinstance(exception.error, PlanEffectApplicationError)
    assert isinstance(
        exception.error.__cause__, DriverOperationInProgressError
    )
    assert driver.current_node_id(execution_id) == initial_id


def test_advance_requires_finite_bound() -> None:
    driver = SerialDriver()
    execution_id = PlanExecutionID("foo")
    with pytest.raises(AdvancementConfigurationError):
        driver.advance(execution_id, stop_on_revisit=False)
    with pytest.raises(AdvancementConfigurationError):
        driver.advance(execution_id, max_transitions=0)
    with pytest.raises(AdvancementConfigurationError):
        driver.advance(execution_id, timeout=0)
    with pytest.raises(AdvancementConfigurationError):
        driver.advance(execution_id, timeout=float("inf"))
    with pytest.raises(AdvancementConfigurationError):
        driver.advance(execution_id, timeout=float("nan"))


def test_advance_stops_after_transition_budget() -> None:
    initial_id = PlanNodeID("foo")
    second_id = PlanNodeID("bar")
    trigger = PlanTrigger(ConstantProposition(True))
    first_arc = PlanArc(
        initial_id, second_id, PlanAction("baz"), trigger=trigger
    )
    second_arc = PlanArc(
        second_id, initial_id, PlanAction("qux"), trigger=trigger
    )
    plan = Plan(
        nodes=(PlanNode(initial_id), PlanNode(second_id)),
        arcs=(first_arc, second_arc),
        initial=initial_id,
    )
    execution_id = PlanExecutionID("quux")
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    driver = SerialDriver()
    driver.create_execution(execution_id, plan, context)

    observed = driver.advance(
        execution_id, max_transitions=3, stop_on_revisit=False
    )

    assert observed.successes == (
        TransitionCompleted(execution_id, first_arc),
        TransitionCompleted(execution_id, second_arc),
        TransitionCompleted(execution_id, first_arc),
    )
    assert observed.stopping_conditions == frozenset(
        {AdvancementStopCondition.TRANSITION_LIMIT}
    )
    assert driver.current_node_id(execution_id) == second_id


def test_advance_timeout_before_first_transition() -> None:
    initial_id = PlanNodeID("foo")
    destination_id = PlanNodeID("bar")
    arc = PlanArc(
        initial_id,
        destination_id,
        PlanAction("baz"),
        trigger=PlanTrigger(ConstantProposition(True)),
    )
    execution_id = PlanExecutionID("qux")
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    clock = _MonotonicReadings(0.0, 1.0)
    driver = SerialDriver(clock=clock.monotonic)
    driver.create_execution(execution_id, _two_node_plan(arc), context)

    result = driver.advance(execution_id, timeout=0.5)

    assert result.successes == ()
    assert result.stopping_conditions == frozenset(
        {AdvancementStopCondition.TIMEOUT}
    )
    assert driver.current_node_id(execution_id) == initial_id


def test_advance_timeout_coincides_with_other_stops() -> None:
    node_id = PlanNodeID("foo")
    arc = PlanArc(
        node_id,
        node_id,
        PlanAction("bar"),
        trigger=PlanTrigger(ConstantProposition(True)),
    )
    plan = Plan(nodes=(PlanNode(node_id),), arcs=(arc,), initial=node_id)
    execution_id = PlanExecutionID("baz")
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    clock = _MonotonicReadings(0.0, 0.1, 1.0)
    driver = SerialDriver(clock=clock.monotonic)
    driver.create_execution(execution_id, plan, context)

    result = driver.advance(
        execution_id,
        max_transitions=1,
        stop_nodes=(node_id,),
        stop_if_initial=False,
        timeout=0.5,
    )

    assert result.successes == (TransitionCompleted(execution_id, arc),)
    assert result.stopping_conditions == frozenset(
        {
            AdvancementStopCondition.STOP_NODE,
            AdvancementStopCondition.REVISITED_NODE,
            AdvancementStopCondition.TRANSITION_LIMIT,
            AdvancementStopCondition.TIMEOUT,
        }
    )


def test_advance_tracks_applicability_without_transition() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    fact = _MutableValue(False)
    initial_id = PlanNodeID("baz")
    destination_id = PlanNodeID("qux")
    arc = PlanArc(
        initial_id,
        destination_id,
        PlanAction("quux"),
        trigger=PlanTrigger(ConstantProposition(False)),
        guard=proposition,
    )
    execution_id = PlanExecutionID("corge")
    driver = SerialDriver()
    driver.create_execution(
        execution_id,
        _two_node_plan(arc),
        _context_from_fact(proposition, fact),
        track_applicability=True,
    )
    subscription = driver.subscribe_observations()
    fact.value = True

    result = driver.advance(execution_id)

    assert result.successes == ()
    assert result.stopping_conditions == frozenset(
        {AdvancementStopCondition.QUIESCENT}
    )
    assert subscription.drain() == (
        ApplicabilityChanged(execution_id, (arc,), ()),
    )


def test_applicability_inspection_ignores_unavailable_plan_actions() -> None:
    action = PlanAction("start")
    arc = PlanArc(PlanNodeID("stopped"), PlanNodeID("running"), action)
    execution_id = PlanExecutionID("worker")
    driver = SerialDriver()
    driver.create_execution(execution_id, _two_node_plan(arc))

    assert driver.applicable_arcs(execution_id, action) == (arc,)
    assert driver.applicable_arcs(execution_id, PlanAction("unknown")) == ()
    driver.request_action(execution_id, action)
    assert driver.applicable_arcs(execution_id, action) == ()


def test_applicability_inspection_preserves_edge_trigger_history() -> None:
    predicate = Predicate("Ready")
    proposition = predicate("worker")
    fact = _MutableValue(False)
    action = PlanAction("start")
    arc = PlanArc(
        PlanNodeID("stopped"),
        PlanNodeID("running"),
        action,
        trigger=PlanTrigger(proposition, TriggerMode.POLLED_EDGE),
        guard=proposition,
    )
    execution_id = PlanExecutionID("worker")
    driver = SerialDriver()
    driver.create_execution(
        execution_id,
        _two_node_plan(arc),
        _context_from_fact(proposition, fact),
    )
    subscription = driver.subscribe_observations()

    assert driver.applicable_arcs(execution_id, action) == ()
    fact.value = True
    assert driver.applicable_arcs(execution_id, action) == (arc,)
    assert subscription.drain() == ()
    assert driver.poll_triggers().successes == (
        TransitionCompleted(execution_id, arc),
    )


def test_closed_observation_subscription_retains_observations() -> None:
    arc = PlanArc(PlanNodeID("start"), PlanNodeID("finish"), PlanAction("go"))
    plan = _two_node_plan(arc)
    first_id = PlanExecutionID("first")
    second_id = PlanExecutionID("second")
    driver = SerialDriver()
    driver.create_execution(first_id, plan)
    driver.create_execution(second_id, plan)
    subscription = driver.subscribe_observations()

    assert driver.request_action(first_id, arc.action) == arc
    subscription.close()
    assert subscription.drain() == (
        ActionRequested(first_id, arc.action, ActionRequestID(0)),
        TransitionCompleted(first_id, arc, ActionRequestID(0)),
    )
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
        input_keys=(foo_proposition, baz_proposition),
    )

    foo_fact.value = True
    assert driver.notify_inputs_changed(foo_proposition).successes == ()
    assert driver.current_node_id(execution_id) == initial_id
    baz_fact.value = True
    assert driver.notify_inputs_changed(baz_proposition).successes == (
        TransitionCompleted(execution_id, arc),
    )
    assert driver.current_node_id(execution_id) == final_id


def test_direct_action_raises_after_committing_destination() -> None:
    plan, enter_arc, context = _plan_with_unavailable_destination_baseline()
    execution_id = PlanExecutionID("garply")
    driver = SerialDriver()
    driver.create_execution(execution_id, plan, context)
    subscription = driver.subscribe_observations()

    with pytest.raises(TriggerBaselineInitializationError) as caught:
        driver.request_action(execution_id, enter_arc.action)

    assert caught.value.arc == enter_arc
    assert isinstance(caught.value.__cause__, OSError)
    assert driver.current_node_id(execution_id) == enter_arc.destination
    observations = subscription.drain()
    assert observations[0] == ActionRequested(
        execution_id, enter_arc.action, ActionRequestID(0)
    )
    assert observations[1] == TransitionCompleted(
        execution_id, enter_arc, ActionRequestID(0)
    )
    assert isinstance(observations[2], ExecutionOperationError)
    assert observations[2].error is caught.value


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
    assert driver.poll_triggers().successes == ()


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
    assert driver.poll_triggers().successes == ()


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


def test_input_dependencies_apply_across_plan_states() -> None:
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
        input_keys=(foo_proposition, baz_proposition),
    )

    baz_fact.value = True
    assert driver.notify_inputs_changed(baz_proposition).successes == ()
    foo_fact.value = True
    first_results = driver.notify_inputs_changed(foo_proposition)
    first_transitions = first_results.successes
    assert first_transitions == (TransitionCompleted(execution_id, first_arc),)
    second_results = driver.notify_inputs_changed(baz_proposition)
    second_transitions = second_results.successes
    assert second_transitions == (
        TransitionCompleted(execution_id, second_arc),
    )
    assert driver.current_node_id(execution_id) == final_id


def test_input_dependent_selection_preserves_registration_order() -> None:
    first_node_id = PlanNodeID("foo")
    second_node_id = PlanNodeID("bar")
    trigger = PlanTrigger(ConstantProposition(True))
    arc = PlanArc(
        first_node_id, second_node_id, PlanAction("baz"), trigger=trigger
    )
    plan = _two_node_plan(arc)
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    first_id = PlanExecutionID("qux")
    second_id = PlanExecutionID("quux")
    third_id = PlanExecutionID("corge")
    driver = SerialDriver()
    driver.create_execution(
        first_id, plan, context, input_keys=("grault", "garply")
    )
    driver.create_execution(second_id, plan, context, input_keys=("garply",))
    driver.create_execution(third_id, plan, context, input_keys=("waldo",))

    selected = driver.dependent_execution_ids("waldo", "garply", "grault")

    assert selected == (first_id, second_id, third_id)
    assert driver.dependent_execution_ids("fred") == ()
    assert driver.dependent_execution_ids() == ()
    assert driver.current_node_id(first_id) == first_node_id
    assert driver.current_node_id(second_id) == first_node_id


def test_input_notification_reports_applicability_changes() -> None:
    predicate = Predicate("Ready")
    proposition = predicate("worker")
    fact = _MutableValue(False)
    arc = PlanArc(
        PlanNodeID("stopped"),
        PlanNodeID("running"),
        PlanAction("start"),
        guard=proposition,
    )
    execution_id = PlanExecutionID("worker")
    driver = SerialDriver()
    driver.create_execution(
        execution_id,
        _two_node_plan(arc),
        _context_from_fact(proposition, fact),
        input_keys=(proposition,),
        track_applicability=True,
    )
    subscription = driver.subscribe_observations()

    fact.value = True
    result = driver.notify_inputs_changed(proposition)
    assert result.successes == result.failures == result.exceptions == ()
    observations = subscription.drain()
    assert len(observations) == 1
    assert isinstance(observations[0], ApplicabilityChanged)
    assert observations[0].execution_id == execution_id
    assert observations[0].became_applicable == (arc,)
    assert observations[0].became_inapplicable == ()

    fact.value = False
    driver.notify_inputs_changed(proposition)
    observations = subscription.drain()
    assert len(observations) == 1
    assert isinstance(observations[0], ApplicabilityChanged)
    assert observations[0].became_applicable == ()
    assert observations[0].became_inapplicable == (arc,)


def test_notification_selects_input_dependents() -> None:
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
        input_keys=(foo_proposition,),
    )
    driver.create_execution(
        second_id,
        _two_node_plan(second_arc),
        second_context,
        input_keys=(baz_proposition,),
    )

    assert driver.notify_inputs_changed("unobserved").successes == ()
    assert driver.notify_inputs_changed().successes == ()
    results = driver.notify_inputs_changed(foo_proposition, "unobserved")
    assert results.successes == (TransitionCompleted(first_id, first_arc),)
    assert driver.current_node_id(second_id) == second_arc.source
    results = driver.notify_inputs_changed(baz_proposition)
    assert results.successes == (TransitionCompleted(second_id, second_arc),)


def test_observation_subscribers_observe_actions_independently() -> None:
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
    first_subscription = driver.subscribe_observations()
    second_subscription = driver.subscribe_observations()

    assert driver.request_action(first_id, action) == arc
    first_observations = (
        ActionRequested(first_id, action, ActionRequestID(0)),
        TransitionCompleted(first_id, arc, ActionRequestID(0)),
    )
    assert first_subscription.drain() == first_observations
    assert second_subscription.drain() == first_observations

    assert driver.request_action(second_id, action) == arc
    second_observations = (
        ActionRequested(second_id, action, ActionRequestID(1)),
        TransitionCompleted(second_id, arc, ActionRequestID(1)),
    )
    assert first_subscription.drain() == second_observations
    assert second_subscription.drain() == second_observations


def test_observation_subscription_capacity_resets_after_drain() -> None:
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
    subscription = driver.subscribe_observations(max_pending=2)

    driver.request_action(first_id, action)
    assert len(subscription.drain()) == 2
    driver.request_action(second_id, action)
    assert len(subscription.drain()) == 2


def test_observation_subscription_ignores_unsatisfied_trigger() -> None:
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
    subscription = driver.subscribe_observations()

    assert driver.poll_triggers().successes == ()
    assert subscription.drain() == ()
    fact.value = True
    assert driver.poll_triggers().successes == (
        TransitionCompleted(execution_id, arc),
    )
    assert subscription.drain() == (TransitionCompleted(execution_id, arc),)


def test_observation_subscription_overflow_does_not_affect_others() -> None:
    initial_id = PlanNodeID("foo")
    final_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(initial_id, final_id, action)
    execution_id = PlanExecutionID("qux")
    driver = SerialDriver()
    driver.create_execution(execution_id, _two_node_plan(arc))
    limited = driver.subscribe_observations(max_pending=1)
    other = driver.subscribe_observations(max_pending=2)

    driver.request_action(execution_id, action)

    with pytest.raises(ObservationSubscriptionExpiredError):
        limited.drain()
    assert len(other.drain()) == 2


def test_observation_subscription_overflow_expires() -> None:
    initial_id = PlanNodeID("foo")
    final_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(initial_id, final_id, action)
    execution_id = PlanExecutionID("qux")
    driver = SerialDriver()
    driver.create_execution(execution_id, _two_node_plan(arc))
    subscription = driver.subscribe_observations(max_pending=1)

    driver.request_action(execution_id, action)

    with pytest.raises(ObservationSubscriptionExpiredError):
        subscription.drain()
    subscription.close()
    with pytest.raises(ObservationSubscriptionExpiredError):
        subscription.drain()


@pytest.mark.parametrize("max_pending", (0, -1))
def test_observation_subscription_rejects_nonpositive_capacity(
    max_pending: int,
) -> None:
    driver = SerialDriver()

    with pytest.raises(ObservationSubscriptionConfigurationError):
        driver.subscribe_observations(max_pending=max_pending)


def test_poll_advances_one_arc_per_execution() -> None:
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

    assert driver.poll_triggers().successes == (
        TransitionCompleted(execution_id, first_arc),
    )
    assert driver.current_node_id(execution_id) == middle_id
    assert driver.poll_triggers().successes == (
        TransitionCompleted(execution_id, second_arc),
    )


def test_poll_collects_multiple_exceptions() -> None:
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

    result = driver.poll_triggers(raise_on_exception=False)
    exceptions = result.exceptions
    assert len(exceptions) == 2
    first_exception, second_exception = exceptions
    assert isinstance(first_exception, ExecutionOperationError)
    assert isinstance(second_exception, ExecutionOperationError)
    assert first_exception.execution_id == first_id
    assert second_exception.execution_id == second_id
    assert isinstance(first_exception.error, PlanEffectApplicationError)
    assert isinstance(second_exception.error, PlanEffectApplicationError)
    assert result.successes == ()

    with pytest.raises(CoordinationExceptionsError) as captured:
        result.raise_for_exceptions()
    assert captured.value.result is result


def test_poll_continues_after_execution_exceptions() -> None:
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
    subscription = driver.subscribe_observations()

    with pytest.raises(CoordinationExceptionsError) as captured:
        driver.poll_triggers()

    result = captured.value.result
    exceptions = result.exceptions
    assert len(exceptions) == 1
    exception = exceptions[0]
    assert isinstance(exception, ExecutionOperationError)
    assert exception.execution_id == failed_id
    assert isinstance(exception.error, PlanEffectApplicationError)
    assert driver.current_node_id(first_id) == first_arc.destination
    assert driver.current_node_id(failed_id) == failed_arc.source
    assert driver.current_node_id(last_id) == last_arc.destination
    assert result.successes == (
        TransitionCompleted(first_id, first_arc),
        TransitionCompleted(last_id, last_arc),
    )
    observations = subscription.drain()
    assert observations[0] == result.successes[0]
    assert observations[1] is exception
    assert observations[2] == result.successes[1]


def test_poll_reports_committed_transition_before_baseline_error() -> None:
    enter_condition = ConstantProposition(True)
    enter_trigger = PlanTrigger(enter_condition)
    plan, enter_arc, context = _plan_with_unavailable_destination_baseline(
        enter_trigger
    )
    execution_id = PlanExecutionID("garply")
    driver = SerialDriver()
    driver.create_execution(execution_id, plan, context)
    subscription = driver.subscribe_observations()

    with pytest.raises(CoordinationExceptionsError) as caught:
        driver.poll_triggers()

    result = caught.value.result
    success = TransitionCompleted(execution_id, enter_arc)
    assert result.successes == (success,)
    assert len(result.exceptions) == 1
    exception = result.exceptions[0]
    assert isinstance(exception.error, TriggerBaselineInitializationError)
    assert driver.current_node_id(execution_id) == enter_arc.destination
    assert subscription.drain() == (success, exception)


def test_poll_reports_success_despite_exception() -> None:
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

    result = driver.poll_triggers(raise_on_exception=False)

    assert result.successes == (
        TransitionCompleted(completed_id, completed_arc),
    )
    assert len(result.exceptions) == 1
    assert result.exceptions[0].execution_id == failed_id
    assert isinstance(result.exceptions[0].error, PlanEffectApplicationError)


def test_poll_respects_registration_order() -> None:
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

    assert driver.poll_triggers().successes == (
        TransitionCompleted(first_id, arc),
        TransitionCompleted(second_id, arc),
    )


def test_poll_samples_each_execution_once() -> None:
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

    assert driver.poll_triggers().successes == ()
    fact.value = True
    assert driver.poll_triggers().successes == (
        TransitionCompleted(execution_id, arc),
    )
    assert driver.poll_triggers().successes == ()
    assert driver.current_node_id(execution_id) == final_id


def test_request_action_result_reports_defined_inapplicable_action() -> None:
    start_id = PlanNodeID("start")
    middle_id = PlanNodeID("middle")
    final_id = PlanNodeID("final")
    start_action = PlanAction("start")
    finish_action = PlanAction("finish")
    start_arc = PlanArc(start_id, middle_id, start_action)
    finish_arc = PlanArc(middle_id, final_id, finish_action)
    plan = Plan(
        nodes=(PlanNode(start_id), PlanNode(middle_id), PlanNode(final_id)),
        arcs=(start_arc, finish_arc),
        initial=start_id,
    )
    execution_id = PlanExecutionID("worker")
    driver = SerialDriver()
    driver.create_execution(execution_id, plan)
    subscription = driver.subscribe_observations()

    result = driver.request_action_result(execution_id, finish_action)

    failure = ActionInapplicable(
        execution_id, finish_action, start_id, ActionRequestID(0)
    )
    assert result.failures == (failure,)
    assert result.successes == result.exceptions == ()
    assert subscription.drain() == (
        ActionRequested(execution_id, finish_action, ActionRequestID(0)),
        failure,
    )


def test_result_interface_captures_undefined_action_exception() -> None:
    arc = PlanArc(PlanNodeID("start"), PlanNodeID("finish"), PlanAction("go"))
    execution_id = PlanExecutionID("worker")
    driver = SerialDriver()
    driver.create_execution(execution_id, _two_node_plan(arc))

    result = driver.request_action_result(execution_id, PlanAction("unknown"))

    assert result.successes == result.failures == ()
    assert len(result.exceptions) == 1
    assert isinstance(result.exceptions[0].error, PlanActionNotDefinedError)
    assert result.exceptions[0].execution_id == execution_id


def test_tracking_error_retains_transition_and_resynchronizes() -> None:
    start_id = PlanNodeID("stopped")
    running_id = PlanNodeID("running")
    finished_id = PlanNodeID("finished")
    predicate = Predicate("Ready")
    proposition = predicate("worker")
    readiness = _IntermittentValue(True)
    start_arc = PlanArc(start_id, running_id, PlanAction("start"))
    finish_arc = PlanArc(
        running_id, finished_id, PlanAction("finish"), guard=proposition
    )
    plan = Plan(
        nodes=(
            PlanNode(start_id),
            PlanNode(running_id),
            PlanNode(finished_id),
        ),
        arcs=(start_arc, finish_arc),
        initial=start_id,
    )
    execution_id = PlanExecutionID("worker")
    driver = SerialDriver()
    interpretation = FluentInterpretation({proposition: readiness.read})
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    driver.create_execution(
        execution_id, plan, context, track_applicability=True
    )
    subscription = driver.subscribe_observations()
    readiness.available = False

    result = driver.request_action_result(execution_id, start_arc.action)

    assert result.successes == (
        TransitionCompleted(execution_id, start_arc, ActionRequestID(0)),
    )
    assert len(result.exceptions) == 1
    assert isinstance(result.exceptions[0].error, ApplicabilityTrackingError)
    assert driver.current_node_id(execution_id) == running_id
    observations = subscription.drain()
    assert len(observations) == 3
    assert isinstance(observations[0], ActionRequested)
    assert observations[1] is result.successes[0]
    assert observations[2] is result.exceptions[0]

    readiness.available = True
    result = driver.poll_triggers()
    assert result.successes == result.exceptions == ()
    observations = subscription.drain()
    assert len(observations) == 1
    assert isinstance(observations[0], ApplicabilityResynchronized)
    assert observations[0].execution_id == execution_id
    assert observations[0].applicable_arcs == (finish_arc,)


def test_undefined_action_raises_and_is_observed() -> None:
    arc = PlanArc(PlanNodeID("start"), PlanNodeID("finish"), PlanAction("go"))
    execution_id = PlanExecutionID("worker")
    action = PlanAction("unknown")
    driver = SerialDriver()
    driver.create_execution(execution_id, _two_node_plan(arc))
    subscription = driver.subscribe_observations()

    with pytest.raises(PlanActionNotDefinedError):
        driver.request_action(execution_id, action)

    observations = subscription.drain()
    assert observations[0] == ActionRequested(
        execution_id, action, ActionRequestID(0)
    )
    exception = observations[1]
    assert isinstance(exception, ExecutionOperationError)
    assert isinstance(exception.error, PlanActionNotDefinedError)
    assert exception.request_id == ActionRequestID(0)
