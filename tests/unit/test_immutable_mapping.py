#!/usr/bin/env python3
# tests/unit/test_immutable_mapping.py

"""Tests for immutable mapping construction and lookup."""

import collections.abc

import pytest

from tripwheel.util.immutable_mapping import ImmutableMapping

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-17T17:55:48+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


def test_empty_immutable_mapping() -> None:
    immutable = ImmutableMapping()

    assert len(immutable) == 0


def test_immutable_mapping_accepts_dict_comprehension() -> None:
    immutable = ImmutableMapping({value: value * value for value in range(3)})

    assert dict(immutable) == {0: 0, 1: 1, 2: 4}


def test_immutable_mapping_accepts_generator_expression() -> None:
    immutable = ImmutableMapping((value, value * value) for value in range(3))

    assert dict(immutable) == {0: 0, 1: 1, 2: 4}


def test_immutable_mapping_accepts_pair_iterable() -> None:
    assignments = [("foo", 1), ("bar", 2), ("foo", 3)]
    immutable = ImmutableMapping(assignments)

    assert dict(immutable) == {"foo": 3, "bar": 2}


def test_immutable_mapping_copies_input_mapping() -> None:
    assignments = {"foo": 1}
    immutable = ImmutableMapping(assignments)
    assignments["foo"] = 2
    assignments["bar"] = 3

    assert dict(immutable) == {"foo": 1}


def test_immutable_mapping_provides_mapping_operations() -> None:
    immutable = ImmutableMapping({"foo": 1, "bar": 2})

    assert isinstance(immutable, collections.abc.Mapping)
    assert len(immutable) == 2
    assert set(immutable) == {"foo", "bar"}
    assert immutable["foo"] == 1
    assert immutable.get("bar") == 2
    assert "foo" in immutable
    with pytest.raises(KeyError):
        immutable["missing"]


def test_immutable_mapping_rejects_assignment() -> None:
    immutable = ImmutableMapping({"foo": 1})

    with pytest.raises(TypeError):
        immutable["foo"] = 2


def test_immutable_mapping_supports_unhashable_values() -> None:
    values = [1, 2]
    immutable = ImmutableMapping({"foo": values})

    assert immutable["foo"] is values
