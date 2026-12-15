"""Stable deduplication helpers."""


def stable_unique(items):
    """Return distinct values in their first-seen order."""
    return list(dict.fromkeys(items))
