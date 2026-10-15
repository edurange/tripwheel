#!/usr/bin/env python3
# tests/integration/test_process.py

"""Integration tests for local process execution."""

import pathlib
import sys

import pytest

from tripwheel.effect import PlanEffectApplicationError
from tripwheel.execution import Execution, ExecutionAtom
from tripwheel.plan import Plan, PlanAction, PlanArc, PlanNode, PlanNodeID
from tripwheel.process import (
    ProcessAcquirer,
    ProcessEffectHandler,
    ProcessExecution,
    ProcessExecutionAtom,
    ProcessTermination,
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
from tripwheel.util.proposition import (
    BOOLEAN_LOGIC,
    EMPTY_VALUATION,
    LogicalContext,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-15T23:19:41+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


# Run child programs with the same Python interpreter as these tests
PYTHON_EXECUTABLE_PATH = sys.executable


class _RejectingRegistry(RealizationRegistry):
    def __init__(self) -> None:
        super().__init__()
        self.attempted_execution: Execution | None = None

    def bind(
        self, realization_id: RealizationID, execution: Execution
    ) -> None:
        self.attempted_execution = execution
        raise RealizationAlreadyBoundError(realization_id)


class _UnsupportedProcessOperation(ExecutionAtom):
    pass


class _NonProcessExecution(Execution):
    pass


@pytest.mark.parametrize("exit_code", (0, 7))
def test_process_execution_reports_exit_status(exit_code: int) -> None:
    atom = ProcessExecutionAtom(
        (PYTHON_EXECUTABLE_PATH, "-c", f"raise SystemExit({exit_code})")
    )
    execution = ProcessExecution(atom)

    try:
        assert execution.wait(timeout=5) == exit_code
        assert not execution.is_running()
    finally:
        if execution.is_running():
            execution.kill()
            execution.wait(timeout=5)


def test_process_launch_failure_raises(tmp_path: pathlib.Path) -> None:
    atom = ProcessExecutionAtom((str(tmp_path / "absent-program"),))

    with pytest.raises(FileNotFoundError):
        ProcessExecution(atom)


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
    execution = PlanExecution(
        plan, LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION), acquirer.acquire
    )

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


def test_process_acquirer_rejects_duplicate_identity_before_launch(
    tmp_path: pathlib.Path,
) -> None:
    registry = RealizationRegistry()
    realization_id = RealizationID("foo")
    existing = ProcessExecution(
        ProcessExecutionAtom((PYTHON_EXECUTABLE_PATH, "-c", "pass"))
    )
    registry.bind(realization_id, existing)
    acquirer = ProcessAcquirer(registry)
    request = AcquireRealization(
        realization_id,
        ProcessExecutionAtom((str(tmp_path / "absent-program"),)),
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
    execution = PlanExecution(
        plan, LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION), handler.apply
    )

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
    execution = PlanExecution(
        plan, LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION), handler.apply
    )

    with pytest.raises(PlanEffectApplicationError) as caught:
        execution.apply_action(arc.action)
    assert isinstance(caught.value.__cause__, RealizationNotBoundError)
    assert execution.current_node_id == initial_node_id


def test_process_effect_handler_rejects_unsupported_operation() -> None:
    registry = RealizationRegistry()
    handler = ProcessEffectHandler(registry)
    effect = OperateRealization(
        RealizationID("foo"), _UnsupportedProcessOperation()
    )

    with pytest.raises(UnsupportedProcessOperationError):
        handler.apply(effect)


def test_process_effect_handler_rejects_nonprocess_realization() -> None:
    registry = RealizationRegistry()
    realization_id = RealizationID("foo")
    registered = _NonProcessExecution()
    registry.bind(realization_id, registered)
    handler = ProcessEffectHandler(registry)
    effect = OperateRealization(realization_id, ProcessTermination(timeout=5))

    with pytest.raises(UnsupportedProcessExecutionError):
        handler.apply(effect)


def test_process_effect_handler_accepts_already_exited_process() -> None:
    realization_id = RealizationID("foo")
    registry = RealizationRegistry()
    managed = ProcessExecution(
        ProcessExecutionAtom((PYTHON_EXECUTABLE_PATH, "-c", "pass"))
    )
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
    execution = PlanExecution(
        plan, LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION), handler.apply
    )

    assert execution.apply_action(arc.action) == arc
    assert execution.current_node_id == destination_node_id
    assert registry.lookup(realization_id) is None


def test_process_effect_handler_rejects_unbound_release() -> None:
    registry = RealizationRegistry()
    handler = ProcessEffectHandler(registry)
    effect = ReleaseRealization(RealizationID("foo"))

    with pytest.raises(RealizationNotBoundError):
        handler.apply(effect)
