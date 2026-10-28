#!/usr/bin/env python3
# tripwheel/service.py

"""Application-facing service definitions and controls."""

import collections.abc
import dataclasses
import typing

from tripwheel.driver import InputKey, PlanExecutionID, SerialDriver
from tripwheel.effect import PlanEffect
from tripwheel.exceptions import TripwheelBaseException
from tripwheel.plan import Plan, PlanAction, PlanArc, PlanNodeID, PlanNodeLabel
from tripwheel.util.immutable_mapping import ImmutableMapping
from tripwheel.util.proposition import LogicalContext
from tripwheel.util.symbol import Symbol

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-27T03:24:36+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class ServiceControlNotExposedError(TripwheelBaseException):
    """Requested action is not exposed by a service."""


@dataclasses.dataclass(frozen=True, slots=True)
class ServiceID(Symbol):
    pass


@dataclasses.dataclass(frozen=True, slots=True)
class ServiceStateLabel(Symbol):
    pass


@dataclasses.dataclass(frozen=True, slots=True)
class ServiceDefinition:
    id: ServiceID
    plan: Plan
    controls: tuple[PlanAction, ...] = ()
    state_labels: collections.abc.Mapping[PlanNodeID, ServiceStateLabel] = (
        dataclasses.field(default_factory=ImmutableMapping)
    )
    group_state_labels: collections.abc.Mapping[
        PlanNodeLabel, ServiceStateLabel
    ] = dataclasses.field(default_factory=ImmutableMapping)

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "state_labels", ImmutableMapping(self.state_labels)
        )
        object.__setattr__(
            self,
            "group_state_labels",
            ImmutableMapping(self.group_state_labels),
        )


class Service:
    _definition: ServiceDefinition
    _driver: SerialDriver
    _execution_id: PlanExecutionID

    def __init__[TVAL](
        self,
        definition: ServiceDefinition,
        driver: SerialDriver,
        execution_id: PlanExecutionID,
        context: LogicalContext[TVAL] | None = None,
        apply_effect: typing.Callable[[PlanEffect], None] | None = None,
        input_keys: collections.abc.Iterable[InputKey] = (),
        *,
        track_applicability: bool = False,
    ) -> None:
        driver.create_execution(
            execution_id,
            definition.plan,
            context,
            apply_effect,
            input_keys=input_keys,
            track_applicability=track_applicability,
        )
        self._definition = definition
        self._driver = driver
        self._execution_id = execution_id

    @property
    def id(self) -> ServiceID:
        return self._definition.id

    def current_node_id(self) -> PlanNodeID:
        return self._driver.current_node_id(self._execution_id)

    def is_terminal(self) -> bool:
        return self._driver.is_terminal(self._execution_id)

    def state_labels(self) -> tuple[ServiceStateLabel, ...]:
        node_id = self.current_node_id()
        labels = []
        if (label := self._definition.state_labels.get(node_id)) is not None:
            labels.append(label)
        plan = self._definition.plan
        for group in (*plan.node_groups, plan.terminal_group):
            if node_id not in group.node_ids:
                continue
            label = self._definition.group_state_labels.get(group.label)
            if label is not None and label not in labels:
                labels.append(label)
        return tuple(labels)

    def applicable_controls(self) -> tuple[PlanAction, ...]:
        applicable = []
        for action in self._definition.controls:
            if self._driver.applicable_arcs(self._execution_id, action):
                applicable.append(action)
        return tuple(applicable)

    def request_control(self, action: PlanAction) -> PlanArc | None:
        if action not in self._definition.controls:
            raise ServiceControlNotExposedError(action)
        return self._driver.request_action(self._execution_id, action)
