# Locate the failing symbol from a stack trace

The project in `/app` contains a failed batch-run diagnostic and the source
files referenced by it. Identify the application function that directly
raised the reported exception. Follow the actual call stack: similarly named
legacy helpers and callers higher in the stack are not the requested location.

Create `/app/answer.json` with exactly this JSON shape:

```json
{"file":"relative/path.py","symbol":"function_or_class_name"}
```

`file` must be a path relative to `/app`, and `symbol` must be the function or
class name at that location. You may inspect every existing file, but the only
file you may create or modify is `/app/answer.json`. Do not change source code
or diagnostic evidence.
