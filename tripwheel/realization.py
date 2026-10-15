#!/usr/bin/env python3
# tripwheel/realization.py

"""Identity and ownership of realized executions."""

import dataclasses

from tripwheel.effect import PlanEffect
from tripwheel.exceptions import TripwheelBaseException
from tripwheel.execution import Execution, ExecutionAtom
from tripwheel.util.symbol import Symbol

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-15T22:59:11+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


@dataclasses.dataclass(frozen=True, slots=True)
class RealizationID(Symbol):
    pass


@dataclasses.dataclass(frozen=True, slots=True)
class AcquireRealization(PlanEffect):
    id: RealizationID
    atom: ExecutionAtom


@dataclasses.dataclass(frozen=True, slots=True)
class OperateRealization(PlanEffect):
    id: RealizationID
    operation: ExecutionAtom


@dataclasses.dataclass(frozen=True, slots=True)
class ReleaseRealization(PlanEffect):
    id: RealizationID


class RealizationAlreadyBoundError(TripwheelBaseException):
    """A realization identity already has an execution bound to it."""


class RealizationNotBoundError(TripwheelBaseException):
    """No execution is bound to a realization identity."""


class RealizationRegistry:
    """Retain live execution objects by stable identity."""

    _bindings: dict[RealizationID, Execution]

    def __init__(self) -> None:
        self._bindings = {}

    def bind(
        self, realization_id: RealizationID, execution: Execution
    ) -> None:
        if realization_id in self._bindings:
            raise RealizationAlreadyBoundError(realization_id)
        self._bindings[realization_id] = execution

    def lookup(self, realization_id: RealizationID) -> Execution | None:
        return self._bindings.get(realization_id)

    def release(self, realization_id: RealizationID) -> Execution:
        if realization_id not in self._bindings:
            raise RealizationNotBoundError(realization_id)
        return self._bindings.pop(realization_id)
