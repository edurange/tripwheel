#!/usr/bin/env python3
# tests/integration/test_process.py

"""Integration tests for local process execution."""

import dataclasses
import pathlib
import signal
import sys

import pytest

from tripwheel.coordinator import Coordinator
from tripwheel.driver import PlanExecutionID, SerialDriver, TransitionCompleted
from tripwheel.effect import PlanEffectApplicationError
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
from tripwheel.process import (
    ProcessAcquirer,
    ProcessEffectHandler,
    ProcessExecution,
    ProcessExecutionAtom,
    ProcessReturnCodeSource,
    ProcessTermination,
    ProcessTerminationRequest,
    UnsupportedProcessExecutionError,
    UnsupportedProcessOperationError,
)
from tripwheel.realization import (
    AcquireRealization,
    OperateRealization,
    ReleaseRealization,
    RealizationAlreadyBoundError,
    RealizationID,
    RealizationNotBoundError,
    RealizationRegistry,
)
from tripwheel.runtime import PlanExecution
from tripwheel.scheduler import FIFOScheduler
from tripwheel.service import Service, ServiceDefinition, ServiceID
from tripwheel.util.logic import BOOLEAN_LOGIC
from tripwheel.util.proposition import (
    AtomicProposition,
    FluentInterpretation,
    LogicalContext,
    Predicate,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-26T15:12:04+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


# Run child programs with the same Python interpreter as these tests
PYTHON_EXECUTABLE_PATH = sys.executable


class _NonProcessExecution(Execution):
    pass


@dataclasses.dataclass(frozen=True, slots=True)
class _NonzeroProcessExitSource:
    source: ProcessReturnCodeSource

    def has_nonzero_exit_code(self) -> bool:
        return self.source.poll_return_code() not in (None, 0)


class _ProcessExecutionRejectingWait(ProcessExecution):

    def __init__(self) -> None:
        self.termination_requested = False

    def is_running(self) -> bool:
        return True

    def terminate(self) -> None:
        self.termination_requested = True

    def wait(self, timeout: float | None = None) -> int:
        raise AssertionError("unexpected process wait")


class _RejectingRegistry(RealizationRegistry):

    def __init__(self) -> None:
        super().__init__()
        self.attempted_execution: Execution | None = None

    def bind(
        self, realization_id: RealizationID, execution: Execution
    ) -> None:
        self.attempted_execution = execution
        raise RealizationAlreadyBoundError(realization_id)


@dataclasses.dataclass(frozen=True, slots=True)
class _ShutdownOutcomeSource:
    source: ProcessReturnCodeSource
    acceptable_code: int

    def is_acceptable(self) -> bool:
        return self.source.poll_return_code() == self.acceptable_code

    def is_unacceptable(self) -> bool:
        return_code = self.source.poll_return_code()
        return return_code is not None and return_code != self.acceptable_code


@dataclasses.dataclass(frozen=True, slots=True)
class _ShutdownPlan:
    definition: ServiceDefinition
    stopped_arc: PlanArc
    failed_arc: PlanArc


class _UnsupportedProcessOperation(ExecutionAtom):
    pass


def _shutdown_plan(
    command: tuple[str, ...],
    realization_id: RealizationID,
    acceptable_proposition: AtomicProposition,
    unacceptable_proposition: AtomicProposition,
) -> _ShutdownPlan:
    waiting_id = PlanNodeID("waiting")
    running_id = PlanNodeID("running")
    stopping_id = PlanNodeID("stopping")
    stopped_id = PlanNodeID("stopped")
    failed_id = PlanNodeID("failed")
    start_action = PlanAction("start")
    anticipate_action = PlanAction("anticipate-shutdown")
    start_arc = PlanArc(
        waiting_id,
        running_id,
        start_action,
        effect=AcquireRealization(
            realization_id, ProcessExecutionAtom(command)
        ),
    )
    anticipate_arc = PlanArc(running_id, stopping_id, anticipate_action)
    stopped_arc = PlanArc(
        stopping_id,
        stopped_id,
        PlanAction("complete-shutdown"),
        trigger=PlanTrigger(acceptable_proposition),
    )
    failed_arc = PlanArc(
        stopping_id,
        failed_id,
        PlanAction("fail-shutdown"),
        trigger=PlanTrigger(unacceptable_proposition),
    )
    plan = Plan(
        nodes=(
            PlanNode(waiting_id),
            PlanNode(running_id),
            PlanNode(stopping_id),
            PlanNode(stopped_id),
            PlanNode(failed_id),
        ),
        arcs=(start_arc, anticipate_arc, stopped_arc, failed_arc),
        initial=waiting_id,
    )
    definition = ServiceDefinition(
        ServiceID("service"), plan, controls=(start_action, anticipate_action)
    )
    return _ShutdownPlan(definition, stopped_arc, failed_arc)


def test_driver_can_continue_after_requesting_process_termination() -> None:
    command = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        "import threading; threading.Event().wait()",
    )
    realization_id = RealizationID("child")
    registry = RealizationRegistry()
    handler = ProcessEffectHandler(registry)

    manager_initial_id = PlanNodeID("initial")
    manager_running_id = PlanNodeID("running")
    manager_stopping_id = PlanNodeID("stopping")
    start_action = PlanAction("start")
    stop_action = PlanAction("stop")
    acquisition_arc = PlanArc(
        manager_initial_id,
        manager_running_id,
        start_action,
        effect=AcquireRealization(
            realization_id, ProcessExecutionAtom(command)
        ),
    )
    termination_effect = OperateRealization(
        realization_id, ProcessTerminationRequest()
    )
    termination_arc = PlanArc(
        manager_running_id,
        manager_stopping_id,
        stop_action,
        effect=termination_effect,
    )
    manager_plan = Plan(
        nodes=(
            PlanNode(manager_initial_id),
            PlanNode(manager_running_id),
            PlanNode(manager_stopping_id),
        ),
        arcs=(acquisition_arc, termination_arc),
        initial=manager_initial_id,
    )

    exit_predicate = Predicate("ExitedNonzero")
    exit_proposition = exit_predicate(realization_id)
    exit_source = _NonzeroProcessExitSource(
        ProcessReturnCodeSource(registry, realization_id)
    )
    interpretation = FluentInterpretation(
        {exit_proposition: exit_source.has_nonzero_exit_code}
    )
    observer_initial_id = PlanNodeID("waiting")
    observer_final_id = PlanNodeID("observed")
    observation_arc = PlanArc(
        observer_initial_id,
        observer_final_id,
        PlanAction("observe"),
        trigger=PlanTrigger(exit_proposition),
    )
    observer_plan = Plan(
        nodes=(PlanNode(observer_initial_id), PlanNode(observer_final_id)),
        arcs=(observation_arc,),
        initial=observer_initial_id,
    )

    manager_id = PlanExecutionID("manager")
    observer_id = PlanExecutionID("observer")
    driver = SerialDriver()
    driver.create_execution(
        manager_id,
        manager_plan,
        apply_effect=handler.apply,
    )
    driver.create_execution(
        observer_id,
        observer_plan,
        LogicalContext(BOOLEAN_LOGIC, interpretation),
    )

    try:
        applied_arc = driver.request_action(manager_id, start_action)
        assert applied_arc == acquisition_arc
        managed = registry.lookup(realization_id)
        assert isinstance(managed, ProcessExecution)
        applied_arc = driver.request_action(manager_id, stop_action)
        assert applied_arc == termination_arc
        assert driver.current_node_id(manager_id) == manager_stopping_id
        assert registry.lookup(realization_id) is managed
        assert managed.wait(timeout=5) != 0
        assert driver.poll_triggers().successes == (
            TransitionCompleted(observer_id, observation_arc),
        )
        assert driver.current_node_id(manager_id) == manager_stopping_id
        assert driver.current_node_id(observer_id) == observer_final_id
    finally:
        managed = registry.lookup(realization_id)
        if isinstance(managed, ProcessExecution):
            if managed.is_running():
                managed.kill()
            managed.wait(timeout=5)
            registry.release(realization_id)


