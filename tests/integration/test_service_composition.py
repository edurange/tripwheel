#!/usr/bin/env python3
# tests/integration/test_service_composition.py

"""Integration test for constructing independently supplied services."""

import dataclasses
import sys

from tripwheel.coordinator import Coordinator, DriverHandle, DriverID
from tripwheel.driver import PlanExecutionID, TransitionCompleted
from tripwheel.plan import (
    Plan,
    PlanAction,
    PlanArc,
    PlanNode,
    PlanNodeID,
    PlanTrigger,
)
from tripwheel.process import (
    ProcessEffectHandler,
    ProcessExecution,
    ProcessExecutionAtom,
)
from tripwheel.realization import (
    AcquireRealization,
    RealizationID,
    RealizationRegistry,
)
from tripwheel.scheduler import FIFOScheduler
from tripwheel.service import Service, ServiceDefinition, ServiceID
from tripwheel.util.logic import BOOLEAN_LOGIC
from tripwheel.util.proposition import (
    FluentInterpretation,
    LogicalContext,
    Predicate,
    Proposition,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-26T03:25:49+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


PYTHON_EXECUTABLE_PATH = sys.executable


@dataclasses.dataclass(frozen=True, slots=True)
class _ServiceNodeSource:
    service: Service
    node_id: PlanNodeID

    def read(self) -> bool:
        return self.service.current_node_id() == self.node_id


def _infrastructure_definition(service_id: ServiceID) -> ServiceDefinition:
    stopped_id = PlanNodeID("stopped")
    available_id = PlanNodeID("available")
    start_action = PlanAction("start")
    start_arc = PlanArc(stopped_id, available_id, start_action)
    plan = Plan(
        nodes=(PlanNode(stopped_id), PlanNode(available_id)),
        arcs=(start_arc,),
        initial=stopped_id,
    )
    return ServiceDefinition(service_id, plan, controls=(start_action,))


def _worker_definition(
    service_id: ServiceID,
    bus_endpoint: str,
    prerequisite: Proposition | None = None,
) -> ServiceDefinition:
    stopped_id = PlanNodeID("stopped")
    running_id = PlanNodeID("running")
    start_action = PlanAction("start")
    realization_id = RealizationID(service_id.value)
    command = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        "import threading; threading.Event().wait()",
        bus_endpoint,
    )
    acquisition = AcquireRealization(
        realization_id, ProcessExecutionAtom(command)
    )
    trigger = None
    if prerequisite is not None:
        trigger = PlanTrigger(prerequisite)
    start_arc = PlanArc(
        stopped_id,
        running_id,
        start_action,
        trigger=trigger,
        guard=prerequisite,
        effect=acquisition,
    )
    plan = Plan(
        nodes=(PlanNode(stopped_id), PlanNode(running_id)),
        arcs=(start_arc,),
        initial=stopped_id,
    )
    return ServiceDefinition(service_id, plan, controls=(start_action,))


def test_application_composes_required_and_selected_services() -> None:
    bus_endpoint = "endpoint-uri"
    installed_provider = "process-worker"
    providers = {"process-worker": _worker_definition}
    infrastructure_id = ServiceID("bus")
    worker_id = ServiceID("worker-one")
    infrastructure_definition = _infrastructure_definition(infrastructure_id)
    worker_provider = providers[installed_provider]
    worker_definition = worker_provider(worker_id, bus_endpoint)
    worker_realization_id = RealizationID(worker_id.value)
    worker_acquisition = worker_definition.plan.arcs[0].effect

    coordinator = Coordinator()
    registry = RealizationRegistry()
    handler = ProcessEffectHandler(registry)

    infrastructure = coordinator.add_service(infrastructure_definition)
    worker = coordinator.add_service(
        worker_definition,
        apply_effect=handler.apply,
    )

    assert coordinator.services() == (infrastructure, worker)
    assert isinstance(worker_acquisition, AcquireRealization)
    assert isinstance(worker_acquisition.atom, ProcessExecutionAtom)
    assert worker_acquisition.atom.command[-1] == bus_endpoint

    try:
        assert infrastructure.request_control(PlanAction("start")) is not None
        assert worker.request_control(PlanAction("start")) is not None
        assert isinstance(
            registry.lookup(worker_realization_id), ProcessExecution
        )
    finally:
        execution = registry.lookup(worker_realization_id)
        if isinstance(execution, ProcessExecution):
            if execution.is_running():
                execution.kill()
            execution.wait(timeout=5)
            registry.release(worker_realization_id)


