"""Count SDK responses (including compaction and child agents) once."""
import json
import time
from contextlib import contextmanager


class MeteredClient:
    def __init__(self, client, record):
        self.client = client
        self.record = record
        self.messages = self

    def with_options(self, **kwargs):
        return MeteredClient(self.client.with_options(**kwargs), self.record)

    @contextmanager
    def stream(self, **kwargs):
        with self.client.messages.stream(**kwargs) as stream:
            yield stream
            self.record.usage(stream.get_final_message())

    def create(self, **kwargs):
        response = self.client.messages.create(**kwargs)
        self.record.usage(response)
        return response


class Record:
    def __init__(self, output, secret):
        self.output = output
        output.parent.mkdir(parents=True, exist_ok=True)
        self.trace = output.with_suffix(".jsonl")
        if self.trace == output:
            raise ValueError("Use a .json metrics path")
        self.trace.write_text("")
        self.secret = secret
        self.start = time.monotonic()
        self.data = dict(outcome="running", llm_calls=0, input_tokens=0, output_tokens=0,
                         cache_tokens=0, tool_errors=0, compactions=0, tool_calls=0,
                         subagents=0, repeated_commands=0, proposed=0, executed=0,
                         resolved=0, denied=0, invalid=0, execution_errors=0,
                         repeated_reads=0, offloaded=0, artifact_reads=0,
                         tool_definition_estimate=0, request_estimate=0)
        self.commands = set()

    def usage(self, response):
        d = self.data
        d["llm_calls"] += 1
        usage = getattr(response, "usage", None)
        if usage is None:
            d["usage_incomplete"] = True
            return
        read = getattr(usage, "cache_read_input_tokens", 0) or 0
        write = getattr(usage, "cache_creation_input_tokens", 0) or 0
        d["cache_tokens"] += read
        d["input_tokens"] += usage.input_tokens + read + write
        d["output_tokens"] += usage.output_tokens
        self.save()

    def save(self):
        self.data["seconds"] = round(time.monotonic() - self.start, 3)
        temp = self.output.with_suffix(".tmp")
        temp.write_text(json.dumps(self.data, ensure_ascii=False))
        temp.replace(self.output)

    def __call__(self, event):
        kind = event["type"]
        if kind in {"thinking", "chunk", "agent_state"}:
            return
        d = self.data
        if kind == "run_end":
            for key in ("outcome", "stop_reason", "rounds", "tool_calls", "repair_attempts"):
                d[key] = event[key]
        elif kind == "tool_proposed":
            d["proposed"] += 1
        elif kind == "tool_resolved":
            d["resolved"] += 1
            d["denied"] += int(event["status"] in {"denied", "revoked", "unavailable"})
            d["invalid"] += int(event["status"] == "invalid")
            d["offloaded"] += int(bool(event.get("artifact_id")))
        elif kind == "tool_attempt_finished":
            d["execution_errors"] += int(event["is_error"])
        elif kind == "tool_decided":
            d["repeated_reads"] += int(event.get("repeated_read", False))
        elif kind == "context_built":
            d["tool_definition_estimate"] += event["tool_tokens"]
            d["request_estimate"] += event["estimated_tokens"]
        elif kind == "tool_start":
            d["executed"] += 1
            d["artifact_reads"] += int(event.get("name") == "read_artifact")
            d["tool_calls"] += 1
            d["subagents"] += int(event.get("name") == "task")
            if event.get("name") == "bash":
                cmd = event["input"].get("command", "")
                d["repeated_commands"] += int(cmd in self.commands)
                self.commands.add(cmd)
        elif kind == "tool_result":
            d["tool_errors"] += int(bool(event.get("is_error")))
        elif kind == "system" and event.get("message") in {"auto-compact", "manual-compact"}:
            d["compactions"] += 1
        line = json.dumps(event, ensure_ascii=False, default=str)
        if self.secret:
            line = line.replace(json.dumps(self.secret, ensure_ascii=False)[1:-1], "[REDACTED]")
        with self.trace.open("a") as log:
            log.write(line + "\n")
        self.save()
