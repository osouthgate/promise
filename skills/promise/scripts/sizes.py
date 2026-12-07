"""The size words a run records, and the older words still read as those sizes.

``feature`` and ``small`` are capability. ``deferred`` is build-first.
"""

from __future__ import annotations

SIZES = ("tiny", "capability", "risky", "build-first")
SIZE_ALIASES = {"feature": "capability", "small": "capability", "deferred": "build-first"}


def canonical_size(word: str) -> str:
    """The size a word names: an alias gives its size, any other word itself."""
    return SIZE_ALIASES.get(word, word)
