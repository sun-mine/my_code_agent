"""Retry policy planning."""


def plan_retry(attempt, max_attempts, base_delay_ms, cap_delay_ms, outcome):
    """Return a retry decision.

    This starter implementation is intentionally incomplete.
    """
    return {"retry": False, "delay_ms": 0, "reason": "disabled"}

