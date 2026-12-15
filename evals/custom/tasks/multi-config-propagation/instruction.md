# Propagate a new formatter configuration

The event formatter in `/app` needs a new `tag_case` setting. Add it to the
configuration parser and carry the parsed value through to rendering.

You may modify only:

- `/app/eventfmt/config.py`
- `/app/eventfmt/render.py`

Keep `/app/client.py` and all other files unchanged.

`eventfmt.config.parse_config(raw)` must return a `Config` object with
`prefix`, `separator`, and `tag_case` attributes. Its contract is:

- `raw` must be a dictionary containing only `prefix`, `separator`, and
  `tag_case`.
- Defaults are `prefix=""`, `separator=" | "`, and `tag_case="preserve"`.
- `prefix` must be a built-in string. `separator` must be a non-empty built-in
  string. `tag_case` must be exactly `preserve`, `upper`, or `lower`.
- Bad values and unknown keys raise `ValueError`. The input is never mutated.

`eventfmt.render.render_event(config, event)` must:

- accept an event dictionary with exactly `tag` and `message`;
- require a non-empty built-in string tag and a built-in string message;
- transform only the tag according to `config.tag_case`;
- return `prefix + transformed_tag + separator + message` without mutating
  the event or configuration.

The fixed JSON client supports a `parse` operation and a `render` operation:

```json
{"op":"parse","config":{"tag_case":"upper"}}
{"op":"render","config":{"prefix":"[","separator":"] "},"event":{"tag":"db","message":"ready"}}
```

Success responses contain `ok`, `result`, and `input_unchanged`. Exceptions
are converted to JSON responses with `ok=false` and the exception class name.

