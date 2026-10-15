#!/usr/bin/env python3
# tripwheel/process.py

"""Local process-backed execution."""

import dataclasses
import subprocess

from tripwheel.execution import Execution, ExecutionAtom

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-15T14:55:32+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


@dataclasses.dataclass(frozen=True, slots=True)
class ProcessExecutionAtom(ExecutionAtom):
    command: tuple[str, ...]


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
