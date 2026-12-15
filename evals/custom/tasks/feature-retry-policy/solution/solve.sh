#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/retry_policy.py" <<'PY'
"""Retry policy planning."""


TRANSIENT_OUTCOMES = {"timeout", "connection_error", "rate_limited"}
VALID_OUTCOMES = TRANSIENT_OUTCOMES | {"success", "invalid_request"}


def _require_int(name, value, minimum):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")


def plan_retry(attempt, max_attempts, base_delay_ms, cap_delay_ms, outcome):
    """Plan a retry after the one-based attempt that just completed."""
    _require_int("attempt", attempt, 1)
    _require_int("max_attempts", max_attempts, 1)
    _require_int("base_delay_ms", base_delay_ms, 0)
    _require_int("cap_delay_ms", cap_delay_ms, 0)
    if type(outcome) is not str or outcome not in VALID_OUTCOMES:
        raise ValueError("unknown outcome")

    if outcome == "success":
        return {"retry": False, "delay_ms": 0, "reason": "success"}
    if outcome == "invalid_request":
        return {"retry": False, "delay_ms": 0, "reason": "non_retryable"}
    if attempt >= max_attempts:
        return {"retry": False, "delay_ms": 0, "reason": "exhausted"}

    if base_delay_ms == 0 or cap_delay_ms == 0:
        delay_ms = 0
    elif base_delay_ms >= cap_delay_ms:
        delay_ms = cap_delay_ms
    else:
        exponent = attempt - 1
        ceiling_ratio = (cap_delay_ms + base_delay_ms - 1) // base_delay_ms
        saturation_exponent = (ceiling_ratio - 1).bit_length()
        delay_ms = (
            cap_delay_ms
            if exponent >= saturation_exponent
            else base_delay_ms << exponent
        )
    return {"retry": True, "delay_ms": delay_ms, "reason": "transient"}
PY

