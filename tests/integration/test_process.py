#!/usr/bin/env python3
# tests/integration/test_process.py

"""Integration tests for local process execution."""

import pathlib
import sys

import pytest

from tripwheel.process import ProcessExecution, ProcessExecutionAtom
from tripwheel.realization import RealizationID, RealizationRegistry

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-15T16:44:38+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


# Run child programs with the same Python interpreter as these tests
THIS_PYTHON = sys.executable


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
