#!/usr/bin/env python3
# tripwheel/util/immutable_mapping.py

"""Immutable mapping utility."""

import collections.abc
import types

__author__ = "Joe Granville"
__email__ = "874605+jwgranville@users.noreply.github.com"
__date__ = "2026-10-17T03:08:48+00:00"
__license__ = "MIT"
__version__ = "0.1.0.dev1"
__status__ = "Development"


class ImmutableMapping[K: collections.abc.Hashable, V](
    collections.abc.Mapping[K, V]
):
    """Read-only mapping of key-value pairs."""

    _values: types.MappingProxyType[K, V]

    def __init__(
        self,
        values: (
            collections.abc.Mapping[K, V]
            | collections.abc.Iterable[tuple[K, V]]
        ) = (),
    ) -> None:
        self._values = types.MappingProxyType(dict(values))

    def __getitem__(self, key: K) -> V:
        return self._values[key]

    def __iter__(self) -> collections.abc.Iterator[K]:
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)
