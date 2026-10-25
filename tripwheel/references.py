#!/usr/bin/env python3
# tripwheel/references.py

import dataclasses

from tripwheel.driver import PlanExecutionID
from tripwheel.util.symbol import Symbol

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-25T01:48:21+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


type CoordinatorKey = tuple[DriverHandle, PlanExecutionID]


@dataclasses.dataclass(frozen=True, slots=True)
class CoordinatorID(Symbol):
    pass


@dataclasses.dataclass(frozen=True, slots=True)
class DriverID(Symbol):
    pass


@dataclasses.dataclass(frozen=True, slots=True)
class DriverHandle:
    coordinator_id: CoordinatorID
    driver_id: DriverID
