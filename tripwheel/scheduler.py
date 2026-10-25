#!/usr/bin/env python3
# tripwheel/scheduler.py

"""Pending execution selection for coordinator-managed scheduling."""

import collections

from tripwheel.driver import (
    ExecutionOperationError,
    ObservationSubscription,
    TransitionCompleted,
)
from tripwheel.references import CoordinatorKey, DriverHandle

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-25T01:50:01+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class FIFOScheduler:
    """Select pending executions fairly, admitting observed continuations."""

    _pending: collections.deque[CoordinatorKey]
    _pending_set: set[CoordinatorKey]
    _subscriptions: dict[DriverHandle, ObservationSubscription]

    def __init__(self) -> None:
        self._pending = collections.deque()
        self._pending_set = set()
        self._subscriptions = {}

    def pending(self) -> tuple[CoordinatorKey, ...]:
        self._collect_observations()
        return tuple(self._pending)

    def _watch_driver(
        self, handle: DriverHandle, subscription: ObservationSubscription
    ) -> None:
        self._subscriptions[handle] = subscription

    def _admit(self, reference: CoordinatorKey) -> None:
        if reference not in self._pending_set:
            self._pending.append(reference)
            self._pending_set.add(reference)

    def _next_pending(self) -> CoordinatorKey | None:
        self._collect_observations()
        if not self._pending:
            return None
        reference = self._pending.popleft()
        self._pending_set.remove(reference)
        return reference

    def _collect_observations(self) -> None:
        for handle, subscription in self._subscriptions.items():
            outcomes = {}
            for observation in subscription.drain():
                if isinstance(observation, TransitionCompleted):
                    outcomes[observation.execution_id] = True
                elif isinstance(observation, ExecutionOperationError):
                    outcomes[observation.execution_id] = False
            for execution_id, succeeded in outcomes.items():
                reference = (handle, execution_id)
                if succeeded:
                    self._admit(reference)
                elif reference in self._pending_set:
                    self._pending.remove(reference)
                    self._pending_set.remove(reference)
