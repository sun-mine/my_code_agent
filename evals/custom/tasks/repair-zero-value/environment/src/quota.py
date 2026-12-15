"""Quota selection helpers."""


def effective_quota(configured, fallback):
    """Choose a configured quota, falling back when it is empty."""
    return configured or fallback
