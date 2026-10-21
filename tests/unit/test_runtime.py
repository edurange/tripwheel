#!/usr/bin/env python3
# tests/unit/test_runtime.py

"""Unit tests for action selection and plan traversal."""

import pytest

from tripwheel.effect import (
    PlanEffect,
    PlanEffectApplicationError,
    PlanEffectMechanismMissingError,
)
from tripwheel.execution import Execution, ExecutionAtom
from tripwheel.plan import (
    Plan,
    PlanAction,
    PlanArc,
    PlanNode,
    PlanNodeID,
    PlanTrigger,
    TriggerMode,
)
from tripwheel.realization import (
    AcquireRealization,
    OperateRealization,
    RealizationID,
    RealizationRegistry,
)
from tripwheel.runtime import (
    ApplicabilityResynchronization,
    ApplicabilityTrackingError,
    PlanActionNotDefinedError,
    PlanExecution,
    PlanLogicalContextMissingError,
    TriggerBaselineInitializationError,
)
from tripwheel.util.logic import BOOLEAN_LOGIC
from tripwheel.util.proposition import (
    EMPTY_VALUATION,
    ConstantProposition,
    FluentInterpretation,
    LogicalContext,
    Predicate,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-21T16:41:21+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class _MutableValue:
    def __init__(self, value: bool) -> None:
        self.value = value

    def read(self) -> bool:
        return self.value


class _IntermittentValue:
    def __init__(self, value: bool, available: bool = True) -> None:
        self.value = value
        self.available = available

    def read(self) -> bool:
        if not self.available:
            raise OSError("source unavailable")
        return self.value


class _RegistryAcquirer:
    def __init__(
        self, registry: RealizationRegistry, execution: Execution
    ) -> None:
        self.registry = registry
        self.execution = execution

    def acquire(self, request: AcquireRealization) -> None:
        self.registry.bind(request.id, self.execution)


class _StubAtom(ExecutionAtom):
    pass


class _StubExecution(Execution):
    pass


@pytest.fixture
def empty_context() -> LogicalContext[bool]:
    return LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)


def _fail_acquisition(_request: AcquireRealization) -> None:
    raise OSError("acquisition failed")


def _fail_destination_baseline() -> bool:
    raise OSError("baseline unavailable")


def _two_node_plan(arc: PlanArc) -> Plan:
    plan = Plan(
        nodes=(PlanNode(arc.source), PlanNode(arc.destination)),
        arcs=(arc,),
        initial=arc.source,
    )
    return plan


def test_applicability_tracking_reports_guard_changes() -> None:
    initial_node_id = PlanNodeID("initial")
    destination_node_id = PlanNodeID("destination")
    predicate = Predicate("Ready")
    proposition = predicate("worker")
    fact = _MutableValue(False)
    interpretation = FluentInterpretation({proposition: fact.read})
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("start"),
        guard=proposition,
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, context, track_applicability=True)

    assert execution._refresh_applicability() is None
    fact.value = True
    applicability = execution._refresh_applicability()
    assert applicability.became_applicable == (arc,)
    assert applicability.became_inapplicable == ()
    assert execution._refresh_applicability() is None
    fact.value = False
    applicability = execution._refresh_applicability()
    assert applicability.became_applicable == ()
    assert applicability.became_inapplicable == (arc,)


def test_applicability_tracking_resynchronizes_after_failed_sample() -> None:
    initial_node_id = PlanNodeID("initial")
    destination_node_id = PlanNodeID("destination")
    predicate = Predicate("Ready")
    proposition = predicate("worker")
    source = _IntermittentValue(True)
    interpretation = FluentInterpretation({proposition: source.read})
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("start"),
        guard=proposition,
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, context, track_applicability=True)
    source.available = False

    with pytest.raises(ApplicabilityTrackingError) as caught:
        execution._refresh_applicability()
    assert isinstance(caught.value.__cause__, OSError)

    source.available = True
    applicability = execution._refresh_applicability()
    assert isinstance(applicability, ApplicabilityResynchronization)
    assert applicability.applicable_arcs == (arc,)
    assert execution._refresh_applicability() is None


