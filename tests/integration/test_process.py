#!/usr/bin/env python3
# tests/integration/test_process.py

"""Integration tests for local process execution."""

import pathlib
import sys

import pytest

from tripwheel.execution import Execution
from tripwheel.plan import Plan, PlanAction, PlanArc, PlanNode, PlanNodeID
from tripwheel.process import (
    ProcessAcquirer,
    ProcessExecution,
    ProcessExecutionAtom,
)
from tripwheel.realization import (
    RealizationAlreadyBoundError,
    RealizationID,
    RealizationRegistry,
    RealizationRequest,
)
from tripwheel.runtime import PlanExecution
from tripwheel.util.proposition import (
    BOOLEAN_LOGIC,
    EMPTY_VALUATION,
    LogicalContext,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-15T18:56:07+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


# Run child programs with the same Python interpreter as these tests
THIS_PYTHON = sys.executable


class _RejectingRegistry(RealizationRegistry):
    def __init__(self) -> None:
        super().__init__()
        self.attempted_execution: Execution | None = None

    def bind(
        self, realization_id: RealizationID, execution: Execution
    ) -> None:
        self.attempted_execution = execution
        raise RealizationAlreadyBoundError(realization_id)


@pytest.mark.parametrize("exit_code", (0, 7))
def test_process_execution_reports_exit_status(exit_code: int) -> None:
    atom = ProcessExecutionAtom(
        (THIS_PYTHON, "-c", f"raise SystemExit({exit_code})")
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
    atom = ProcessExecutionAtom(
        (THIS_PYTHON, "-c", "import threading; threading.Event().wait()")
    )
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
    request = RealizationRequest(
        RealizationID("baz"),
        ProcessExecutionAtom(
            (THIS_PYTHON, "-c", "import threading; threading.Event().wait()")
        ),
    )
    arc = PlanArc(
        initial_node_id,
        destination_node_id,
        PlanAction("qux"),
        realization_request=request,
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
        ProcessExecutionAtom((THIS_PYTHON, "-c", "pass"))
    )
    registry.bind(realization_id, existing)
    acquirer = ProcessAcquirer(registry)
    request = RealizationRequest(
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
    request = RealizationRequest(
        RealizationID("foo"),
        ProcessExecutionAtom(
            (THIS_PYTHON, "-c", "import threading; threading.Event().wait()")
        ),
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
