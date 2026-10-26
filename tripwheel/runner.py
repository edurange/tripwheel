#!/usr/bin/env python3
# tripwheel/runner.py

"""Continuing scheduled coordination with externally supplied input changes."""

import collections.abc
import time

from tripwheel.coordinator import Coordinator
from tripwheel.driver import InputKey
from tripwheel.exceptions import TripwheelBaseException

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-26T17:34:51+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class RunnerConfigurationError(ValueError, TripwheelBaseException):
    """The runner requires a positive idle interval."""


class InputPoller:
    """Identify input keys whose stable sampled values have changed."""

    _sources: dict[InputKey, collections.abc.Callable[[], object]]
    _previous: dict[InputKey, object]

    def __init__(
        self,
        sources: collections.abc.Mapping[
            InputKey, collections.abc.Callable[[], object]
        ],
    ) -> None:
        self._sources = dict(sources)
        self._previous = {}

    def poll(self) -> tuple[InputKey, ...]:
        condition_samples = {
            key: condition_reader()
            for key, condition_reader in self._sources.items()
        }
        changed = tuple(
            key
            for key, condition in condition_samples.items()
            if key in self._previous and condition != self._previous[key]
        )
        self._previous = condition_samples
        return changed


class CoordinatorRunner:
    """Collect input changes and advance scheduled work until stopped."""

    _coordinator: Coordinator
    _collect_input_changes: collections.abc.Callable[
        [], collections.abc.Iterable[InputKey]
    ]
    _wait: collections.abc.Callable[[float], None]

    def __init__(
        self,
        coordinator: Coordinator,
        collect_input_changes: collections.abc.Callable[
            [], collections.abc.Iterable[InputKey]
        ],
        *,
        wait: collections.abc.Callable[[float], None] = time.sleep,
    ) -> None:
        self._coordinator = coordinator
        self._collect_input_changes = collect_input_changes
        self._wait = wait

    def run(
        self,
        stop_requested: collections.abc.Callable[[], bool],
        *,
        idle_interval: float,
        max_evaluations: int = 1,
    ) -> None:
        if idle_interval <= 0:
            raise RunnerConfigurationError(idle_interval)
        while not stop_requested():
            changed_inputs = tuple(self._collect_input_changes())
            if changed_inputs:
                self._coordinator.schedule_inputs_changed(*changed_inputs)
            turn = self._coordinator.run_scheduled_turn(
                max_evaluations=max_evaluations
            )
            if not turn.evaluated:
                self._wait(idle_interval)
