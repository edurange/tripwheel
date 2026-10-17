#!/usr/bin/env python3
# tripwheel/util/proposition.py

"""Logical proposition representation utilities."""

import abc
import collections.abc
import dataclasses
import typing

from tripwheel.exceptions import TripwheelBaseException
from tripwheel.util.immutable_mapping import ImmutableMapping
from tripwheel.util.logic import Logic, LogicalAlgebra
from tripwheel.util.symbol import Symbol

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-17T04:21:45+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


TVAL = typing.TypeVar("TVAL", default=bool)

type FluentSource[TVAL] = collections.abc.Callable[[], TVAL]


class UnknownAtomicPropositionError(KeyError, TripwheelBaseException):
    """An interpretation has no value for an atomic proposition."""


class UnsupportedPropositionTypeError(TypeError, TripwheelBaseException):
    """Proposition evaluation received an unsupported type."""


class Proposition(abc.ABC):
    """Logical proposition independent of its interpretation."""

    def __and__(self, other: "Proposition") -> "Conjunction":
        return Conjunction(self, other)

    def __or__(self, other: "Proposition") -> "Disjunction":
        return Disjunction(self, other)

    def __invert__(self) -> "Negation":
        return Negation(self)


@dataclasses.dataclass(frozen=True, slots=True)
class Predicate(Symbol):
    """Symbolic property or relation used to form atomic propositions."""

    def __call__(
        self, *terms: collections.abc.Hashable
    ) -> "AtomicProposition":
        return AtomicProposition(self, terms)


@dataclasses.dataclass(frozen=True, slots=True)
class AtomicProposition(Proposition):
    """Application of a predicate to zero or more terms."""

    predicate: Predicate
    terms: tuple[collections.abc.Hashable, ...]


@dataclasses.dataclass(frozen=True, slots=True)
class ConstantProposition(Proposition, typing.Generic[TVAL]):
    """Proposition whose truth value is supplied directly."""

    value: TVAL


@dataclasses.dataclass(frozen=True, slots=True, init=False)
class Conjunction(Proposition):
    """Logical conjunction of propositions."""

    propositions: tuple[Proposition, ...]

    def __init__(self, *propositions: Proposition):
        object.__setattr__(self, "propositions", propositions)


@dataclasses.dataclass(frozen=True, slots=True, init=False)
class Disjunction(Proposition):
    """Logical disjunction of propositions."""

    propositions: tuple[Proposition, ...]

    def __init__(self, *propositions: Proposition):
        object.__setattr__(self, "propositions", propositions)


@dataclasses.dataclass(frozen=True, slots=True)
class Negation(Proposition):
    """Logical negation of a proposition."""

    proposition: Proposition


class Interpretation(abc.ABC, typing.Generic[TVAL]):
    @abc.abstractmethod
    def atomic_value(self, proposition: AtomicProposition) -> TVAL:
        pass


@dataclasses.dataclass(frozen=True, slots=True, init=False)
class Valuation(Interpretation[TVAL]):
    """Interpretation defined by direct atomic-proposition assignments."""

    assignments: collections.abc.Mapping[AtomicProposition, TVAL]

    def __init__(
        self,
        assignments: (
            collections.abc.Mapping[AtomicProposition, TVAL]
            | collections.abc.Iterable[tuple[AtomicProposition, TVAL]]
        ) = (),
    ) -> None:
        object.__setattr__(self, "assignments", ImmutableMapping(assignments))

    def atomic_value(self, proposition: AtomicProposition) -> TVAL:
        try:
            value = self.assignments[proposition]
        except KeyError as error:
            raise UnknownAtomicPropositionError(proposition) from error
        return value


EMPTY_VALUATION = Valuation()


@dataclasses.dataclass(frozen=True, slots=True, init=False)
class FluentInterpretation(Interpretation[TVAL]):
    """Interpretation whose atomic values are read from live sources."""

    sources: collections.abc.Mapping[AtomicProposition, FluentSource[TVAL]]

    def __init__(
        self,
        sources: (
            collections.abc.Mapping[AtomicProposition, FluentSource[TVAL]]
            | collections.abc.Iterable[
                tuple[AtomicProposition, FluentSource[TVAL]]
            ]
        ) = (),
    ) -> None:
        object.__setattr__(self, "sources", ImmutableMapping(sources))

    def atomic_value(self, proposition: AtomicProposition) -> TVAL:
        try:
            source = self.sources[proposition]
        except KeyError as error:
            raise UnknownAtomicPropositionError(proposition) from error
        return source()


@dataclasses.dataclass(frozen=True, slots=True)
class LogicalContext(typing.Generic[TVAL]):
    logic: Logic[TVAL]
    interpretation: Interpretation[TVAL]

    def __call__(self, proposition: Proposition) -> bool:
        return self.logic.satisfaction.is_satisfied(self.evaluate(proposition))

    def evaluate(self, proposition: Proposition) -> TVAL:
        return evaluate(proposition, self.interpretation, self.logic.algebra)


def evaluate(
    proposition: Proposition,
    interpretation: Interpretation[TVAL],
    algebra: LogicalAlgebra[TVAL],
) -> TVAL:
    if isinstance(proposition, ConstantProposition):
        return proposition.value

    if isinstance(proposition, AtomicProposition):
        return interpretation.atomic_value(proposition)

    if isinstance(proposition, Negation):
        term = evaluate(proposition.proposition, interpretation, algebra)
        return algebra.negation(term)

    if isinstance(proposition, Conjunction | Disjunction):
        terms = (
            evaluate(item, interpretation, algebra)
            for item in proposition.propositions
        )

    if isinstance(proposition, Conjunction):
        return algebra.conjunction(*terms)

    if isinstance(proposition, Disjunction):
        return algebra.disjunction(*terms)

    raise UnsupportedPropositionTypeError(
        f"Unsupported proposition type: {type(proposition).__name__}"
    )
