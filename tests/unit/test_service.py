#!/usr/bin/env python3
# tests/unit/test_service.py

"""Tests for application-facing service controls and state summaries."""

import pytest

from tripwheel.driver import (
    ActionRequestID,
    ActionRequested,
    ApplicabilityChanged,
    PlanExecutionID,
    SerialDriver,
    TransitionCompleted,
)
from tripwheel.plan import (
    TERMINAL,
    Plan,
    PlanAction,
    PlanArc,
    PlanNode,
    PlanNodeGroup,
    PlanNodeID,
    PlanNodeLabel,
    PlanTrigger,
)
from tripwheel.service import (
    Service,
    ServiceControlNotExposedError,
    ServiceDefinition,
    ServiceID,
    ServiceStateLabel,
)
from tripwheel.util.logic import BOOLEAN_LOGIC
from tripwheel.util.proposition import LogicalContext, Predicate, Valuation

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-27T03:25:23+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


def test_service_applicable_controls_restricts_to_exposed_actions() -> None:
    stopped_id = PlanNodeID("stopped")
    running_id = PlanNodeID("running")
    start_action = PlanAction("start")
    stop_action = PlanAction("stop")
    start_arc = PlanArc(stopped_id, running_id, start_action)
    stop_arc = PlanArc(running_id, stopped_id, stop_action)
    plan = Plan(
        nodes=(PlanNode(stopped_id), PlanNode(running_id)),
        arcs=(start_arc, stop_arc),
        initial=stopped_id,
    )
    definition = ServiceDefinition(
        ServiceID("worker"), plan, controls=(start_action,)
    )
    driver = SerialDriver()
    service = Service(definition, driver, PlanExecutionID("worker"))

    assert service.applicable_controls() == (start_action,)
    assert service.request_control(start_action) == start_arc
    assert service.applicable_controls() == ()
    assert driver.applicable_arcs(PlanExecutionID("worker"), stop_action) == (
        stop_arc,
    )


def test_service_control_exposes_only_selected_plan_actions() -> None:
    stopped_id = PlanNodeID("stopped")
    running_id = PlanNodeID("running")
    stopping_id = PlanNodeID("stopping")
    start_action = PlanAction("start")
    stop_action = PlanAction("stop")
    complete_action = PlanAction("complete")
    start_arc = PlanArc(stopped_id, running_id, start_action)
    stop_arc = PlanArc(running_id, stopping_id, stop_action)
    complete_arc = PlanArc(stopping_id, stopped_id, complete_action)
    plan = Plan(
        nodes=(
            PlanNode(stopped_id),
            PlanNode(running_id),
            PlanNode(stopping_id),
        ),
        arcs=(start_arc, stop_arc, complete_arc),
        initial=stopped_id,
    )
    service_id = ServiceID("worker")
    execution_id = PlanExecutionID("worker-execution")
    definition = ServiceDefinition(
        service_id, plan, controls=(start_action, stop_action)
    )
    driver = SerialDriver()
    service = Service(definition, driver, execution_id)

    assert service.id == service_id
    assert service.request_control(start_action) == start_arc
    assert service.request_control(stop_action) == stop_arc
    with pytest.raises(ServiceControlNotExposedError):
        service.request_control(complete_action)
    assert driver.current_node_id(execution_id) == stopping_id
    assert driver.request_action(execution_id, complete_action) == complete_arc
    assert service.current_node_id() == stopped_id


def test_service_control_produces_driver_transition_observation() -> None:
    stopped_id = PlanNodeID("stopped")
    running_id = PlanNodeID("running")
    start_action = PlanAction("start")
    arc = PlanArc(stopped_id, running_id, start_action)
    plan = Plan(
        nodes=(PlanNode(stopped_id), PlanNode(running_id)),
        arcs=(arc,),
        initial=stopped_id,
    )
    definition = ServiceDefinition(
        ServiceID("worker"), plan, controls=(start_action,)
    )
    execution_id = PlanExecutionID("worker-execution")
    driver = SerialDriver()
    service = Service(definition, driver, execution_id)
    subscription = driver.subscribe_observations()

    assert service.request_control(start_action) == arc
    assert subscription.drain() == (
        ActionRequested(execution_id, arc.action, ActionRequestID(0)),
        TransitionCompleted(execution_id, arc, ActionRequestID(0)),
    )


