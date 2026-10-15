#!/usr/bin/env python3
# tripwheel/util/proposition.py

"""Logical proposition representation utilities."""

import abc
import collections.abc
import dataclasses
import typing

from tripwheel.exceptions import TripwheelBaseException
from tripwheel.util.symbol import Symbol

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-15T18:32:14+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


TVAL = typing.TypeVar("TVAL", default=bool)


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

    def __call__(self, *terms: object) -> "AtomicProposition":
        return AtomicProposition(self, terms)


@dataclasses.dataclass(frozen=True, slots=True)
class AtomicProposition(Proposition):
    """Application of a predicate to zero or more terms."""

    predicate: Predicate
    terms: tuple[object, ...]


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


class LogicalAlgebra(abc.ABC, typing.Generic[TVAL]):
    @abc.abstractmethod
    def conjunction(self, *values: TVAL) -> TVAL:
        pass

    @abc.abstractmethod
    def disjunction(self, *values: TVAL) -> TVAL:
        pass

    @abc.abstractmethod
    def negation(self, value: TVAL) -> TVAL:
        pass


class BooleanAlgebra(LogicalAlgebra[bool]):
    def conjunction(self, *values: bool) -> bool:
        return all(values)

    def disjunction(self, *values: bool) -> bool:
        return any(values)

    def negation(self, value: bool) -> bool:
        return not value


class Interpretation(abc.ABC, typing.Generic[TVAL]):
    @abc.abstractmethod
    def atomic_value(self, proposition: AtomicProposition) -> TVAL:
        pass


@dataclasses.dataclass(frozen=True, slots=True, init=False)
class Valuation(Interpretation[TVAL]):
    """Interpretation defined by direct atomic-proposition assignments."""

    assignments: tuple[tuple[AtomicProposition, TVAL], ...]

    def __init__(
        self,
        *assignments: tuple[AtomicProposition, TVAL],
    ):
        object.__setattr__(self, "assignments", assignments)

    def atomic_value(self, proposition: AtomicProposition) -> TVAL:
        for candidate, value in self.assignments:
            if candidate == proposition:
                return value

        raise UnknownAtomicPropositionError(proposition)


EMPTY_VALUATION = Valuation()


@dataclasses.dataclass(frozen=True, slots=True, init=False)
class FluentInterpretation(Interpretation[TVAL]):
    """Interpretation whose atomic values are read from live sources."""

    sources: tuple[
        tuple[
            AtomicProposition,
            collections.abc.Callable[[], TVAL],
        ],
        ...,
    ]

    def __init__(
        self,
        *sources: tuple[
            AtomicProposition,
            collections.abc.Callable[[], TVAL],
        ],
    ):
        object.__setattr__(self, "sources", sources)

    def atomic_value(self, proposition: AtomicProposition) -> TVAL:
        for candidate, source in self.sources:
            if candidate == proposition:
                return source()

        raise UnknownAtomicPropositionError(proposition)


class Satisfaction(abc.ABC, typing.Generic[TVAL]):
    @abc.abstractmethod
    def is_satisfied(self, value: TVAL) -> bool:
        pass


class BooleanSatisfaction(Satisfaction[bool]):
    def is_satisfied(self, value: bool) -> bool:
        return value


@dataclasses.dataclass(frozen=True, slots=True)
class Logic(typing.Generic[TVAL]):
    algebra: LogicalAlgebra[TVAL]
    satisfaction: Satisfaction[TVAL]


BOOLEAN_LOGIC = Logic(BooleanAlgebra(), BooleanSatisfaction())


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
