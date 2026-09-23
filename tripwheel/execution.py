#!/usr/bin/env python3
# tripwheel/execution.py

"""Execution primitives for coordination plans."""

import abc

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-08-18T23:19:22+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class ExecutionAtom(abc.ABC):
    """Declarative unit of executable behavior."""


class Execution(abc.ABC):
    """Runtime realization of executable behavior."""