def test_scheduler_propagates_service_transition_across_drivers() -> None:
    source_id = ServiceID("foo")
    source_initial_id = PlanNodeID("bar")
    source_final_id = PlanNodeID("baz")
    source_action = PlanAction("qux")
    source_arc = PlanArc(source_initial_id, source_final_id, source_action)
    source_plan = Plan(
        nodes=(PlanNode(source_initial_id), PlanNode(source_final_id)),
        arcs=(source_arc,),
        initial=source_initial_id,
    )
    source_definition = ServiceDefinition(
        source_id, source_plan, controls=(source_action,)
    )
    predicate = Predicate("Quux")
    proposition = predicate("corge")
    dependent_initial_id = PlanNodeID("grault")
    dependent_final_id = PlanNodeID("garply")
    dependent_arc = PlanArc(
        dependent_initial_id,
        dependent_final_id,
        PlanAction("waldo"),
        trigger=PlanTrigger(proposition),
    )
    dependent_plan = Plan(
        nodes=(PlanNode(dependent_initial_id), PlanNode(dependent_final_id)),
        arcs=(dependent_arc,),
        initial=dependent_initial_id,
    )
    coordinator = Coordinator(scheduler=FIFOScheduler)
    source_driver = coordinator.add_driver()
    dependent_driver = coordinator.add_driver()
    source = coordinator.add_service(source_definition, driver=source_driver)
    source_reference = (source_driver, PlanExecutionID(source_id.value))
    node_source = _ServiceNodeSource(source, source_final_id)
    interpretation = FluentInterpretation({proposition: node_source.read})
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    dependent_reference = coordinator.add_plan(
        dependent_plan,
        context,
        execution_id=PlanExecutionID("fred"),
        driver=dependent_driver,
        input_keys=(source_reference,),
    )
    coordinator.run_scheduled_turn(max_evaluations=2)

    assert coordinator.scheduled_pending() == ()

    source.request_control(source_action)
    assert dependent_reference in coordinator.scheduled_pending()
    turn = coordinator.run_scheduled_turn(max_evaluations=2)
    assert turn.successes == (
        TransitionCompleted(dependent_reference, dependent_arc),
    )


def test_service_readiness_conditions_worker_start() -> None:
    bus_endpoint = "endpoint-uri"
    infrastructure_id = ServiceID("bus")
    worker_id = ServiceID("worker-one")
    available_id = PlanNodeID("available")
    predicate = Predicate("ServiceAvailable")
    proposition = predicate(infrastructure_id)
    infrastructure_definition = _infrastructure_definition(infrastructure_id)
    worker_definition = _worker_definition(
        worker_id, bus_endpoint, proposition
    )
    worker_realization_id = RealizationID(worker_id.value)
    start_action = PlanAction("start")

    coordinator = Coordinator()
    registry = RealizationRegistry()
    handler = ProcessEffectHandler(registry)

    infrastructure = coordinator.add_service(infrastructure_definition)
    availability_source = _ServiceNodeSource(infrastructure, available_id)
    interpretation = FluentInterpretation(
        {proposition: availability_source.read}
    )
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    worker = coordinator.add_service(
        worker_definition,
        context,
        apply_effect=handler.apply,
        input_keys=(proposition,),
    )

    try:
        assert infrastructure.current_node_id() == PlanNodeID("stopped")
        assert worker.applicable_controls() == ()
        assert worker.request_control(start_action) is None
        assert worker.current_node_id() == PlanNodeID("stopped")
        assert registry.lookup(worker_realization_id) is None

        assert infrastructure.request_control(start_action) is not None
        assert infrastructure.current_node_id() == available_id
        assert worker.current_node_id() == PlanNodeID("stopped")
        assert registry.lookup(worker_realization_id) is None

        observed_results = coordinator.notify_inputs_changed(proposition)
        observed_transitions = observed_results.successes
        default_handle = DriverHandle(coordinator.id, DriverID("default"))
        worker_execution_id = PlanExecutionID(worker_id.value)
        worker_reference = (default_handle, worker_execution_id)
        worker_start_arc = worker_definition.plan.arcs[0]
        expected_transition = TransitionCompleted(
            worker_reference, worker_start_arc
        )

        assert observed_transitions == (expected_transition,)
        assert worker.current_node_id() == PlanNodeID("running")
        assert isinstance(
            registry.lookup(worker_realization_id), ProcessExecution
        )
    finally:
        execution = registry.lookup(worker_realization_id)
        if isinstance(execution, ProcessExecution):
            if execution.is_running():
                execution.kill()
            execution.wait(timeout=5)
            registry.release(worker_realization_id)
