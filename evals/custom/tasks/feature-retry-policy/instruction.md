# Implement a retry policy planner

Implement `plan_retry` in `/app/retry_policy.py`. You may modify only that
file. Keep `/app/client.py` unchanged.

The function is a pure planner: it must never sleep, access the network, read
the clock, or mutate its inputs. Its arguments have these meanings:

- `attempt` is the one-based number of the attempt that just completed.
- `max_attempts` is the total number of attempts allowed, including the first.
- `base_delay_ms` and `cap_delay_ms` are non-negative millisecond counts.
- `outcome` is one of `success`, `timeout`, `connection_error`,
  `rate_limited`, or `invalid_request`.

`attempt` and `max_attempts` must be built-in integers of at least `1`;
booleans are invalid. Both delay values must be built-in integers of at least
`0`; booleans are invalid. An unknown outcome is invalid. Invalid input raises
`ValueError`.

Return a dictionary with exactly `retry`, `delay_ms`, and `reason`:

- `success` returns no retry, zero delay, and reason `success`.
- `invalid_request` returns no retry, zero delay, and reason `non_retryable`.
- A transient outcome (`timeout`, `connection_error`, or `rate_limited`) when
  `attempt >= max_attempts` returns no retry, zero delay, and reason
  `exhausted`.
- Otherwise retry with reason `transient`. The delay is exponential backoff:
  `min(cap_delay_ms, base_delay_ms * 2 ** (attempt - 1))`.

The fixed client reads one JSON object and writes one JSON object. Candidate
exceptions are represented as `{"ok":false,"error":{"type":"..."}}`.

