#!/usr/bin/env python3
# tripwheel/process.py

"""Local process-backed execution."""

import dataclasses
import subprocess

from tripwheel.effect import PlanEffect
from tripwheel.exceptions import TripwheelBaseException
from tripwheel.execution import Execution, ExecutionAtom
from tripwheel.realization import (
    AcquireRealization,
    OperateRealization,
    ReleaseRealization,
    RealizationAlreadyBoundError,
    RealizationID,
    RealizationNotBoundError,
    RealizationRegistry,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-17T15:31:37+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class UnsupportedProcessExecutionAtomError(TripwheelBaseException):
    """A process acquirer was given an unsupported execution atom."""


class UnsupportedProcessEffectError(TripwheelBaseException):
    """A process effect handler was given an unsupported effect."""


class UnsupportedProcessOperationError(TripwheelBaseException):
    """A process effect handler was given an unsupported operation."""


class UnsupportedProcessExecutionError(TripwheelBaseException):
    """A targeted realization does not contain a process execution."""


@dataclasses.dataclass(frozen=True, slots=True)
class ProcessExecutionAtom(ExecutionAtom):
    command: tuple[str, ...]


@dataclasses.dataclass(frozen=True, slots=True)
class ProcessTerminationRequest(ExecutionAtom):
    pass


@dataclasses.dataclass(frozen=True, slots=True)
class ProcessTermination(ExecutionAtom):
    timeout: float | None


class ProcessAcquirer:
    """Create and register local process executions."""

    _registry: RealizationRegistry

    def __init__(self, registry: RealizationRegistry) -> None:
        self._registry = registry

    def acquire(self, request: AcquireRealization) -> None:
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


class ProcessEffectHandler:
    """Apply process acquisition and control effects through one interface."""

    _registry: RealizationRegistry
    _acquirer: ProcessAcquirer

    def __init__(self, registry: RealizationRegistry) -> None:
        self._registry = registry
        self._acquirer = ProcessAcquirer(registry)

    def apply(self, effect: PlanEffect) -> None:
        if isinstance(effect, AcquireRealization):
            self._acquirer.acquire(effect)
        elif isinstance(effect, OperateRealization):
            self._operate(effect)
        elif isinstance(effect, ReleaseRealization):
            self._registry.release(effect.id)
        else:
            raise UnsupportedProcessEffectError(effect)

    def _operate(self, effect: OperateRealization) -> None:
        if not isinstance(
            effect.operation, (ProcessTermination, ProcessTerminationRequest)
        ):
            raise UnsupportedProcessOperationError(effect.operation)
        if (execution := self._registry.lookup(effect.id)) is None:
            raise RealizationNotBoundError(effect.id)
        if not isinstance(execution, ProcessExecution):
            raise UnsupportedProcessExecutionError(effect.id)
        if execution.is_running():
            execution.terminate()
        if isinstance(effect.operation, ProcessTermination):
            execution.wait(timeout=effect.operation.timeout)


class ProcessExecution(Execution):
    """Runtime execution backed by a local process."""

    _process: subprocess.Popen[bytes]

    def __init__(self, atom: ProcessExecutionAtom) -> None:
        self._process = subprocess.Popen(atom.command)

    def is_running(self) -> bool:
        return self.poll_return_code() is None

    def poll_return_code(self) -> int | None:
        return self._process.poll()

    def wait(self, timeout: float | None = None) -> int:
        return self._process.wait(timeout=timeout)

    def terminate(self) -> None:
        self._process.terminate()

    def kill(self) -> None:
        self._process.kill()


@dataclasses.dataclass(frozen=True, slots=True)
class ProcessReturnCodeSource:
    """Poll a registered process execution by realization identity."""

    _registry: RealizationRegistry
    _realization_id: RealizationID

    def poll_return_code(self) -> int | None:
        if (execution := self._registry.lookup(self._realization_id)) is None:
            raise RealizationNotBoundError(self._realization_id)
        if not isinstance(execution, ProcessExecution):
            raise UnsupportedProcessExecutionError(self._realization_id)
        return execution.poll_return_code()