def test_independent_plans_observe_registered_process_outcome() -> None:
    manager_initial_id = PlanNodeID("manager-initial")
    manager_active_id = PlanNodeID("manager-active")
    manager_released_id = PlanNodeID("manager-released")
    observer_waiting_id = PlanNodeID("observer-waiting")
    observer_observed_id = PlanNodeID("observer-observed")
    realization_id = RealizationID("child-process")

    acquisition_action = PlanAction("acquire")
    release_action = PlanAction("release")
    atom = ProcessExecutionAtom(
        (PYTHON_EXECUTABLE_PATH, "-c", "raise SystemExit(7)")
    )
    acquisition_arc = PlanArc(
        manager_initial_id,
        manager_active_id,
        acquisition_action,
        effect=AcquireRealization(realization_id, atom),
    )
    release_arc = PlanArc(
        manager_active_id,
        manager_released_id,
        release_action,
        effect=ReleaseRealization(realization_id),
    )
    manager_plan = Plan(
        nodes=(
            PlanNode(manager_initial_id),
            PlanNode(manager_active_id),
            PlanNode(manager_released_id),
        ),
        arcs=(acquisition_arc, release_arc),
        initial=manager_initial_id,
    )

    predicate = Predicate("ExitedNonzero")
    proposition = predicate(realization_id)
    observation_arc = PlanArc(
        observer_waiting_id,
        observer_observed_id,
        PlanAction("observe"),
        trigger=PlanTrigger(proposition, TriggerMode.LEVEL),
    )
    observer_plan = Plan(
        nodes=(PlanNode(observer_waiting_id), PlanNode(observer_observed_id)),
        arcs=(observation_arc,),
        initial=observer_waiting_id,
    )

    registry = RealizationRegistry()
    handler = ProcessEffectHandler(registry)
    driver = SerialDriver()
    manager_id = PlanExecutionID("manager")
    observer_id = PlanExecutionID("observer")
    driver.create_execution(
        manager_id, manager_plan, apply_effect=handler.apply
    )
    return_code_source = ProcessReturnCodeSource(registry, realization_id)
    source = _NonzeroProcessExitSource(return_code_source)
    interpretation = FluentInterpretation(
        {proposition: source.has_nonzero_exit_code}
    )
    driver.create_execution(
        observer_id,
        observer_plan,
        LogicalContext(BOOLEAN_LOGIC, interpretation),
    )

    try:
        applied_arc = driver.request_action(manager_id, acquisition_action)
        assert applied_arc == acquisition_arc
        assert driver.current_node_id(manager_id) == manager_active_id
        assert driver.current_node_id(observer_id) == observer_waiting_id

        managed = registry.lookup(realization_id)
        assert isinstance(managed, ProcessExecution)
        assert managed.wait(timeout=5) == 7
        observed_transitions = driver.poll_triggers().successes
        assert observed_transitions == (
            TransitionCompleted(observer_id, observation_arc),
        )
        assert driver.current_node_id(observer_id) == observer_observed_id
        assert driver.current_node_id(manager_id) == manager_active_id

        applied_arc = driver.request_action(manager_id, release_action)
        assert applied_arc == release_arc
        assert driver.current_node_id(manager_id) == manager_released_id
        assert registry.lookup(realization_id) is None
        assert driver.current_node_id(observer_id) == observer_observed_id
    finally:
        managed = registry.lookup(realization_id)
        if isinstance(managed, ProcessExecution):
            if managed.is_running():
                managed.kill()
            managed.wait(timeout=5)
            registry.release(realization_id)


