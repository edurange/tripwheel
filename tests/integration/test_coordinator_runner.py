#!/usr/bin/env python3
# tests/integration/test_coordinator_runner.py

"""Integration tests for autonomous scheduling from stub input changes."""

import dataclasses

from tripwheel.coordinator import Coordinator
from tripwheel.driver import PlanExecutionID
from tripwheel.plan import (
    Plan,
    PlanAction,
    PlanArc,
    PlanNode,
    PlanNodeID,
    PlanTrigger,
    TriggerMode,
)
from tripwheel.runner import CoordinatorRunner, InputPoller
from tripwheel.scheduler import FIFOScheduler
from tripwheel.service import Service, ServiceDefinition, ServiceID
from tripwheel.util.logic import BOOLEAN_LOGIC
from tripwheel.util.proposition import (
    FluentInterpretation,
    LogicalContext,
    Predicate,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-26T18:50:03+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


MAX_COORDINATION_CYCLES = 12


class _MutableValue:
    def __init__(self, value: bool) -> None:
        self.value = value

    def read(self) -> bool:
        return self.value


@dataclasses.dataclass(frozen=True, slots=True)
class _ServiceNodeSource:
    service: Service
    node_id: PlanNodeID

    def read(self) -> bool:
        return self.service.current_node_id() == self.node_id


@dataclasses.dataclass(slots=True)
class _ChangeInputWhenIdle:
    source: _MutableValue

    def __call__(self, _idle_interval: float) -> None:
        self.source.value = True


class _StopAtServiceNode:
    def __init__(self, service: Service, node_id: PlanNodeID) -> None:
        self.service = service
        self.node_id = node_id
        self.checks = 0

    def requested(self) -> bool:
        self.checks += 1
        reached = self.service.current_node_id() == self.node_id
        return reached or self.checks >= MAX_COORDINATION_CYCLES


def test_runner_advances_dependent_services_after_external_change() -> None:
    source_id = ServiceID("foo")
    dependent_id = ServiceID("bar")
    source_initial_id = PlanNodeID("baz")
    source_final_id = PlanNodeID("qux")
    dependent_initial_id = PlanNodeID("quux")
    dependent_final_id = PlanNodeID("corge")
    source_action = PlanAction("grault")
    dependent_action = PlanAction("garply")
    source_predicate = Predicate("ExternalReady")
    source_proposition = source_predicate(source_id)
    dependent_predicate = Predicate("ServiceAtNode")
    dependent_proposition = dependent_predicate(source_id, source_final_id)
    source_arc = PlanArc(
        source_initial_id,
        source_final_id,
        source_action,
        trigger=PlanTrigger(source_proposition, TriggerMode.LEVEL),
    )
    dependent_arc = PlanArc(
        dependent_initial_id,
        dependent_final_id,
        dependent_action,
        trigger=PlanTrigger(dependent_proposition, TriggerMode.LEVEL),
    )
    source_plan = Plan(
        nodes=(PlanNode(source_initial_id), PlanNode(source_final_id)),
        arcs=(source_arc,),
        initial=source_initial_id,
    )
    dependent_plan = Plan(
        nodes=(PlanNode(dependent_initial_id), PlanNode(dependent_final_id)),
        arcs=(dependent_arc,),
        initial=dependent_initial_id,
    )
    source_definition = ServiceDefinition(source_id, source_plan)
    dependent_definition = ServiceDefinition(dependent_id, dependent_plan)
    readiness = _MutableValue(False)
    polled_inputs = {source_proposition: readiness.read}
    source_context = LogicalContext(
        BOOLEAN_LOGIC, FluentInterpretation(polled_inputs)
    )
    coordinator = Coordinator(scheduler=FIFOScheduler)
    source_driver = coordinator.add_driver()
    dependent_driver = coordinator.add_driver()
    source = coordinator.add_service(
        source_definition,
        source_context,
        driver=source_driver,
        input_keys=(source_proposition,),
    )
    source_reference = (source_driver, PlanExecutionID(source_id.value))
    service_state = _ServiceNodeSource(source, source_final_id)
    dependent_context = LogicalContext(
        BOOLEAN_LOGIC,
        FluentInterpretation({dependent_proposition: service_state.read}),
    )
    dependent = coordinator.add_service(
        dependent_definition,
        dependent_context,
        driver=dependent_driver,
        input_keys=(source_reference,),
    )
    poller = InputPoller(polled_inputs)
    stop = _StopAtServiceNode(dependent, dependent_final_id)
    simulated_idle_change = _ChangeInputWhenIdle(readiness)
    runner = CoordinatorRunner(
        coordinator, poller.poll, wait=simulated_idle_change
    )

    runner.run(stop.requested, idle_interval=0.01)

    assert dependent.current_node_id() == dependent_final_id
