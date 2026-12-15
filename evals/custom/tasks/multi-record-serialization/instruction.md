# Add labels to records and their wire format

The record model in `/app` has gained a `labels` field. Implement the field in
the model and propagate it through serialization and deserialization.

You may modify only:

- `/app/records/model.py`
- `/app/records/codec.py`

Keep `/app/client.py` and all other files unchanged.

`records.model.Record` must remain a frozen, slotted dataclass and expose:

- `record_id`: a non-empty built-in string;
- `title`: a built-in string, including the empty string;
- `labels`: a tuple of unique, non-empty built-in strings, defaulting to `()`.

Invalid model values raise `ValueError`.

`records.codec.to_payload(record)` accepts only a `Record` and returns a new
JSON-compatible dictionary with exactly `id`, `title`, and `labels`. Labels
are represented as a JSON list.

`records.codec.from_payload(payload)` follows these rules:

- `payload` is a dictionary with required keys `id` and `title`, optional key
  `labels`, and no other keys;
- a missing `labels` key is the backward-compatible old form and means an
  empty label tuple;
- when present, `labels` must be a built-in list; model validation still
  applies to every label;
- it returns a `Record` and never mutates the payload.

Invalid codec input raises `ValueError`.

The fixed client reads one JSON request using `surface`, `model`, `encode`,
`decode`, or `roundtrip` as its `op`. The `surface` operation reports whether
`Record` is a dataclass, defines slots, and raises `FrozenInstanceError` when
an assignment is attempted. Other operations convert JSON label arrays to
tuples only at the model boundary and emit records in their wire
representation. Successful responses contain `ok`, `result`, and
`input_unchanged`; exceptions are reported with `ok=false` and their class
name.

