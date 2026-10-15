#!/usr/bin/env python3
# tripwheel/realization.py

"""Identity and ownership of realized executions."""

import dataclasses

from tripwheel.exceptions import TripwheelBaseException
from tripwheel.execution import Execution, ExecutionAtom
from tripwheel.util.symbol import Symbol

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-15T18:52:19+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


@dataclasses.dataclass(frozen=True, slots=True)
class RealizationID(Symbol):
    pass


@dataclasses.dataclass(frozen=True, slots=True)
class RealizationRequest:
    id: RealizationID
    atom: ExecutionAtom


class RealizationAcquisitionError(TripwheelBaseException):
    """A requested execution could not be acquired."""

    def __init__(self, request: RealizationRequest) -> None:
        self.request = request
        super().__init__(f"Failed to acquire realization {request.id}")


class RealizationCommitError(TripwheelBaseException):
    """Acquisition succeeded, but the plan transition could not commit."""

    def __init__(self, request: RealizationRequest) -> None:
        self.request = request
        super().__init__(f"Failed to commit transition for {request.id}")


class RealizationMechanismMissingError(TripwheelBaseException):
    """No mechanism was supplied for acquiring a realization."""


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