@pytest.mark.parametrize("exit_code, should_advance", ((0, False), (7, True)))
def test_observed_process_failure_controls_plan_transition(
    exit_code: int, should_advance: bool
) -> None:
    initial_node_id = PlanNodeID("foo")
    failure_node_id = PlanNodeID("bar")
    predicate = Predicate("Baz")
    proposition = predicate("qux")
    trigger = PlanTrigger(proposition, TriggerMode.LEVEL)
    action = PlanAction("quux")
    arc = PlanArc(initial_node_id, failure_node_id, action, trigger=trigger)
    initial_node = PlanNode(initial_node_id)
    failure_node = PlanNode(failure_node_id)
    plan = Plan(
        nodes=(initial_node, failure_node),
        arcs=(arc,),
        initial=initial_node_id,
    )
    execution_strings = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        f"raise SystemExit({exit_code})",
    )
    atom = ProcessExecutionAtom(execution_strings)
    managed = ProcessExecution(atom)
    registry = RealizationRegistry()
    realization_id = RealizationID("corge")
    registry.bind(realization_id, managed)
    return_code_source = ProcessReturnCodeSource(registry, realization_id)
    source = _NonzeroProcessExitSource(return_code_source)
    interpretation = FluentInterpretation(
        {proposition: source.has_nonzero_exit_code}
    )
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    execution = PlanExecution(plan, context)

    try:
        assert managed.wait(timeout=5) == exit_code
        selected_arc = execution.apply_triggered_action()
        if should_advance:
            expected_arc = arc
            expected_node_id = failure_node_id
        else:
            expected_arc = None
            expected_node_id = initial_node_id
        assert selected_arc == expected_arc
        assert execution.current_node_id == expected_node_id
    finally:
        if managed.is_running():
            managed.kill()
        managed.wait(timeout=5)
        registry.release(realization_id)