def test_applicability_tracks_alternative_arcs_independently() -> None:
    stopped_id = PlanNodeID("stopped")
    running_id = PlanNodeID("running")
    fallback_id = PlanNodeID("fallback")
    predicate = Predicate("Ready")
    proposition = predicate("worker")
    readiness = _MutableValue(False)
    interpretation = FluentInterpretation({proposition: readiness.read})
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    start_action = PlanAction("start")
    ready_arc = PlanArc(
        stopped_id, running_id, start_action, guard=proposition
    )
    fallback_arc = PlanArc(stopped_id, fallback_id, start_action)
    plan = Plan(
        nodes=(
            PlanNode(stopped_id),
            PlanNode(running_id),
            PlanNode(fallback_id),
        ),
        arcs=(ready_arc, fallback_arc),
        initial=stopped_id,
    )
    execution = PlanExecution(plan, context, track_applicability=True)

    assert execution._refresh_applicability() is None
    readiness.value = True
    applicability = execution._refresh_applicability()
    assert applicability.became_applicable == (ready_arc,)
    assert applicability.became_inapplicable == ()
    readiness.value = False
    applicability = execution._refresh_applicability()
    assert applicability.became_applicable == ()
    assert applicability.became_inapplicable == (ready_arc,)


def test_apply_action_ignores_undefined_action() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    arc = PlanArc(initial_node_id, destination_node_id, PlanAction("baz"))
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan)

    with pytest.raises(PlanActionNotDefinedError):
        execution.apply_action(PlanAction("qux"))
    assert execution.current_node_id == initial_node_id


def test_apply_action_traverses_matching_arc() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(initial_node_id, destination_node_id, action)
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan)

    assert execution.apply_action(action) == arc
    assert execution.current_node_id == destination_node_id


def test_execution_recognizes_declared_terminal_node() -> None:
    initial_node_id = PlanNodeID("foo")
    terminal_node_id = PlanNodeID("bar")
    arc = PlanArc(initial_node_id, terminal_node_id, PlanAction("baz"))
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(terminal_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
        terminal_node_ids=(terminal_node_id,),
    )
    execution = PlanExecution(plan)

    assert execution.is_terminal() is False
    assert execution.apply_action(arc.action) == arc
    assert execution.is_terminal() is True


def test_failed_destination_baseline_preserves_committed_transition() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    final_node_id = PlanNodeID("baz")
    predicate = Predicate("Qux")
    proposition = predicate("quux")
    request = AcquireRealization(RealizationID("corge"), _StubAtom())
    launch_arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("grault"),
        effect=request,
    )
    triggered_arc = PlanArc(
        destination_node_id,
        final_node_id,
        PlanAction("garply"),
        trigger=PlanTrigger(proposition, TriggerMode.POLLED_EDGE),
    )
    plan = Plan(
        nodes=(
            PlanNode(initial_node_id),
            PlanNode(destination_node_id),
            PlanNode(final_node_id),
        ),
        arcs=(launch_arc, triggered_arc),
        initial=initial_node_id,
    )
    registry = RealizationRegistry()
    acquired = _StubExecution()
    acquirer = _RegistryAcquirer(registry, acquired)
    logic = LogicalContext(
        BOOLEAN_LOGIC,
        FluentInterpretation({proposition: _fail_destination_baseline}),
    )
    execution = PlanExecution(plan, logic, acquirer.acquire)

    with pytest.raises(TriggerBaselineInitializationError) as caught:
        execution.apply_action(launch_arc.action)
    assert caught.value.arc == launch_arc
    assert caught.value.node_id == destination_node_id
    assert isinstance(caught.value.__cause__, OSError)
    assert execution.current_node_id == destination_node_id
    assert registry.lookup(request.id) is acquired


