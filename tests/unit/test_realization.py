#!/usr/bin/env python3
# tripwheel/tests/unit/test_realization.py

"""Unit tests for realization ownership."""

import pytest

from tripwheel.execution import Execution
from tripwheel.realization import (
    RealizationAlreadyBoundError,
    RealizationID,
    RealizationNotBoundError,
    RealizationRegistry,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-15T15:31:28+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class _StubExecution(Execution):
    pass


def test_bind_lookup_and_release_preserve_execution_identity() -> None:
    registry = RealizationRegistry()
    realization_id = RealizationID("foo")
    execution = _StubExecution()

    registry.bind(realization_id, execution)
    assert registry.lookup(realization_id) is execution
    assert registry.release(realization_id) is execution
    assert registry.lookup(realization_id) is None


def test_duplicate_binding_does_not_replace_execution() -> None:
    registry = RealizationRegistry()
    realization_id = RealizationID("foo")
    first_execution = _StubExecution()
    registry.bind(realization_id, first_execution)

    with pytest.raises(RealizationAlreadyBoundError):
        registry.bind(realization_id, _StubExecution())
    assert registry.lookup(realization_id) is first_execution


def test_release_rejects_unknown_identity() -> None:
    registry = RealizationRegistry()

    with pytest.raises(RealizationNotBoundError):
        registry.release(RealizationID("foo"))