def test_process_acquirer_cleans_up_if_registry_rejects_binding() -> None:
    registry = _RejectingRegistry()
    acquirer = ProcessAcquirer(registry)
    execution_strings = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        "import threading; threading.Event().wait()",
    )
    request = AcquireRealization(
        RealizationID("foo"), ProcessExecutionAtom(execution_strings)
    )

    try:
        with pytest.raises(RealizationAlreadyBoundError):
            acquirer.acquire(request)
        assert isinstance(registry.attempted_execution, ProcessExecution)
        assert not registry.attempted_execution.is_running()
        assert registry.lookup(request.id) is None
    finally:
        managed = registry.attempted_execution
        if isinstance(managed, ProcessExecution):
            if managed.is_running():
                managed.kill()
            managed.wait(timeout=5)


def test_process_acquirer_rejects_duplicate_identity_before_launch(
    tmp_path: pathlib.Path,
) -> None:
    registry = RealizationRegistry()
    realization_id = RealizationID("foo")
    python_execution_strings = (PYTHON_EXECUTABLE_PATH, "-c", "pass")
    existing = ProcessExecution(ProcessExecutionAtom(python_execution_strings))
    registry.bind(realization_id, existing)
    acquirer = ProcessAcquirer(registry)
    absent_executable_execution_strings = (str(tmp_path / "absent-program"),)
    request = AcquireRealization(
        realization_id,
        ProcessExecutionAtom(absent_executable_execution_strings),
    )

    try:
        with pytest.raises(RealizationAlreadyBoundError):
            acquirer.acquire(request)
        assert registry.lookup(realization_id) is existing
    finally:
        if existing.is_running():
            existing.kill()
        existing.wait(timeout=5)
        registry.release(realization_id)


def test_process_acquirer_retains_process_across_plan_transition() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    execution_strings = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        "import threading; threading.Event().wait()",
    )
    request = AcquireRealization(
        RealizationID("baz"), ProcessExecutionAtom(execution_strings)
    )
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("qux"),
        effect=request,
    )
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    registry = RealizationRegistry()
    acquirer = ProcessAcquirer(registry)
    execution = PlanExecution(plan, apply_effect=acquirer.acquire)

    try:
        assert execution.apply_action(arc.action) == arc
        assert execution.current_node_id == destination_node_id
        managed = registry.lookup(request.id)
        assert isinstance(managed, ProcessExecution)
        assert managed.is_running()
    finally:
        managed = registry.lookup(request.id)
        if isinstance(managed, ProcessExecution):
            if managed.is_running():
                managed.kill()
            managed.wait(timeout=5)
            registry.release(request.id)


def test_process_effect_handler_accepts_already_exited_process() -> None:
    realization_id = RealizationID("foo")
    registry = RealizationRegistry()
    execution_strings = (PYTHON_EXECUTABLE_PATH, "-c", "pass")
    managed = ProcessExecution(ProcessExecutionAtom(execution_strings))
    registry.bind(realization_id, managed)
    handler = ProcessEffectHandler(registry)
    effect = OperateRealization(realization_id, ProcessTermination(timeout=5))

    try:
        assert managed.wait(timeout=5) == 0
        handler.apply(effect)
    finally:
        if managed.is_running():
            managed.kill()
        managed.wait(timeout=5)
        registry.release(realization_id)


