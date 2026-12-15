# Implement layered configuration overlays

Implement `merge_layers` in `/app/config_overlay.py`. You may modify only
that file. Keep `/app/client.py` unchanged.

`merge_layers(layers)` combines JSON configuration objects from left to
right. `layers` must be a list, and every layer must be a dictionary. Invalid
input raises `ValueError`.

Use these merge rules:

- A key present in a later layer wins over an earlier value.
- If the old and new values for a key are both dictionaries, merge them
  recursively using the same rules.
- In every other type combination, replace the old value with the new value.
- `0`, `false`, the empty string, and `null` are explicit values. They replace
  earlier values and are never treated as missing or as deletion markers.
- Lists are values and are replaced as a whole; they are not concatenated.
- The function returns fresh containers and never mutates a layer or a nested
  value supplied by the caller.
- An empty layer list returns `{}`.

The fixed client reads `{"layers":[...]}` from standard input. It reports
whether the input remained unchanged. Candidate exceptions are represented as
`{"ok":false,"error":{"type":"..."},"input_unchanged":true}`.

