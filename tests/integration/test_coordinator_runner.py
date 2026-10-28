#!/usr/bin/env python3
# tests/integration/test_coordinator_runner.py

"""Integration tests for autonomous scheduling from stub input changes."""

import dataclasses

import pytest

from tripwheel.coordinator import Coordinator
from tripwheel.driver import PlanExecutionID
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
from tripwheel.runner import CoordinatorRunner, InputPoller
from tripwheel.scheduler import FIFOScheduler
from tripwheel.service import Service, ServiceDefinition, ServiceID
from tripwheel.util.logic import BOOLEAN_LOGIC
from tripwheel.util.proposition import (
    Conjunction,
    FluentInterpretation,
    LogicalContext,
    Predicate,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-27T15:08:09+00:00"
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


@dataclasses.dataclass(frozen=True, slots=True)
class _FinalCommunication(PlanEffect):
    pass


@dataclasses.dataclass(frozen=True, slots=True)
class _ForcedTerminationRequest(PlanEffect):
    pass


@dataclasses.dataclass(frozen=True, slots=True)
class _StopBus(PlanEffect):
    pass


class _BusStub:
    available: bool
    events: list[PlanEffect]

    def __init__(self) -> None:
        self.available = True
        self.events = []

    def apply(self, effect: PlanEffect) -> None:
        if isinstance(effect, _FinalCommunication) and not self.available:
            raise RuntimeError("bus is unavailable during final communication")
        if isinstance(effect, _StopBus):
            self.available = False
        self.events.append(effect)


class _TerminationRequestStub:
    requested: bool

    def __init__(self) -> None:
        self.requested = False

    def apply(self, effect: PlanEffect) -> None:
        if isinstance(effect, _ForcedTerminationRequest):
            self.requested = True


@dataclasses.dataclass(slots=True)
class _ChangeInputWhenIdle:
    source: _MutableValue

    def __call__(self, _idle_interval: float) -> None:
        self.source.value = True


@dataclasses.dataclass(slots=True)
class _SimulatedClock:
    elapsed: float = 0.0

    def monotonic(self) -> float:
        return self.elapsed

    def advance(self, duration: float) -> None:
        self.elapsed += duration


@dataclasses.dataclass(frozen=True, slots=True)
class _DeadlineSource:
    clock: _SimulatedClock
    deadline: float

    def reached(self) -> bool:
        return self.clock.monotonic() >= self.deadline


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


def test_runner_coordinates_shutdown_after_worker_completion() -> None:
    worker_id = ServiceID("worker")
    bus_id = ServiceID("bus")
    running_id = PlanNodeID("running")
    stopping_id = PlanNodeID("stopping")
    stopped_id = PlanNodeID("stopped")
    stop_action = PlanAction("stop")
    complete_action = PlanAction("complete")
    exited_predicate = Predicate("ProcessExited")
    stopped_predicate = Predicate("ServiceStopped")
    exited_proposition = exited_predicate(worker_id)
    stopped_proposition = stopped_predicate(worker_id)
    final_communication = _FinalCommunication()
    stop_bus = _StopBus()
    worker_stop_arc = PlanArc(
        running_id,
        stopping_id,
        stop_action,
        effect=final_communication,
    )
    worker_complete_arc = PlanArc(
        stopping_id,
        stopped_id,
        complete_action,
        trigger=PlanTrigger(exited_proposition),
    )
    worker_plan = Plan(
        nodes=(
            PlanNode(running_id),
            PlanNode(stopping_id),
            PlanNode(stopped_id),
        ),
        arcs=(worker_stop_arc, worker_complete_arc),
        initial=running_id,
    )
    bus_stop_arc = PlanArc(running_id, stopping_id, stop_action)
    bus_complete_arc = PlanArc(
        stopping_id,
        stopped_id,
        complete_action,
        trigger=PlanTrigger(stopped_proposition),
        effect=stop_bus,
    )
    bus_plan = Plan(
        nodes=(
            PlanNode(running_id),
            PlanNode(stopping_id),
            PlanNode(stopped_id),
        ),
        arcs=(bus_stop_arc, bus_complete_arc),
        initial=running_id,
    )
    worker_exit_observed = _MutableValue(False)
    polled_inputs = {exited_proposition: worker_exit_observed.read}
    worker_context = LogicalContext(
        BOOLEAN_LOGIC, FluentInterpretation(polled_inputs)
    )
    coordinator = Coordinator(scheduler=FIFOScheduler)
    worker_driver = coordinator.add_driver()
    bus_driver = coordinator.add_driver()
    bus_stub = _BusStub()
    worker = coordinator.add_service(
        ServiceDefinition(worker_id, worker_plan, controls=(stop_action,)),
        worker_context,
        driver=worker_driver,
        apply_effect=bus_stub.apply,
        input_keys=(exited_proposition,),
    )
    worker_reference = (worker_driver, PlanExecutionID(worker_id.value))
    worker_state_source = _ServiceNodeSource(worker, stopped_id)
    bus_context = LogicalContext(
        BOOLEAN_LOGIC,
        FluentInterpretation({stopped_proposition: worker_state_source.read}),
    )
    bus_service = coordinator.add_service(
        ServiceDefinition(bus_id, bus_plan, controls=(stop_action,)),
        bus_context,
        driver=bus_driver,
        apply_effect=bus_stub.apply,
        input_keys=(worker_reference,),
    )
    coordinator.run_scheduled_turn(max_evaluations=2)
    bus_service.request_control(stop_action)
    worker.request_control(stop_action)

    assert worker.current_node_id() == stopping_id
    assert bus_service.current_node_id() == stopping_id
    assert bus_stub.available

    poller = InputPoller(polled_inputs)
    simulated_worker_exit = _ChangeInputWhenIdle(worker_exit_observed)
    stop_condition = _StopAtServiceNode(bus_service, stopped_id)
    runner = CoordinatorRunner(
        coordinator, poller.poll, wait=simulated_worker_exit
    )
    runner.run(stop_condition.requested, idle_interval=0.01)

    assert worker.current_node_id() == stopped_id
    assert bus_service.current_node_id() == stopped_id
    assert bus_stub.events == [final_communication, stop_bus]


@pytest.mark.parametrize(
    "first_worker_id, last_worker_id",
    (
        (ServiceID("worker-one"), ServiceID("worker-two")),
        (ServiceID("worker-two"), ServiceID("worker-one")),
    ),
)
def test_coordinator_shutdown_waits_for_all_workers_to_be_terminal(
    first_worker_id: ServiceID, last_worker_id: ServiceID
) -> None:
    worker_one_id = ServiceID("worker-one")
    worker_two_id = ServiceID("worker-two")
    bus_id = ServiceID("bus")
    running_node_id = PlanNodeID("running")
    stopping_node_id = PlanNodeID("stopping")
    terminal_node_id = PlanNodeID("finished")
    stop_action = PlanAction("stop")
    complete_action = PlanAction("complete")
    terminal_predicate = Predicate("Terminal")
    worker_one_terminal_proposition = terminal_predicate(worker_one_id)
    worker_two_terminal_proposition = terminal_predicate(worker_two_id)
    stop_bus = _StopBus()
    worker_stop_arc = PlanArc(running_node_id, stopping_node_id, stop_action)
    worker_complete_arc = PlanArc(
        stopping_node_id, terminal_node_id, complete_action
    )
    worker_plan = Plan(
        nodes=(
            PlanNode(running_node_id),
            PlanNode(stopping_node_id),
            PlanNode(terminal_node_id),
        ),
        arcs=(worker_stop_arc, worker_complete_arc),
        initial=running_node_id,
        terminal_node_ids=(terminal_node_id,),
    )
    bus_stop_arc = PlanArc(running_node_id, stopping_node_id, stop_action)
    bus_complete_arc = PlanArc(
        stopping_node_id,
        terminal_node_id,
        complete_action,
        trigger=PlanTrigger(
            Conjunction(
                worker_one_terminal_proposition,
                worker_two_terminal_proposition,
            )
        ),
        effect=stop_bus,
    )
    bus_plan = Plan(
        nodes=(
            PlanNode(running_node_id),
            PlanNode(stopping_node_id),
            PlanNode(terminal_node_id),
        ),
        arcs=(bus_stop_arc, bus_complete_arc),
        initial=running_node_id,
        terminal_node_ids=(terminal_node_id,),
    )
    coordinator = Coordinator(scheduler=FIFOScheduler)
    driver = coordinator.add_driver()
    worker_controls = (stop_action, complete_action)
    worker_one = coordinator.add_service(
        ServiceDefinition(
            worker_one_id, worker_plan, controls=worker_controls
        ),
        driver=driver,
    )
    worker_two = coordinator.add_service(
        ServiceDefinition(
            worker_two_id, worker_plan, controls=worker_controls
        ),
        driver=driver,
    )
    worker_one_reference = (driver, PlanExecutionID(worker_one_id.value))
    worker_two_reference = (driver, PlanExecutionID(worker_two_id.value))
    interpretation = FluentInterpretation(
        {
            worker_one_terminal_proposition: worker_one.is_terminal,
            worker_two_terminal_proposition: worker_two.is_terminal,
        }
    )
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    bus_stub = _BusStub()
    bus_service = coordinator.add_service(
        ServiceDefinition(bus_id, bus_plan, controls=(stop_action,)),
        context,
        driver=driver,
        apply_effect=bus_stub.apply,
        input_keys=(worker_one_reference, worker_two_reference),
    )
    workers = {
        worker_one_id: worker_one,
        worker_two_id: worker_two,
    }
    first_to_finish = workers[first_worker_id]
    last_to_finish = workers[last_worker_id]
    coordinator.run_scheduled_turn(max_evaluations=3)
    bus_service.request_control(stop_action)
    worker_one.request_control(stop_action)
    worker_two.request_control(stop_action)

    first_to_finish.request_control(complete_action)
    coordinator.run_scheduled_turn(max_evaluations=8)

    assert first_to_finish.is_terminal()
    assert not last_to_finish.is_terminal()
    assert bus_stub.available

    last_to_finish.request_control(complete_action)
    coordinator.run_scheduled_turn(max_evaluations=8)

    assert bus_service.is_terminal()
    assert not bus_stub.available


def test_runner_shutdown_escalates_at_deadline_and_waits_for_exit() -> None:
    worker_id = ServiceID("worker")
    bus_id = ServiceID("bus")
    running_node_id = PlanNodeID("running")
    stopping_node_id = PlanNodeID("stopping")
    enforcing_node_id = PlanNodeID("enforcing")
    terminal_node_id = PlanNodeID("terminated")
    stop_action = PlanAction("stop")
    enforce_action = PlanAction("enforce")
    complete_action = PlanAction("complete")
    deadline_predicate = Predicate("DeadlineReached")
    exited_predicate = Predicate("WorkerExited")
    terminal_predicate = Predicate("Terminal")
    deadline_proposition = deadline_predicate(worker_id)
    exited_proposition = exited_predicate(worker_id)
    terminal_proposition = terminal_predicate(worker_id)
    forced_termination_request = _ForcedTerminationRequest()
    stop_bus = _StopBus()
    worker_stop_arc = PlanArc(running_node_id, stopping_node_id, stop_action)
    worker_enforce_arc = PlanArc(
        stopping_node_id,
        enforcing_node_id,
        enforce_action,
        trigger=PlanTrigger(deadline_proposition),
        effect=forced_termination_request,
    )
    worker_complete_arc = PlanArc(
        enforcing_node_id,
        terminal_node_id,
        complete_action,
        trigger=PlanTrigger(exited_proposition),
    )
    worker_plan = Plan(
        nodes=(
            PlanNode(running_node_id),
            PlanNode(stopping_node_id),
            PlanNode(enforcing_node_id),
            PlanNode(terminal_node_id),
        ),
        arcs=(worker_stop_arc, worker_enforce_arc, worker_complete_arc),
        initial=running_node_id,
        terminal_node_ids=(terminal_node_id,),
    )
    bus_stop_arc = PlanArc(running_node_id, stopping_node_id, stop_action)
    bus_complete_arc = PlanArc(
        stopping_node_id,
        terminal_node_id,
        complete_action,
        trigger=PlanTrigger(terminal_proposition),
        effect=stop_bus,
    )
    bus_plan = Plan(
        nodes=(
            PlanNode(running_node_id),
            PlanNode(stopping_node_id),
            PlanNode(terminal_node_id),
        ),
        arcs=(bus_stop_arc, bus_complete_arc),
        initial=running_node_id,
        terminal_node_ids=(terminal_node_id,),
    )
    clock = _SimulatedClock()
    deadline_source = _DeadlineSource(clock, deadline=3.0)
    worker_exit_observed = _MutableValue(False)
    polled_inputs = {
        deadline_proposition: deadline_source.reached,
        exited_proposition: worker_exit_observed.read,
    }
    worker_context = LogicalContext(
        BOOLEAN_LOGIC, FluentInterpretation(polled_inputs)
    )
    coordinator = Coordinator(scheduler=FIFOScheduler)
    driver = coordinator.add_driver()
    bus_stub = _BusStub()
    termination_request_stub = _TerminationRequestStub()
    worker = coordinator.add_service(
        ServiceDefinition(worker_id, worker_plan, controls=(stop_action,)),
        worker_context,
        driver=driver,
        apply_effect=termination_request_stub.apply,
        input_keys=(deadline_proposition, exited_proposition),
    )
    worker_reference = (driver, PlanExecutionID(worker_id.value))
    bus_context = LogicalContext(
        BOOLEAN_LOGIC,
        FluentInterpretation({terminal_proposition: worker.is_terminal}),
    )
    bus_service = coordinator.add_service(
        ServiceDefinition(bus_id, bus_plan, controls=(stop_action,)),
        bus_context,
        driver=driver,
        apply_effect=bus_stub.apply,
        input_keys=(worker_reference,),
    )
    poller = InputPoller(polled_inputs)
    runner = CoordinatorRunner(coordinator, poller.poll, wait=clock.advance)
    enforcement_stop = _StopAtServiceNode(worker, enforcing_node_id)
    bus_shutdown_stop = _StopAtServiceNode(bus_service, terminal_node_id)
    bus_service.request_control(stop_action)
    worker.request_control(stop_action)

    runner.run(enforcement_stop.requested, idle_interval=1.0)

    assert clock.monotonic() >= deadline_source.deadline
    assert worker.current_node_id() == enforcing_node_id
    assert not worker.is_terminal()
    assert termination_request_stub.requested
    assert bus_stub.available

    worker_exit_observed.value = True
    runner.run(bus_shutdown_stop.requested, idle_interval=1.0)

    assert worker.is_terminal()
    assert bus_service.is_terminal()
    assert bus_stub.events == [stop_bus]
