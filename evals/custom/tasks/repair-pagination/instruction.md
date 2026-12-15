# Repair the pagination helper

The project in `/app` contains a buggy `paginate` function. Repair only
`/app/src/pagination.py`; keep `/app/client.py` and
`/app/test_pagination.py` unchanged.

`paginate(items, page, page_size)` must follow this contract:

- `items` is a list of JSON-compatible values, and the return value is a list.
- Page numbers are one-based: `page=1` starts with the first item.
- A valid page contains at most `page_size` items in their original order.
- A partially filled final page must be returned rather than discarded.
- An empty `items` list returns `[]` for every valid page.
- A valid page number beyond the final page returns `[]`.
- `page` and `page_size` must each be a built-in integer (booleans do not
  count as integers) and must be at least `1`. Any invalid value for either
  argument must raise `ValueError`.
- The input list and its nested values must remain unchanged, both on success
  and when `ValueError` is raised.

The fixed `client.py` is the executable interface used for verification. It
reads exactly one JSON object from standard input with this schema:

```json
{"items": [1, 2, 3], "page": 1, "page_size": 2}
```

For a successful call it writes one JSON object with exactly these fields:

```json
{"input_unchanged": true, "ok": true, "result": [1, 2]}
```

If `paginate` raises, it writes one JSON object with exactly these fields; a
correct validation failure names `ValueError`:

```json
{"error": "ValueError", "input_unchanged": true, "ok": false}
```

Run the visible checks from `/app` with:

```sh
python3 -m unittest -v test_pagination.py
```
