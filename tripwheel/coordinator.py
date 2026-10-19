#!/usr/bin/env python3
# tripwheel/coordinator.py

"""Registration of plans and services across coordination drivers."""

import collections.abc
import typing

from tripwheel.driver import (
    NotificationResult,
    PlanExecutionID,
    SerialDriver,
)
from tripwheel.effect import PlanEffect
from tripwheel.plan import Plan
from tripwheel.service import Service, ServiceDefinition
from tripwheel.util.proposition import LogicalContext

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-19T17:21:35+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


type CoordinatorKey = tuple[SerialDriver, PlanExecutionID]


class Coordinator:
    """Register plan executions and services under one management scope."""

    _default_driver: SerialDriver | None
    _registrations: dict[CoordinatorKey, Service | None]

    def __init__(self, driver: SerialDriver | None = None) -> None:
        self._default_driver = driver
        self._registrations = {}

    @property
    def default_driver(self) -> SerialDriver:
        if self._default_driver is None:
            self._default_driver = SerialDriver()
        return self._default_driver

    def add_plan[TVAL](
        self,
        plan: Plan,
        context: LogicalContext[TVAL] | None = None,
        *,
        execution_id: PlanExecutionID,
        driver: SerialDriver | None = None,
        apply_effect: typing.Callable[[PlanEffect], None] | None = None,
        change_keys: collections.abc.Iterable[collections.abc.Hashable] = (),
    ) -> CoordinatorKey:
        selected_driver = driver
        if selected_driver is None:
            selected_driver = self.default_driver
        selected_driver.create_execution(
            execution_id, plan, context, apply_effect, change_keys
        )
        reference = (selected_driver, execution_id)
        self._registrations[reference] = None
        return reference

    def add_service[TVAL](
        self,
        definition: ServiceDefinition,
        context: LogicalContext[TVAL] | None = None,
        *,
        execution_id: PlanExecutionID | None = None,
        driver: SerialDriver | None = None,
        apply_effect: typing.Callable[[PlanEffect], None] | None = None,
        change_keys: collections.abc.Iterable[collections.abc.Hashable] = (),
    ) -> Service:
        selected_driver = driver
        if selected_driver is None:
            selected_driver = self.default_driver
        selected_id = execution_id
        if selected_id is None:
            selected_id = PlanExecutionID(definition.id.value)
        service = Service(
            definition,
            selected_driver,
            selected_id,
            context,
            apply_effect,
            change_keys,
        )
        self._registrations[selected_driver, selected_id] = service
        return service

    def notify_change(
        self,
        changes: (
            collections.abc.Iterable[collections.abc.Hashable] | None
        ) = None,
        *,
        raise_on_failure: bool = True,
    ) -> NotificationResult[CoordinatorKey]:
        keys = None
        if changes is not None:
            keys = tuple(changes)
        observed = []
        failures = []
        notified_drivers = set()
        for driver, _execution_id in self._registrations:
            if driver in notified_drivers:
                continue
            notified_drivers.add(driver)
            driver_result = driver.notify_change(keys, raise_on_failure=False)
            failures.extend(driver_result.failures)
            for progressed_id, arc in driver_result.transitions:
                observed.append(((driver, progressed_id), arc))
        result = NotificationResult(tuple(observed), tuple(failures))
        if raise_on_failure:
            result.raise_for_failures()
        return result

    def references(self) -> tuple[CoordinatorKey, ...]:
        return tuple(self._registrations)

    def services(self) -> tuple[Service, ...]:
        services = []
        for service in self._registrations.values():
            if service is not None:
                services.append(service)
        return tuple(services)
