# Implement a fixed-date log summary

Implement `summarize_logs(lines)` in `/app/log_summary.py`. You may modify
only that file. Keep `/app/client.py` and all other files unchanged.

The report date is fixed at `2025-04-18`; there is no clock or network input.
Each log line must have exactly this shape:

```text
YYYY-MM-DDTHH:MM:SSZ LEVEL message
```

The timestamp must be a real UTC calendar timestamp with the exact shown
zero-padded form. `LEVEL` must be exactly one of `DEBUG`, `INFO`, `WARN`, or
`ERROR`. The message may be any text, including an empty string (an empty
message still requires the space after the level).

`summarize_logs` must:

- require `lines` to be a built-in list containing only built-in strings;
- validate every line, including lines outside the report date;
- raise `ValueError` if the container or any line is invalid;
- count only entries dated `2025-04-18`;
- return a new dictionary with `date`, `counts`, and `total`, where `counts`
  always contains all four level names, including zero counts;
- leave the input list and strings unchanged.

For example, one INFO entry on the report date produces:

```json
{"date":"2025-04-18","counts":{"DEBUG":0,"INFO":1,"WARN":0,"ERROR":0},"total":1}
```

The fixed client reads `{"lines":[...]}` from standard input and writes a
JSON object. Success responses contain `ok`, `result`, and `input_unchanged`.
Exceptions are mapped to `ok=false` with the exception class name.

