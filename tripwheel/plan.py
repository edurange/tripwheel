#!/usr/bin/env python3
# tripwheel/plan.py

"""Structural representation of execution plans."""

import dataclasses
import enum
import typing

from tripwheel.execution import ExecutionAtom
from tripwheel.util.proposition import Proposition
from tripwheel.util.symbol import Symbol

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-08-16T16:02:43+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


@dataclasses.dataclass(frozen=True, slots=True)
class Plan:
    nodes: tuple["PlanNode", ...]
    arcs: tuple["PlanArc", ...]
    initial: "PlanNodeID"
    terminal_node_ids: tuple["PlanNodeID", ...] = ()
    node_groups: tuple["PlanNodeGroup", ...] = ()
    arc_groups: tuple["PlanArcGroup", ...] = ()

    @property
    def terminal_group(self) -> "PlanNodeGroup":
        return PlanNodeGroup(TERMINAL, self.terminal_node_ids)


@dataclasses.dataclass(frozen=True, slots=True)
class PlanNodeID(Symbol):
    pass


@dataclasses.dataclass(frozen=True, slots=True)
class PlanAction(Symbol):
    pass


@dataclasses.dataclass(frozen=True, slots=True)
class PlanNodeLabel(Symbol):
    pass


TERMINAL: typing.Final = PlanNodeLabel("terminal")


@dataclasses.dataclass(frozen=True, slots=True)
class PlanArcLabel(Symbol):
    pass


@dataclasses.dataclass(frozen=True, slots=True)
class PlanNode:
    id: PlanNodeID


class TriggerMode(enum.Enum):
    LEVEL = enum.auto()
    POLLED_EDGE = enum.auto()


@dataclasses.dataclass(frozen=True, slots=True)
class PlanTrigger:
    condition: Proposition
    mode: TriggerMode = TriggerMode.LEVEL


@dataclasses.dataclass(frozen=True, slots=True)
class PlanArc:
    source: PlanNodeID
    destination: PlanNodeID
    action: PlanAction
    trigger: PlanTrigger | None = None
    guard: Proposition | None = None
    execution_atom: ExecutionAtom | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class PlanNodeGroup:
    label: PlanNodeLabel
    node_ids: tuple[PlanNodeID, ...]


@dataclasses.dataclass(frozen=True, slots=True)
class PlanArcGroup:
    label: PlanArcLabel
    arcs: tuple[PlanArc, ...]
