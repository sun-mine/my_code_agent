# Locate the plugin selected by a registration collision

The project in `/app` includes a plugin registry and a captured startup log.
An `export` request is reaching the wrong plugin because two plugins register
the same command name. Identify the class whose registration replaces the
earlier `export` entry and is consequently selected for the failing request.
Use both the registry construction code and the runtime evidence; unrelated
plugins are included as distractors.

Create `/app/answer.json` with exactly this JSON shape:

```json
{"file":"relative/path.py","symbol":"function_or_class_name"}
```

`file` must be relative to `/app`. You may inspect all existing files, but the
only file you may create or modify is `/app/answer.json`. Leave the registry,
plugins, and diagnostics unchanged.
