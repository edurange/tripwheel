#!/usr/bin/env python3
# tests/unit/test_input_poller.py

"""Tests for changed-input detection using sampled values."""

from tripwheel.runner import InputPoller
from tripwheel.util.proposition import Predicate

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-26T18:23:43+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class _MutableValue:
    def __init__(self, value: bool) -> None:
        self.value = value

    def read(self) -> bool:
        return self.value


def test_input_poller_reports_changes_after_initial_sample() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    source = _MutableValue(False)
    poller = InputPoller({proposition: source.read})

    assert poller.poll() == ()
    source.value = True
    assert poller.poll() == (proposition,)
    assert poller.poll() == ()
