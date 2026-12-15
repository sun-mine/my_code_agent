# Repair explicit zero handling

The project in `/app` resolves an optional configured quota against a fallback.
Repair only `/app/src/quota.py`; keep `/app/client.py` unchanged.

`effective_quota(configured, fallback)` must follow this contract:

- `configured` may be `null` or a built-in integer greater than or equal to
  zero. `null` means “use the fallback”; an explicit `0` is a real quota and
  must not be replaced.
- `fallback` must be a built-in integer greater than or equal to zero.
- Booleans, floats, strings, containers, and negative integers are invalid for
  either integer value. Invalid input must raise `ValueError`.
- The function returns the selected built-in integer without modifying any
  input.

The fixed `client.py` reads one JSON object such as
`{"configured":0,"fallback":25}` from standard input and writes exactly one
JSON object. A successful response has this shape:

```json
{"input_unchanged":true,"ok":true,"result":0}
```

If the function raises, the response has this shape; correct validation errors
must name `ValueError`:

```json
{"error":"ValueError","input_unchanged":true,"ok":false}
```

Do not add output, change the client protocol, or modify files other than
`/app/src/quota.py`.
