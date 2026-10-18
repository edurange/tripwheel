#!/usr/bin/env python3
# tests/integration/test_service_composition.py

"""Integration test for constructing independently supplied services."""

import sys

from tripwheel.driver import PlanExecutionID, SerialDriver
from tripwheel.plan import Plan, PlanAction, PlanArc, PlanNode, PlanNodeID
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
from tripwheel.service import (
    Service,
    ServiceDefinition,
    ServiceID,
    ServiceStateLabel,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-18T18:50:23+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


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
    definition = ServiceDefinition(
        service_id,
        plan,
        controls=(start_action,),
        state_labels={available_id: ServiceStateLabel("available")},
    )
    return definition


def _worker_definition(
    service_id: ServiceID, bus_endpoint: str
) -> ServiceDefinition:
    stopped_id = PlanNodeID("stopped")
    running_id = PlanNodeID("running")
    start_action = PlanAction("start")
    realization_id = RealizationID(service_id.value)
    command = (
        sys.executable,
        "-c",
        "import threading; threading.Event().wait()",
        bus_endpoint,
    )
    acquisition = AcquireRealization(
        realization_id, ProcessExecutionAtom(command)
    )
    start_arc = PlanArc(
        stopped_id, running_id, start_action, effect=acquisition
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

    driver = SerialDriver()
    registry = RealizationRegistry()
    handler = ProcessEffectHandler(registry)
    infrastructure = Service(
        infrastructure_definition,
        driver,
        PlanExecutionID("infrastructure-execution"),
    )
    worker = Service(
        worker_definition,
        driver,
        PlanExecutionID("worker-execution"),
        apply_effect=handler.apply,
    )

    assert isinstance(worker_acquisition, AcquireRealization)
    assert isinstance(worker_acquisition.atom, ProcessExecutionAtom)
    assert worker_acquisition.atom.command[-1] == bus_endpoint

    try:
        assert infrastructure.request_control(PlanAction("start")) is not None
        assert infrastructure.state_labels() == (
            ServiceStateLabel("available"),
        )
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