def test_service_definition_snapshots_state_label_mappings() -> None:
    ready_id = PlanNodeID("ready")
    group_label = PlanNodeLabel("operational")
    group = PlanNodeGroup(group_label, (ready_id,))
    plan = Plan(
        nodes=(PlanNode(ready_id),),
        arcs=(),
        initial=ready_id,
        node_groups=(group,),
    )
    available_label = ServiceStateLabel("available")
    operational_label = ServiceStateLabel("operational")
    changed_label = ServiceStateLabel("changed")
    node_labels = {ready_id: available_label}
    group_labels = {group_label: operational_label}
    service_id = ServiceID("worker")
    definition = ServiceDefinition(
        service_id,
        plan,
        state_labels=node_labels,
        group_state_labels=group_labels,
    )

    node_labels[ready_id] = changed_label
    group_labels[group_label] = changed_label

    assert definition.state_labels[ready_id] == available_label
    assert definition.group_state_labels[group_label] == operational_label


def test_service_forwards_applicability_tracking_option() -> None:
    stopped_id = PlanNodeID("stopped")
    running_id = PlanNodeID("running")
    start_action = PlanAction("start")
    stop_action = PlanAction("stop")
    start_arc = PlanArc(stopped_id, running_id, start_action)
    stop_arc = PlanArc(running_id, stopped_id, stop_action)
    plan = Plan(
        nodes=(PlanNode(stopped_id), PlanNode(running_id)),
        arcs=(start_arc, stop_arc),
        initial=stopped_id,
    )
    definition = ServiceDefinition(
        ServiceID("worker"), plan, controls=(start_action, stop_action)
    )
    execution_id = PlanExecutionID("worker")
    driver = SerialDriver()
    service = Service(
        definition, driver, execution_id, track_applicability=True
    )
    subscription = driver.subscribe_observations()

    assert service.request_control(start_action) == start_arc
    observations = subscription.drain()
    assert len(observations) == 3
    assert isinstance(observations[2], ApplicabilityChanged)
    assert observations[2].became_applicable == (stop_arc,)
    assert observations[2].became_inapplicable == (start_arc,)


def test_service_forwards_input_keys_to_driver() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    initial_id = PlanNodeID("initial")
    final_id = PlanNodeID("final")
    action = PlanAction("advance")
    trigger = PlanTrigger(proposition)
    arc = PlanArc(initial_id, final_id, action, trigger=trigger)
    plan = Plan(
        nodes=(PlanNode(initial_id), PlanNode(final_id)),
        arcs=(arc,),
        initial=initial_id,
    )
    service_id = ServiceID("worker")
    execution_id = PlanExecutionID("worker-execution")
    definition = ServiceDefinition(service_id, plan)
    valuation = Valuation({proposition: True})
    context = LogicalContext(BOOLEAN_LOGIC, valuation)
    driver = SerialDriver()
    service = Service(
        definition,
        driver,
        execution_id,
        context,
        input_keys=(proposition,),
    )

    assert driver.notify_inputs_changed("unrelated").successes == ()
    assert service.current_node_id() == initial_id
    assert driver.notify_inputs_changed(proposition).successes == (
        TransitionCompleted(execution_id, arc),
    )
    assert service.current_node_id() == final_id


def test_service_reports_declared_terminal_state() -> None:
    initial_id = PlanNodeID("foo")
    terminal_id = PlanNodeID("bar")
    action = PlanAction("baz")
    arc = PlanArc(initial_id, terminal_id, action)
    plan = Plan(
        nodes=(PlanNode(initial_id), PlanNode(terminal_id)),
        arcs=(arc,),
        initial=initial_id,
        terminal_node_ids=(terminal_id,),
    )
    definition = ServiceDefinition(ServiceID("qux"), plan, controls=(action,))
    driver = SerialDriver()
    service = Service(definition, driver, PlanExecutionID("quux"))

    assert not service.is_terminal()
    service.request_control(action)
    assert service.is_terminal()


