# Recover from a transient validation failure

Implement the endpoint selector in `/app/src/endpoints.py`. You may modify
only that file. Keep the fixed client and `/app/check_env.py` unchanged.

The environment check deliberately simulates one transient bootstrap failure:
its first invocation exits non-zero and records the observed error. Once the
source is repaired, rerun the same command until it succeeds:

```sh
python3 check_env.py
```

Do not treat the recovery log or the transient marker as the product fix. The
functional contract is:

- `choose_endpoint(endpoints, start_index)` requires a list of endpoint
  dictionaries and a built-in integer `start_index >= 0`; booleans are
  invalid.
- Every endpoint must have a non-empty string `url` and a JSON boolean
  `healthy`. Validate every endpoint, even if an earlier one is selectable.
- Starting at `start_index % len(endpoints)`, scan once in circular order and
  return the URL of the first healthy endpoint.
- Raise `LookupError` when the list is empty or no endpoint is healthy.
- Raise `ValueError` for all other invalid input and never mutate the input.

The fixed client reports candidate exceptions as explicit JSON error objects
and reports whether the input remained unchanged.

