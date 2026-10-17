#!/usr/bin/env python3
# tripwheel/util/logic.py

"""Truth-value algebras and satisfaction criteria."""

import abc
import dataclasses
import typing

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-17T04:20:42+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


TVAL = typing.TypeVar("TVAL", default=bool)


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
