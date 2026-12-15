# Repair stable JSON-value deduplication

The project in `/app` contains a deduplication helper that works for some
simple values but fails on JSON arrays and objects. Repair only
`/app/src/dedupe.py`; keep `/app/client.py` unchanged.

`stable_unique(items)` must follow this contract:

- `items` must be a list. Any other JSON value must raise `ValueError`.
- Return a new list containing the first occurrence of each distinct JSON
  value, in original order.
- Equality is strict JSON structural equality: object key order is ignored,
  while values with different JSON types or number encodings remain distinct.
  For example, `1`, `1.0`, and `true` are three distinct values.
- Arrays, objects, and arbitrarily nested combinations must be supported.
- The input list and all nested values must remain unchanged on success and on
  validation failure.

The fixed client reads one request such as `{"items":[[1],[1],{"x":2}]}`
from standard input. Success produces exactly:

```json
{"input_unchanged":true,"ok":true,"result":[[1],{"x":2}]}
```

If the function raises, the client produces exactly this shape; invalid input
must report `ValueError`:

```json
{"error":"ValueError","input_unchanged":true,"ok":false}
```

Do not print anything else or modify any file other than `/app/src/dedupe.py`.
