#!/usr/bin/env python3
# tripwheel/process.py

"""Local process-backed execution."""

import dataclasses
import subprocess

from tripwheel.exceptions import TripwheelBaseException
from tripwheel.execution import Execution, ExecutionAtom
from tripwheel.realization import (
    RealizationAlreadyBoundError,
    RealizationRegistry,
    RealizationRequest,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-15T18:49:13+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class UnsupportedProcessExecutionAtomError(TripwheelBaseException):
    """A process acquirer was given an unsupported execution atom."""


@dataclasses.dataclass(frozen=True, slots=True)
class ProcessExecutionAtom(ExecutionAtom):
    command: tuple[str, ...]


class ProcessAcquirer:
    """Create and register local process executions."""

    _registry: RealizationRegistry

    def __init__(self, registry: RealizationRegistry) -> None:
        self._registry = registry

    def acquire(self, request: RealizationRequest) -> None:
        if not isinstance(request.atom, ProcessExecutionAtom):
            raise UnsupportedProcessExecutionAtomError(request.atom)
        if self._registry.lookup(request.id) is not None:
            raise RealizationAlreadyBoundError(request.id)

        execution = ProcessExecution(request.atom)
        try:
            self._registry.bind(request.id, execution)
        except Exception:
            if execution.is_running():
                execution.kill()
            execution.wait(timeout=5)
            raise


class ProcessExecution(Execution):
    """Runtime execution backed by a local process."""

    _process: subprocess.Popen[bytes]

    def __init__(self, atom: ProcessExecutionAtom) -> None:
        self._process = subprocess.Popen(atom.command)

    def is_running(self) -> bool:
        return self._process.poll() is None

    def wait(self, timeout: float | None = None) -> int:
        return self._process.wait(timeout=timeout)

    def terminate(self) -> None:
        self._process.terminate()

    def kill(self) -> None:
        self._process.kill()
