#!/usr/bin/env python3
# tests/unit/test_proposition.py

"""Unit tests for proposition evaluation and interpretation."""

import pytest

from tripwheel.util.proposition import (
    BOOLEAN_LOGIC,
    EMPTY_VALUATION,
    Conjunction,
    ConstantProposition,
    Disjunction,
    FluentInterpretation,
    LogicalContext,
    Negation,
    Predicate,
    UnknownAtomicPropositionError,
    Valuation,
)

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-15T18:34:11+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class _MutableValue:
    def __init__(self, value: bool) -> None:
        self.value = value

    def read(self) -> bool:
        return self.value


def test_valuation_distinguishes_assigned_propositions() -> None:
    predicate = Predicate("Foo")
    first_proposition = predicate("bar")
    second_proposition = predicate("baz")
    valuation = Valuation(
        (first_proposition, True), (second_proposition, False)
    )
    context = LogicalContext(BOOLEAN_LOGIC, valuation)

    assert context.evaluate(first_proposition) is True
    assert context.evaluate(second_proposition) is False


def test_valuation_raises_for_unassigned_proposition() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)

    with pytest.raises(UnknownAtomicPropositionError):
        context.evaluate(proposition)


def test_constant_propositions_evaluate_without_assignments() -> None:
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)

    assert context.evaluate(ConstantProposition(True)) is True
    assert context.evaluate(ConstantProposition(False)) is False


def test_fluent_interpretation_reads_updated_source_value() -> None:
    predicate = Predicate("Foo")
    proposition = predicate("bar")
    source = _MutableValue(False)
    context = LogicalContext(
        BOOLEAN_LOGIC, FluentInterpretation((proposition, source.read))
    )

    assert context.evaluate(proposition) is False
    source.value = True
    assert context.evaluate(proposition) is True


def test_logical_context_reports_boolean_satisfaction() -> None:
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)

    assert context(ConstantProposition(True)) is True
    assert context(ConstantProposition(False)) is False


@pytest.mark.parametrize(
    ("first_value", "second_value", "expected_value"),
    [
        (False, False, False),
        (False, True, False),
        (True, False, False),
        (True, True, True),
    ],
)
def test_conjunction_matches_boolean_truth_table(
    first_value: bool, second_value: bool, expected_value: bool
) -> None:
    conjunction = Conjunction(
        ConstantProposition(first_value), ConstantProposition(second_value)
    )
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)

    assert context.evaluate(conjunction) is expected_value


@pytest.mark.parametrize(
    ("first_value", "second_value", "expected_value"),
    [
        (False, False, False),
        (False, True, True),
        (True, False, True),
        (True, True, True),
    ],
)
def test_disjunction_matches_boolean_truth_table(
    first_value: bool, second_value: bool, expected_value: bool
) -> None:
    disjunction = Disjunction(
        ConstantProposition(first_value), ConstantProposition(second_value)
    )
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)

    assert context.evaluate(disjunction) is expected_value


@pytest.mark.parametrize(
    ("value", "expected_value"),
    [
        (False, True),
        (True, False),
    ],
)
def test_negation_matches_boolean_truth_table(
    value: bool, expected_value: bool
) -> None:
    context = LogicalContext(BOOLEAN_LOGIC, EMPTY_VALUATION)
    negation = Negation(ConstantProposition(value))

    assert context.evaluate(negation) is expected_value


def test_nested_propositions_combine_atomic_and_constant_values() -> None:
    predicate = Predicate("Foo")
    first_proposition = predicate("bar")
    second_proposition = predicate("baz")
    valuation = Valuation(
        (first_proposition, True), (second_proposition, False)
    )
    context = LogicalContext(BOOLEAN_LOGIC, valuation)
    expression = Conjunction(
        Disjunction(first_proposition, ConstantProposition(False)),
        Negation(second_proposition),
    )

    assert context.evaluate(expression) is True


def test_proposition_operators_create_logical_connectives() -> None:
    first_proposition = ConstantProposition(True)
    second_proposition = ConstantProposition(False)

    assert first_proposition & second_proposition == Conjunction(
        first_proposition, second_proposition
    )
    assert first_proposition | second_proposition == Disjunction(
        first_proposition, second_proposition
    )
    assert ~first_proposition == Negation(first_proposition)