def test_failed_poll_preserves_edge_history() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    first_predicate = Predicate("Baz")
    first_proposition = first_predicate("qux")
    second_predicate = Predicate("Quux")
    second_proposition = second_predicate("corge")
    first_value = _MutableValue(False)
    second_value = _IntermittentValue(False)
    interpretation = FluentInterpretation(
        {
            first_proposition: first_value.read,
            second_proposition: second_value.read,
        }
    )
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    edge_trigger = PlanTrigger(first_proposition, TriggerMode.POLLED_EDGE)
    level_trigger = PlanTrigger(second_proposition, TriggerMode.LEVEL)
    edge_arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("grault"),
        trigger=edge_trigger,
    )
    level_arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("garply"),
        trigger=level_trigger,
    )
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(edge_arc, level_arc),
        initial=initial_node_id,
    )
    execution = PlanExecution(plan, context)
    first_value.value = True
    second_value.available = False

    with pytest.raises(OSError, match="source unavailable"):
        execution.apply_triggered_action()
    assert execution.current_node_id == initial_node_id

    second_value.available = True
    assert execution.apply_triggered_action() == edge_arc
    assert execution.current_node_id == destination_node_id


def test_failed_realization_leaves_recovery_action_available() -> None:
    initial_node_id = PlanNodeID("foo")
    active_node_id = PlanNodeID("bar")
    recovery_node_id = PlanNodeID("baz")
    launch_action = PlanAction("qux")
    recovery_action = PlanAction("quux")
    request = AcquireRealization(RealizationID("corge"), _StubAtom())
    launch_arc = PlanArc(
        initial_node_id,
        active_node_id,
        launch_action,
        effect=request,
    )
    recovery_arc = PlanArc(initial_node_id, recovery_node_id, recovery_action)
    plan = Plan(
        nodes=(
            PlanNode(initial_node_id),
            PlanNode(active_node_id),
            PlanNode(recovery_node_id),
        ),
        arcs=(launch_arc, recovery_arc),
        initial=initial_node_id,
    )

    execution = PlanExecution(plan, apply_effect=_fail_acquisition)

    with pytest.raises(PlanEffectApplicationError) as caught:
        execution.apply_action(launch_action)
    assert caught.value.effect == request
    assert isinstance(caught.value.__cause__, OSError)
    assert execution.current_node_id == initial_node_id
    assert execution.apply_action(recovery_action) == recovery_arc
    assert execution.current_node_id == recovery_node_id


def test_guard_requires_context_at_construction() -> None:
    initial_id = PlanNodeID("foo")
    final_id = PlanNodeID("bar")
    guard = ConstantProposition(True)
    arc = PlanArc(initial_id, final_id, PlanAction("baz"), guard=guard)
    plan = _two_node_plan(arc)

    with pytest.raises(PlanLogicalContextMissingError):
        PlanExecution(plan)


def test_initially_satisfied_polled_edge_does_not_advance(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    trigger = PlanTrigger(ConstantProposition(True), TriggerMode.POLLED_EDGE)
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("baz"),
        trigger=trigger,
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_triggered_action() is None
    assert execution.current_node_id == initial_node_id


def test_level_trigger_remains_available_after_guard_is_satisfied() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    predicate = Predicate("Baz")
    guard = predicate("qux")
    mutable_guard = _MutableValue(False)
    context = LogicalContext(
        BOOLEAN_LOGIC, FluentInterpretation({guard: mutable_guard.read})
    )
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("quux"),
        trigger=PlanTrigger(ConstantProposition(True), TriggerMode.LEVEL),
        guard=guard,
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, context)

    assert execution.apply_triggered_action() is None
    mutable_guard.value = True
    assert execution.apply_triggered_action() == arc
    assert execution.current_node_id == destination_node_id