def test_process_effect_handler_rejects_nonprocess_realization() -> None:
    registry = RealizationRegistry()
    realization_id = RealizationID("foo")
    registered = _NonProcessExecution()
    registry.bind(realization_id, registered)
    handler = ProcessEffectHandler(registry)
    effect = OperateRealization(realization_id, ProcessTermination(timeout=5))

    with pytest.raises(UnsupportedProcessExecutionError):
        handler.apply(effect)


def test_process_effect_handler_rejects_unbound_release() -> None:
    registry = RealizationRegistry()
    handler = ProcessEffectHandler(registry)
    effect = ReleaseRealization(RealizationID("foo"))

    with pytest.raises(RealizationNotBoundError):
        handler.apply(effect)


def test_process_effect_handler_rejects_unsupported_operation() -> None:
    registry = RealizationRegistry()
    handler = ProcessEffectHandler(registry)
    effect = OperateRealization(
        RealizationID("foo"), _UnsupportedProcessOperation()
    )

    with pytest.raises(UnsupportedProcessOperationError):
        handler.apply(effect)


def test_process_effect_handler_release_does_not_stop_process() -> None:
    execution_strings = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        "import threading; threading.Event().wait()",
    )

    atom = ProcessExecutionAtom(execution_strings)
    managed = ProcessExecution(atom)
    registry = RealizationRegistry()
    realization_id = RealizationID("foo")
    registry.bind(realization_id, managed)
    handler = ProcessEffectHandler(registry)

    try:
        handler.apply(ReleaseRealization(realization_id))
        assert registry.lookup(realization_id) is None
        assert managed.is_running()
    finally:
        if managed.is_running():
            managed.kill()
        managed.wait(timeout=5)


def test_process_effect_handler_stops_process_on_later_transition() -> None:
    initial_node_id = PlanNodeID("foo")
    active_node_id = PlanNodeID("bar")
    stopped_node_id = PlanNodeID("baz")
    realization_id = RealizationID("qux")
    acquisition_action = PlanAction("quux")
    termination_action = PlanAction("corge")
    execution_strings = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        "import threading; threading.Event().wait()",
    )
    acquisition_atom = ProcessExecutionAtom(execution_strings)
    acquisition_effect = AcquireRealization(realization_id, acquisition_atom)
    acquire_arc = PlanArc(
        initial_node_id,
        active_node_id,
        acquisition_action,
        effect=acquisition_effect,
    )
    termination_effect = OperateRealization(
        realization_id, ProcessTermination(timeout=5)
    )
    terminate_arc = PlanArc(
        active_node_id,
        stopped_node_id,
        termination_action,
        effect=termination_effect,
    )
    plan = Plan(
        nodes=(
            PlanNode(initial_node_id),
            PlanNode(active_node_id),
            PlanNode(stopped_node_id),
        ),
        arcs=(acquire_arc, terminate_arc),
        initial=initial_node_id,
    )
    registry = RealizationRegistry()
    handler = ProcessEffectHandler(registry)
    execution = PlanExecution(plan, apply_effect=handler.apply)

    try:
        assert execution.apply_action(acquisition_action) == acquire_arc
        assert execution.current_node_id == active_node_id
        managed = registry.lookup(realization_id)
        assert isinstance(managed, ProcessExecution)
        assert managed.is_running()

        assert execution.apply_action(termination_action) == terminate_arc
        assert execution.current_node_id == stopped_node_id
        assert not managed.is_running()
        assert registry.lookup(realization_id) is managed
    finally:
        managed = registry.lookup(realization_id)
        if isinstance(managed, ProcessExecution):
            if managed.is_running():
                managed.kill()
            managed.wait(timeout=5)
            registry.release(realization_id)


def test_process_execution_poll_return_code_is_none_while_running() -> None:
    execution_strings = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        "import threading; threading.Event().wait()",
    )
    atom = ProcessExecutionAtom(execution_strings)
    execution = ProcessExecution(atom)

    try:
        assert execution.poll_return_code() is None
    finally:
        if execution.is_running():
            execution.kill()
        execution.wait(timeout=5)