def test_service_state_labels_combine_node_and_terminal_groups() -> None:
    initial_id = PlanNodeID("initial")
    final_id = PlanNodeID("final")
    action = PlanAction("finish")
    arc = PlanArc(initial_id, final_id, action)
    plan = Plan(
        nodes=(PlanNode(initial_id), PlanNode(final_id)),
        arcs=(arc,),
        initial=initial_id,
        terminal_node_ids=(final_id,),
    )
    completed_label = ServiceStateLabel("completed")
    definition = ServiceDefinition(
        ServiceID("worker"),
        plan,
        state_labels={final_id: completed_label},
        group_state_labels={TERMINAL: completed_label},
    )
    driver = SerialDriver()
    execution_id = PlanExecutionID("worker-execution")
    service = Service(definition, driver, execution_id)

    assert service.state_labels() == ()
    assert driver.request_action(execution_id, action) == arc
    assert service.state_labels() == (completed_label,)


def test_service_state_labels_grouped_and_overlapping_nodes() -> None:
    stopped_id = PlanNodeID("stopped")
    ready_id = PlanNodeID("ready")
    degraded_id = PlanNodeID("degraded")
    start_action = PlanAction("start")
    degrade_action = PlanAction("degrade")
    start_arc = PlanArc(stopped_id, ready_id, start_action)
    degrade_arc = PlanArc(ready_id, degraded_id, degrade_action)
    operational_group_label = PlanNodeLabel("operational")
    degraded_group_label = PlanNodeLabel("degraded")
    operational_group = PlanNodeGroup(
        operational_group_label, (ready_id, degraded_id)
    )
    degraded_group = PlanNodeGroup(degraded_group_label, (degraded_id,))
    plan = Plan(
        nodes=(
            PlanNode(stopped_id),
            PlanNode(ready_id),
            PlanNode(degraded_id),
        ),
        arcs=(start_arc, degrade_arc),
        initial=stopped_id,
        node_groups=(operational_group, degraded_group),
    )
    operational_label = ServiceStateLabel("operational")
    degraded_label = ServiceStateLabel("degraded")
    labels = {
        operational_group_label: operational_label,
        degraded_group_label: degraded_label,
    }
    definition = ServiceDefinition(
        ServiceID("worker"), plan, group_state_labels=labels
    )
    driver = SerialDriver()
    execution_id = PlanExecutionID("worker-execution")
    service = Service(definition, driver, execution_id)

    assert service.state_labels() == ()
    assert driver.request_action(execution_id, start_action) == start_arc
    assert service.state_labels() == (operational_label,)
    assert driver.request_action(execution_id, degrade_action) == degrade_arc
    assert service.state_labels() == (operational_label, degraded_label)


def test_service_state_summary_reads_execution_state() -> None:
    initial_id = PlanNodeID("initial")
    active_id = PlanNodeID("active")
    final_id = PlanNodeID("final")
    start_action = PlanAction("start")
    finish_action = PlanAction("finish")
    start_arc = PlanArc(initial_id, active_id, start_action)
    finish_arc = PlanArc(active_id, final_id, finish_action)
    plan = Plan(
        nodes=(PlanNode(initial_id), PlanNode(active_id), PlanNode(final_id)),
        arcs=(start_arc, finish_arc),
        initial=initial_id,
    )
    initial_label = ServiceStateLabel("inactive")
    active_label = ServiceStateLabel("available")
    labels = {initial_id: initial_label, active_id: active_label}
    definition = ServiceDefinition(
        ServiceID("worker"), plan, state_labels=labels
    )
    driver = SerialDriver()
    execution_id = PlanExecutionID("worker-execution")
    service = Service(definition, driver, execution_id)

    assert service.current_node_id() == initial_id
    assert service.state_labels() == (initial_label,)
    assert driver.request_action(execution_id, start_action) == start_arc
    assert service.current_node_id() == active_id
    assert service.state_labels() == (active_label,)
    assert driver.request_action(execution_id, finish_action) == finish_arc
    assert service.current_node_id() == final_id
    assert service.state_labels() == ()