def test_level_trigger_requires_context_at_construction() -> None:
    initial_id = PlanNodeID("foo")
    second_id = PlanNodeID("bar")
    advance_arc = PlanArc(initial_id, second_id, PlanAction("baz"))
    trigger = PlanTrigger(ConstantProposition(True), TriggerMode.LEVEL)
    triggered_arc = PlanArc(
        second_id, initial_id, PlanAction("qux"), trigger=trigger
    )
    plan = Plan(
        nodes=(PlanNode(initial_id), PlanNode(second_id)),
        arcs=(advance_arc, triggered_arc),
        initial=initial_id,
    )

    with pytest.raises(PlanLogicalContextMissingError):
        PlanExecution(plan)


def test_node_without_outgoing_arcs_is_not_implicitly_terminal() -> None:
    initial_node_id = PlanNodeID("foo")
    plan = Plan(
        nodes=(PlanNode(initial_node_id),), arcs=(), initial=initial_node_id
    )
    execution = PlanExecution(plan)

    assert execution.is_terminal() is False


def test_plan_execution_presents_operation_to_effect_handler() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    operation = OperateRealization(RealizationID("qux"), _StubAtom())
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("baz"),
        effect=operation,
    )
    observed_effects: list[PlanEffect] = []
    execution = PlanExecution(
        _two_node_plan(arc), apply_effect=observed_effects.append
    )

    assert execution.apply_action(arc.action) == arc
    assert observed_effects == [operation]
    assert execution.current_node_id == destination_node_id


def test_polled_edge_advances_after_rising_satisfaction() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    predicate = Predicate("Baz")
    proposition = predicate("qux")
    mutable_value = _MutableValue(False)
    context = LogicalContext(
        BOOLEAN_LOGIC, FluentInterpretation({proposition: mutable_value.read})
    )
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("quux"),
        trigger=PlanTrigger(proposition, TriggerMode.POLLED_EDGE),
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, context)

    mutable_value.value = True
    assert execution.apply_triggered_action() == arc
    assert execution.current_node_id == destination_node_id


def test_polled_edge_ignores_change_in_other_state() -> None:
    initial_node_id = PlanNodeID("foo")
    second_node_id = PlanNodeID("bar")
    destination_node_id = PlanNodeID("baz")
    predicate = Predicate("Qux")
    proposition = predicate("quux")
    mutable_value = _MutableValue(False)
    context = LogicalContext(
        BOOLEAN_LOGIC, FluentInterpretation({proposition: mutable_value.read})
    )
    depart_arc = PlanArc(initial_node_id, second_node_id, PlanAction("corge"))
    return_arc = PlanArc(second_node_id, initial_node_id, PlanAction("grault"))
    triggered_arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("garply"),
        trigger=PlanTrigger(proposition, TriggerMode.POLLED_EDGE),
    )
    plan = Plan(
        nodes=(
            PlanNode(initial_node_id),
            PlanNode(second_node_id),
            PlanNode(destination_node_id),
        ),
        arcs=(depart_arc, return_arc, triggered_arc),
        initial=initial_node_id,
    )
    execution = PlanExecution(plan, context)

    assert execution.apply_action(depart_arc.action) == depart_arc
    mutable_value.value = True
    assert execution.apply_action(return_arc.action) == return_arc
    assert execution.apply_triggered_action() is None
    assert execution.current_node_id == initial_node_id


def test_polled_edge_is_consumed_while_guard_is_unsatisfied() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    trigger_predicate = Predicate("Baz")
    guard_predicate = Predicate("Qux")
    trigger_proposition = trigger_predicate("quux")
    guard_proposition = guard_predicate("corge")
    mutable_value = _MutableValue(False)
    mutable_guard = _MutableValue(False)
    fluent_mapping = {
        trigger_proposition: mutable_value.read,
        guard_proposition: mutable_guard.read,
    }
    interpretation = FluentInterpretation(fluent_mapping)
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    action = PlanAction("grault")
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        action,
        trigger=PlanTrigger(trigger_proposition, TriggerMode.POLLED_EDGE),
        guard=guard_proposition,
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, context)

    mutable_value.value = True
    assert execution.apply_triggered_action() is None

    mutable_guard.value = True
    assert execution.apply_triggered_action() is None
    assert execution.current_node_id == initial_node_id


