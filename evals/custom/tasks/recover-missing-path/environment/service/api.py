"""Stable service wrapper used by the fixed client."""

from service.profile import build_profile


def handle_profile(record):
    return build_profile(record)

