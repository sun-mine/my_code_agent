"""Runtime timeout option helpers."""


def build_timeout_options(timeout_ms):
    """Build timeout options from a numeric millisecond value."""
    if not timeout_ms:
        timeout_ms = 30_000
    if not isinstance(timeout_ms, (int, float)) or timeout_ms < 0:
        raise ValueError("timeout must be non-negative")
    return {"enabled": True, "seconds": timeout_ms / 100}