def test_polled_edge_requires_context_at_construction() -> None:
    initial_id = PlanNodeID("foo")
    final_id = PlanNodeID("bar")
    trigger = PlanTrigger(ConstantProposition(True), TriggerMode.POLLED_EDGE)
    arc = PlanArc(initial_id, final_id, PlanAction("baz"), trigger=trigger)
    plan = _two_node_plan(arc)

    with pytest.raises(PlanLogicalContextMissingError):
        PlanExecution(plan)


def test_polled_edge_self_transition_reestablishes_baseline() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    predicate = Predicate("Baz")
    proposition = predicate("qux")
    mutable_value = _MutableValue(False)
    context = LogicalContext(
        BOOLEAN_LOGIC, FluentInterpretation({proposition: mutable_value.read})
    )
    self_arc = PlanArc(initial_node_id, initial_node_id, PlanAction("quux"))
    triggered_arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("corge"),
        trigger=PlanTrigger(proposition, TriggerMode.POLLED_EDGE),
    )
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(self_arc, triggered_arc),
        initial=initial_node_id,
    )
    execution = PlanExecution(plan, context)

    mutable_value.value = True
    assert execution.apply_action(self_arc.action) == self_arc
    assert execution.apply_triggered_action() is None
    assert execution.current_node_id == initial_node_id


def test_realization_acquired_before_transition_commits() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    request = AcquireRealization(RealizationID("qux"), _StubAtom())
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("baz"),
        effect=request,
    )
    registry = RealizationRegistry()
    realized_execution = _StubExecution()

    acquirer = _RegistryAcquirer(registry, realized_execution)
    execution = PlanExecution(
        _two_node_plan(arc), apply_effect=acquirer.acquire
    )
    assert execution.apply_action(arc.action) == arc
    assert execution.current_node_id == destination_node_id
    assert registry.lookup(request.id) is realized_execution


def test_realization_requires_acquisition_mechanism() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    request = AcquireRealization(RealizationID("qux"), _StubAtom())
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        action,
        effect=request,
    )
    execution = PlanExecution(_two_node_plan(arc))

    with pytest.raises(PlanEffectMechanismMissingError):
        execution.apply_action(action)
    assert execution.current_node_id == initial_node_id


def test_recovered_baseline_does_not_fabricate_rising_edge() -> None:
    initial_node_id = PlanNodeID("foo")
    middle_node_id = PlanNodeID("bar")
    final_node_id = PlanNodeID("baz")
    predicate = Predicate("Qux")
    proposition = predicate("quux")
    source = _IntermittentValue(True, available=False)
    interpretation = FluentInterpretation({proposition: source.read})
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    enter_action = PlanAction("corge")
    enter_arc = PlanArc(initial_node_id, middle_node_id, enter_action)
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
    execution = PlanExecution(plan, context)

    with pytest.raises(TriggerBaselineInitializationError):
        execution.apply_action(enter_action)
    assert execution.current_node_id == middle_node_id
    with pytest.raises(OSError, match="source unavailable"):
        execution.apply_triggered_action()

    source.available = True
    assert execution.apply_triggered_action() is None
    source.value = False
    assert execution.apply_triggered_action() is None
    source.value = True
    assert execution.apply_triggered_action() == edge_arc