@pytest.mark.parametrize("exit_code", (0, 7))
def test_process_execution_reports_exit_status(exit_code: int) -> None:
    atom = ProcessExecutionAtom(
        (PYTHON_EXECUTABLE_PATH, "-c", f"raise SystemExit({exit_code})")
    )
    execution = ProcessExecution(atom)

    try:
        assert execution.wait(timeout=5) == exit_code
        assert execution.poll_return_code() == exit_code
        assert not execution.is_running()
    finally:
        if execution.is_running():
            execution.kill()
            execution.wait(timeout=5)


def test_process_launch_failure_raises(tmp_path: pathlib.Path) -> None:
    atom = ProcessExecutionAtom((str(tmp_path / "absent-program"),))

    with pytest.raises(FileNotFoundError):
        ProcessExecution(atom)


@pytest.mark.parametrize("exit_code", (0, 7))
def test_process_return_code_source_polls_exited_process(
    exit_code: int,
) -> None:
    execution_strings = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        f"raise SystemExit({exit_code})",
    )
    atom = ProcessExecutionAtom(execution_strings)
    managed = ProcessExecution(atom)
    registry = RealizationRegistry()
    realization_id = RealizationID("foo")
    registry.bind(realization_id, managed)
    source = ProcessReturnCodeSource(registry, realization_id)

    try:
        assert managed.wait(timeout=5) == exit_code
        assert source.poll_return_code() == exit_code
    finally:
        if managed.is_running():
            managed.kill()
        managed.wait(timeout=5)
        registry.release(realization_id)


def test_process_return_code_source_polls_running_process() -> None:
    execution_strings = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        "import threading; threading.Event().wait()",
    )
    atom = ProcessExecutionAtom(execution_strings)
    managed = ProcessExecution(atom)
    registry = RealizationRegistry()
    realization_id = RealizationID("foo")
    registry.bind(realization_id, managed)
    source = ProcessReturnCodeSource(registry, realization_id)

    try:
        assert source.poll_return_code() is None
    finally:
        if managed.is_running():
            managed.kill()
        managed.wait(timeout=5)
        registry.release(realization_id)


def test_process_return_code_source_rejects_nonprocess_realization() -> None:
    registry = RealizationRegistry()
    realization_id = RealizationID("foo")
    registry.bind(realization_id, _NonProcessExecution())
    source = ProcessReturnCodeSource(registry, realization_id)

    with pytest.raises(UnsupportedProcessExecutionError):
        source.poll_return_code()


def test_process_return_code_source_rejects_unbound_realization() -> None:
    registry = RealizationRegistry()
    realization_id = RealizationID("foo")
    source = ProcessReturnCodeSource(registry, realization_id)

    with pytest.raises(RealizationNotBoundError):
        source.poll_return_code()


def test_process_termination_request_does_not_wait() -> None:
    realization_id = RealizationID("foo")
    registry = RealizationRegistry()
    execution = _ProcessExecutionRejectingWait()
    registry.bind(realization_id, execution)
    handler = ProcessEffectHandler(registry)
    effect = OperateRealization(realization_id, ProcessTerminationRequest())

    handler.apply(effect)

    assert execution.termination_requested
    assert registry.lookup(realization_id) is execution


def test_registry_release_preserves_process_until_explicit_shutdown() -> None:
    execution_strings = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        "import threading; threading.Event().wait()",
    )
    atom = ProcessExecutionAtom(execution_strings)
    execution = ProcessExecution(atom)
    registry = RealizationRegistry()
    realization_id = RealizationID("foo")

    try:
        registry.bind(realization_id, execution)
        assert registry.lookup(realization_id) is execution
        assert execution.is_running()

        assert registry.release(realization_id) is execution
        assert registry.lookup(realization_id) is None
        assert execution.is_running()

        execution.terminate()
        execution.wait(timeout=5)
        assert not execution.is_running()
    finally:
        if execution.is_running():
            execution.kill()
            execution.wait(timeout=5)


