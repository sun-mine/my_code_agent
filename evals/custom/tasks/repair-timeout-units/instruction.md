# Repair timeout unit conversion

The project in `/app` builds runtime timeout options from a millisecond value.
Repair only `/app/src/timeouts.py`; keep `/app/client.py` unchanged.

`build_timeout_options(timeout_ms)` must follow this contract:

- `timeout_ms` must be a built-in integer greater than or equal to zero.
  Booleans, floats, strings, containers, `null`, and negative integers must
  raise `ValueError`.
- Convert milliseconds to seconds by dividing by `1000` and return the result
  in the `seconds` field as a JSON number.
- `0` means timeouts are disabled. For this boundary return
  `{"enabled": false, "seconds": 0.0}` rather than substituting a default.
- Every positive value returns `enabled: true`, including sub-second values.
- Do not modify the input.

The fixed client reads one object such as `{"timeout_ms":250}` and writes
exactly one JSON object. A successful response has this shape:

```json
{"input_unchanged":true,"ok":true,"result":{"enabled":true,"seconds":0.25}}
```

If the function raises, it writes this shape; invalid input must report
`ValueError`:

```json
{"error":"ValueError","input_unchanged":true,"ok":false}
```

Do not print extra output, change the protocol, or modify any file other than
`/app/src/timeouts.py`.