def test_satisfied_guard_allows_action_traversal(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        action,
        guard=ConstantProposition(True),
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_action(action) == arc
    assert execution.current_node_id == destination_node_id


def test_satisfied_level_trigger_advances(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("baz"),
        trigger=PlanTrigger(ConstantProposition(True), TriggerMode.LEVEL),
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_triggered_action() == arc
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
    execution = PlanExecution(plan)

    assert execution.select_arc(action) == first_arc


def test_select_arc_skips_earlier_arc_with_unsatisfied_guard(
    empty_context: LogicalContext[bool],
) -> None:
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
    execution = PlanExecution(plan, empty_context)

    assert execution.select_arc(action) == second_arc


def test_triggered_action_selects_first_satisfied_arc(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    first_destination_id = PlanNodeID("bar")
    second_destination_id = PlanNodeID("baz")
    action = PlanAction("qux")
    trigger = PlanTrigger(ConstantProposition(True), TriggerMode.LEVEL)
    first_arc = PlanArc(
        initial_node_id, first_destination_id, action, trigger=trigger
    )
    second_arc = PlanArc(
        initial_node_id, second_destination_id, action, trigger=trigger
    )
    plan = Plan(
        nodes=(
            PlanNode(initial_node_id),
            PlanNode(first_destination_id),
            PlanNode(second_destination_id),
        ),
        arcs=(first_arc, second_arc),
        initial=initial_node_id,
    )
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_triggered_action() == first_arc
    assert execution.current_node_id == first_destination_id


def test_triggered_action_skips_guarded_arc_with_same_action(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    first_destination_id = PlanNodeID("bar")
    second_destination_id = PlanNodeID("baz")
    action = PlanAction("qux")
    trigger = PlanTrigger(ConstantProposition(True), TriggerMode.LEVEL)
    first_arc = PlanArc(
        initial_node_id,
        first_destination_id,
        action,
        trigger=trigger,
        guard=ConstantProposition(False),
    )
    second_arc = PlanArc(
        initial_node_id, second_destination_id, action, trigger=trigger
    )
    plan = Plan(
        nodes=(
            PlanNode(initial_node_id),
            PlanNode(first_destination_id),
            PlanNode(second_destination_id),
        ),
        arcs=(first_arc, second_arc),
        initial=initial_node_id,
    )
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_triggered_action() == second_arc
    assert execution.current_node_id == second_destination_id


def test_triggered_action_skips_unsatisfied_trigger_with_same_action(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    first_destination_id = PlanNodeID("bar")
    second_destination_id = PlanNodeID("baz")
    action = PlanAction("qux")
    first_arc = PlanArc(
        initial_node_id,
        first_destination_id,
        action,
        trigger=PlanTrigger(ConstantProposition(False), TriggerMode.LEVEL),
    )
    second_arc = PlanArc(
        initial_node_id,
        second_destination_id,
        action,
        trigger=PlanTrigger(ConstantProposition(True), TriggerMode.LEVEL),
    )
    plan = Plan(
        nodes=(
            PlanNode(initial_node_id),
            PlanNode(first_destination_id),
            PlanNode(second_destination_id),
        ),
        arcs=(first_arc, second_arc),
        initial=initial_node_id,
    )
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_triggered_action() == second_arc
    assert execution.current_node_id == second_destination_id


def test_unsatisfied_guard_blocks_level_trigger(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("baz"),
        trigger=PlanTrigger(ConstantProposition(True), TriggerMode.LEVEL),
        guard=ConstantProposition(False),
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_triggered_action() is None
    assert execution.current_node_id == initial_node_id


def test_unsatisfied_guard_prevents_action_traversal(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        action,
        guard=ConstantProposition(False),
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_action(action) is None
    assert execution.current_node_id == initial_node_id


def test_unsatisfied_level_trigger_does_not_advance(
    empty_context: LogicalContext[bool],
) -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("baz"),
        trigger=PlanTrigger(ConstantProposition(False), TriggerMode.LEVEL),
    )
    plan = _two_node_plan(arc)
    execution = PlanExecution(plan, empty_context)

    assert execution.apply_triggered_action() is None
    assert execution.current_node_id == initial_node_id