def test_release_realization_effect_advances_plan() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    realization_id = RealizationID("baz")
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("qux"),
        effect=ReleaseRealization(realization_id),
    )
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    registry = RealizationRegistry()
    registry.bind(realization_id, _NonProcessExecution())
    handler = ProcessEffectHandler(registry)
    execution = PlanExecution(plan, apply_effect=handler.apply)

    assert execution.apply_action(arc.action) == arc
    assert execution.current_node_id == destination_node_id
    assert registry.lookup(realization_id) is None


def test_scheduler_accepts_polled_process_exit_notification() -> None:
    realization_id = RealizationID("foo")
    exited_nonzero = Predicate("ExitedNonzero")
    realization_exited_nonzero = exited_nonzero(realization_id)
    initial_id = PlanNodeID("bar")
    final_id = PlanNodeID("baz")
    action = PlanAction("qux")
    arc = PlanArc(
        initial_id,
        final_id,
        action,
        trigger=PlanTrigger(realization_exited_nonzero, TriggerMode.LEVEL),
    )
    plan = Plan(
        nodes=(PlanNode(initial_id), PlanNode(final_id)),
        arcs=(arc,),
        initial=initial_id,
    )
    registry = RealizationRegistry()
    command = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        "import threading; threading.Event().wait()",
    )
    managed = ProcessExecution(ProcessExecutionAtom(command))
    registry.bind(realization_id, managed)
    return_code_source = ProcessReturnCodeSource(registry, realization_id)
    source = _NonzeroProcessExitSource(return_code_source)
    interpretation = FluentInterpretation(
        {realization_exited_nonzero: source.has_nonzero_exit_code}
    )
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    coordinator = Coordinator(scheduler=FIFOScheduler)
    plan_reference = coordinator.add_plan(
        plan,
        context,
        execution_id=PlanExecutionID("corge"),
        input_keys=(realization_exited_nonzero,),
    )

    try:
        coordinator.run_scheduled_turn()
        assert coordinator.scheduled_pending() == ()
        previous_return_code = return_code_source.poll_return_code()
        assert previous_return_code is None

        managed.terminate()
        managed.wait(timeout=5)
        observed_return_code = return_code_source.poll_return_code()
        if observed_return_code != previous_return_code:
            coordinator.schedule_inputs_changed(realization_exited_nonzero)

        assert coordinator.scheduled_pending() == (plan_reference,)
        turn = coordinator.run_scheduled_turn()
        assert turn.successes == (TransitionCompleted(plan_reference, arc),)
    finally:
        if managed.is_running():
            managed.kill()
        managed.wait(timeout=5)
        registry.release(realization_id)


def test_service_accepts_expected_shutdown_exit() -> None:
    command = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        "import threading; threading.Event().wait()",
    )
    realization_id = RealizationID("child")
    acceptable_predicate = Predicate("AcceptableShutdownExit")
    unacceptable_predicate = Predicate("UnacceptableShutdownExit")
    acceptable_proposition = acceptable_predicate(realization_id)
    unacceptable_proposition = unacceptable_predicate(realization_id)
    shutdown_plan = _shutdown_plan(
        command,
        realization_id,
        acceptable_proposition,
        unacceptable_proposition,
    )
    registry = RealizationRegistry()
    handler = ProcessEffectHandler(registry)
    source = _ShutdownOutcomeSource(
        ProcessReturnCodeSource(registry, realization_id), -signal.SIGTERM
    )
    interpretation = FluentInterpretation(
        {
            acceptable_proposition: source.is_acceptable,
            unacceptable_proposition: source.is_unacceptable,
        }
    )
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    execution_id = PlanExecutionID("service")
    driver = SerialDriver()
    service = Service(
        shutdown_plan.definition,
        driver,
        execution_id,
        context,
        apply_effect=handler.apply,
        input_keys=(acceptable_proposition, unacceptable_proposition),
    )

    try:
        assert service.request_control(PlanAction("start")) is not None
        managed = registry.lookup(realization_id)
        assert isinstance(managed, ProcessExecution)
        assert managed.is_running()
        assert service.current_node_id() == PlanNodeID("running")
        applied_arc = service.request_control(
            PlanAction("anticipate-shutdown")
        )
        assert applied_arc is not None
        assert service.current_node_id() == PlanNodeID("stopping")
        observed_results = driver.notify_inputs_changed(
            acceptable_proposition, unacceptable_proposition
        )
        assert observed_results.successes == ()

        managed.terminate()
        assert managed.wait(timeout=5) == -signal.SIGTERM
        observed_results = driver.notify_inputs_changed(
            acceptable_proposition, unacceptable_proposition
        )
        assert observed_results.successes == (
            TransitionCompleted(execution_id, shutdown_plan.stopped_arc),
        )
        assert service.current_node_id() == PlanNodeID("stopped")
    finally:
        managed = registry.lookup(realization_id)
        if isinstance(managed, ProcessExecution):
            if managed.is_running():
                managed.kill()
            managed.wait(timeout=5)
            registry.release(realization_id)


