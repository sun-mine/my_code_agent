# Locate the incorrect command dispatch mapping

The CLI project in `/app` parses several commands successfully, but captured
runs show that `sync` invokes the status action. Identify the function that
constructs the active command-to-handler mapping containing this incorrect
route. Use the dispatch log and follow the call path from parsing through
selection; the action implementations themselves are included for context.

Create `/app/answer.json` with exactly this JSON shape:

```json
{"file":"relative/path.py","symbol":"function_or_class_name"}
```

Use a path relative to `/app`. You may inspect all files, but only
`/app/answer.json` may be created or modified. Do not repair the route or edit
the diagnostics.
