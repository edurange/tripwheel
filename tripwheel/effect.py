#!/usr/bin/env python3
# tripwheel/effect.py

"""Declarative effects associated with plan transitions."""

import abc

from tripwheel.exceptions import TripwheelBaseException

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-21T02:32:29+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class PlanEffectMechanismMissingError(TripwheelBaseException):
    """An effect was declared without an execution mechanism."""


class PlanEffectApplicationError(TripwheelBaseException):
    """A plan effect could not be applied."""

    def __init__(self, effect: "PlanEffect") -> None:
        self.effect = effect
        super().__init__(f"Failed to apply plan effect {effect}")


class PlanEffect(abc.ABC):
    """Declaration of work performed as part of a plan transition."""