def test_service_rejects_unacceptable_shutdown_exit() -> None:
    command = (
        PYTHON_EXECUTABLE_PATH,
        "-c",
        "import threading; threading.Event().wait()",
    )
    realization_id = RealizationID("child")
    acceptable_predicate = Predicate("AcceptableShutdownExit")
    unacceptable_predicate = Predicate("UnacceptableShutdownExit")
    acceptable_proposition = acceptable_predicate(realization_id)
    unacceptable_proposition = unacceptable_predicate(realization_id)
    shutdown_plan = _shutdown_plan(
        command,
        realization_id,
        acceptable_proposition,
        unacceptable_proposition,
    )
    registry = RealizationRegistry()
    handler = ProcessEffectHandler(registry)
    source = _ShutdownOutcomeSource(
        ProcessReturnCodeSource(registry, realization_id), -signal.SIGTERM
    )
    interpretation = FluentInterpretation(
        {
            acceptable_proposition: source.is_acceptable,
            unacceptable_proposition: source.is_unacceptable,
        }
    )
    context = LogicalContext(BOOLEAN_LOGIC, interpretation)
    execution_id = PlanExecutionID("service")
    driver = SerialDriver()
    service = Service(
        shutdown_plan.definition,
        driver,
        execution_id,
        context,
        apply_effect=handler.apply,
        input_keys=(acceptable_proposition, unacceptable_proposition),
    )

    try:
        assert service.request_control(PlanAction("start")) is not None
        managed = registry.lookup(realization_id)
        assert isinstance(managed, ProcessExecution)
        assert managed.is_running()
        assert service.current_node_id() == PlanNodeID("running")
        applied_arc = service.request_control(
            PlanAction("anticipate-shutdown")
        )
        assert applied_arc is not None
        assert service.current_node_id() == PlanNodeID("stopping")
        observed_results = driver.notify_inputs_changed(
            acceptable_proposition, unacceptable_proposition
        )
        assert observed_results.successes == ()

        managed.kill()
        assert managed.wait(timeout=5) == -signal.SIGKILL
        observed_results = driver.notify_inputs_changed(
            acceptable_proposition, unacceptable_proposition
        )
        assert observed_results.successes == (
            TransitionCompleted(execution_id, shutdown_plan.failed_arc),
        )
        assert service.current_node_id() == PlanNodeID("failed")
    finally:
        managed = registry.lookup(realization_id)
        if isinstance(managed, ProcessExecution):
            if managed.is_running():
                managed.kill()
            managed.wait(timeout=5)
            registry.release(realization_id)


def test_unbound_process_operation_preserves_plan_state() -> None:
    initial_node_id = PlanNodeID("foo")
    destination_node_id = PlanNodeID("bar")
    effect = OperateRealization(
        RealizationID("qux"), ProcessTermination(timeout=5)
    )
    arc = PlanArc(
        initial_node_id, destination_node_id, PlanAction("baz"), effect=effect
    )
    plan = Plan(
        nodes=(PlanNode(initial_node_id), PlanNode(destination_node_id)),
        arcs=(arc,),
        initial=initial_node_id,
    )
    registry = RealizationRegistry()
    handler = ProcessEffectHandler(registry)
    execution = PlanExecution(plan, apply_effect=handler.apply)

    with pytest.raises(PlanEffectApplicationError) as caught:
        execution.apply_action(arc.action)
    assert isinstance(caught.value.__cause__, RealizationNotBoundError)
    assert execution.current_node_id == initial_node_id
