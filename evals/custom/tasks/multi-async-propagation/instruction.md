# Repair awaits across an async value pipeline

The async number pipeline in `/app` creates coroutine objects without awaiting
them. Repair both async layers so parsed values are awaited and propagated as
integers.

You may modify only:

- `/app/asyncpipe/source.py`
- `/app/asyncpipe/pipeline.py`

Keep `/app/client.py` and all other files unchanged.

`asyncpipe.source.fetch_doubled(raw)` is an async function. It must await its
existing asynchronous reader and return twice the parsed integer. The reader's
contract remains:

- `raw` must be a built-in string;
- surrounding whitespace is ignored;
- after trimming, the value must match an optional `+` or `-` followed by one
  or more ASCII digits;
- invalid values raise `ValueError`.

`asyncpipe.pipeline.adjusted_value(raw, offset)` is also async. It must require
`offset` to be a built-in integer (booleans do not count), await
`fetch_doubled`, add the offset, and return the integer result. Source errors
must propagate unchanged.

The fixed client runs either coroutine with `asyncio.run` using these forms:

```json
{"op":"source","raw":" 21 "}
{"op":"pipeline","raw":"21","offset":3}
```

It returns a JSON success object with the integer in `result`, or an error
object containing the exception class. The request must remain unchanged.

