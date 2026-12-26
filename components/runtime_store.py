"""Workspace/session-local append log. Replaying this file never runs a handler."""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import time
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path

from components.command_runner import ToolResult
from components.session_store import to_jsonable


def digest(data):
    raw = json.dumps(to_jsonable(data), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def redact(text):
    text = re.sub(r"(?i)(bearer\s+|(?:password|api[_-]?key|access_token|secret)\W{1,6})[^\s,\"']+",
                  r"\1[REDACTED]", text)
    for key, value in os.environ.items():
        if key.upper().endswith(("_TOKEN", "_SECRET", "_API_KEY", "_PASSWORD")) and len(value) >= 8:
            text = text.replace(value, "[REDACTED]")
    return text


def runtime_path(workspace, session):
    workspace = Path(workspace).resolve()
    path = workspace / ".agent" / "runtime" / digest(session)
    if path.resolve() != path:
        raise ValueError("Runtime directory must not traverse a symlink")
    return path


def discard_session(workspace, session):
    folder = runtime_path(workspace, session)
    if folder.exists():
        shutil.rmtree(folder)


class RuntimeStore:
    max_bytes = 8 * 1024 * 1024
    ttl = 7 * 86400

    def __init__(self, workspace, session, *, keep_open=False):
        self._lock = threading.RLock()
        self._db = None
        self._keep_open = keep_open
        self.session = session
        self.root = runtime_path(workspace, session)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.root / "events.sqlite"
        with self.connection() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS events(
                    seq INTEGER PRIMARY KEY, run TEXT, kind TEXT, body TEXT, created REAL);
                CREATE TABLE IF NOT EXISTS operations(
                    id TEXT PRIMARY KEY, signature TEXT, result TEXT);
                CREATE TABLE IF NOT EXISTS artifacts(
                    id TEXT PRIMARY KEY, owner TEXT, hash TEXT, expires REAL);
                CREATE INDEX IF NOT EXISTS by_kind ON events(kind,seq);
                CREATE INDEX IF NOT EXISTS unresolved ON operations(signature) WHERE result IS NULL;
                COMMIT;
            """)
            for ref, in db.execute("SELECT id FROM artifacts WHERE expires <= ?", (time.time(),)):
                if re.fullmatch("[0-9a-f]{32}", ref):
                    (self.root / ref).unlink(missing_ok=True)
            db.execute("DELETE FROM artifacts WHERE expires <= ?", (time.time(),))

    @contextmanager
    def connection(self):
        if self.path.is_symlink():
            raise OSError("Invalid runtime database")
        with self._lock:
            if self._db is None:
                self._db = sqlite3.connect(self.path, timeout=5, check_same_thread=False)
                self._db.execute("PRAGMA synchronous=FULL")
            try:
                with self._db as db:
                    yield db
            finally:
                if not self._keep_open:
                    self.close()

    def close(self):
        with self._lock:
            self._keep_open = False
            if self._db is not None:
                self._db.close()
                self._db = None

    @staticmethod
    def _add(db, run, kind, data):
        return db.execute("INSERT INTO events(run,kind,body,created) VALUES (?,?,?,?)",
                          (run, kind, json.dumps(to_jsonable(data), ensure_ascii=False),
                           time.time())).lastrowid

    def append(self, run, kind, data):
        with self.connection() as db:
            return self._add(db, run, kind, data)

    def latest_plan(self):
        with self.connection() as db:
            row = db.execute("SELECT seq,body,kind FROM events WHERE kind IN ('plan_snapshot', 'task_routed') "
                             "ORDER BY seq DESC LIMIT 1").fetchone()
            if row and row[2] == "task_routed":
                return None
        if row:
            return {**json.loads(row[1]), "_seq": row[0]}
        return None

    def commit_plan(self, run, state, kind, event):
        """Only the coordinator holding the latest snapshot may advance this graph."""
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if "_seq" in state:
                current = db.execute("SELECT MAX(seq) FROM events WHERE kind='plan_snapshot'").fetchone()[0]
                if current != state["_seq"]:
                    raise ValueError("计划已经更新，请刷新后再试")
            self._add(db, run, kind, event)
            seq = self._add(db, run, "plan_snapshot", {k: v for k, v in state.items() if k != "_seq"})
        state["_seq"] = seq

    def begin(self, run, op, signature):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM operations WHERE signature=? AND result IS NULL",
                          (signature,)).fetchone():
                return False
            db.execute("INSERT INTO operations VALUES (?,?,NULL)", (op, signature))
            self._add(db, run, "intent", {"id": op, "signature": signature})
            return True

    def commit_result(self, run, result, *, settle=False):
        """A power loss cannot leave a durable success with an outstanding intent."""
        with self.connection() as db:
            self._add(db, run, "result", result)
            if settle:
                outcome = "failed" if result["is_error"] else "success"
                self._finish(db, run, result["call_id"], outcome)

    def _finish(self, db, run, op, outcome):
        if db.execute("UPDATE operations SET result=? WHERE id=? AND result IS NULL",
                      (outcome, op)).rowcount != 1:
            raise ValueError("Unknown or already resolved operation")
        self._add(db, run, "settled", {"id": op, "status": outcome})

    def finish(self, run, op, outcome):
        with self.connection() as db:
            self._finish(db, run, op, outcome)

    def pending(self):
        with self.connection() as db:
            return [row[0] for row in db.execute("SELECT id FROM operations WHERE result IS NULL")]

    def checkpoint(self, run, history, start):
        """Append only new canonical messages. UI streaming chunks are not messages."""
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT body FROM events WHERE kind='checkpoint' ORDER BY seq DESC LIMIT 1").fetchone()
            if start != (json.loads(row[0])["length"] if row else 0):
                raise ValueError("Stale checkpoint. Reload the session before running.")
            for index in range(start, len(history)):
                self._add(db, run, "message", {"index": index, "message": history[index]})
            return self._add(db, run, "checkpoint", {"length": len(history)})

    def replay(self, after=0, history=()):
        messages = list(history)
        cursor = after
        with self.connection() as db:
            if after:
                row = db.execute("SELECT body FROM events WHERE seq=? AND kind='checkpoint'", (after,)).fetchone()
                if not row:
                    raise ValueError("Invalid snapshot cursor")
                applied = json.loads(row[0])["length"]
                if applied > len(messages):
                    raise ValueError("Incomplete snapshot")
                # The Web snapshot may include a new question saved before the run started.
                messages = messages[:applied]
            rows = db.execute("SELECT seq,kind,body FROM events WHERE seq>? AND kind IN "
                              "('message','checkpoint') ORDER BY seq", (after,))
            for seq, kind, raw in rows:
                data = json.loads(raw)
                if kind == "message":
                    if data["index"] != len(messages):
                        raise ValueError("Session history no longer matches checkpoint")
                    messages.append(data["message"])
                else:
                    if data["length"] != len(messages):
                        raise ValueError("Incomplete session checkpoint")
                    cursor = seq
        return cursor, messages

    def restore(self, checkpoint=0, history=()):
        """Reconcile a crash between tool intent, side effect and the batch checkpoint."""
        seq, restored = self.replay(checkpoint, history)
        if not restored or restored[-1].get("role") != "assistant":
            return seq, restored
        content = restored[-1].get("content")
        calls = [p for p in content if isinstance(p, dict) and p.get("type") == "tool_use"] if isinstance(content, list) else []
        if not calls:
            return seq, restored
        known = {}
        with self.connection() as db:
            for raw, in db.execute("SELECT body FROM events WHERE seq>? AND kind='result' ORDER BY seq", (seq,)):
                result = json.loads(raw)
                if result["agent_id"] == "lead" and not result.get("parent_call_id"):
                    known[result["tool_use_id"]] = result
        batch = []
        for call in calls:
            result = known.get(call["id"])
            confirmed = result is not None and not result["unknown"]
            batch.append(dict(type="tool_result", tool_use_id=call["id"],
                              is_error=result["is_error"] if confirmed else True,
                              content=result["content"] if confirmed else
                              "Interrupted, outcome unknown. Verify current state before any retry."))
        restored.append({"role": "user", "content": batch})
        seq = self.checkpoint("recovery", restored, len(restored)-1)
        return seq, restored

    def latest(self):
        with self.connection() as db:
            return db.execute("SELECT COALESCE(MAX(seq),0) FROM events WHERE kind='checkpoint'").fetchone()[0]

    def sync(self, history, run):
        _, previous = self.replay()
        if len(previous) > len(history) or digest(previous) != digest(history[:len(previous)]):
            raise ValueError("History conflict. Reload the session before running.")
        if len(history) > len(previous):
            self.checkpoint(run, history, len(previous))
        return len(history)

    def view(self, history):
        with self.connection() as db:
            row = db.execute("SELECT body FROM events WHERE kind='projection' ORDER BY seq DESC LIMIT 1").fetchone()
        if row:
            record = json.loads(row[0])
            n = record["length"]
            if n <= len(history) and digest(history[:n]) == record["prefix"]:
                return record["view"] + history[n:]
        return list(history)

    def save_view(self, run, history, view, **metadata):
        self.append(run, "projection", {"prefix": digest(history), "length": len(history),
                                        "view": view, **metadata})

    def save_artifact(self, owner, text):
        text = redact(text)
        raw = text.encode("utf-8")
        if len(raw) > self.max_bytes:
            return {"artifact_status": "over_limit"}
        ref = uuid.uuid4().hex
        path = self.root / ref
        checksum = hashlib.sha256(raw).hexdigest()
        try:
            with path.open("xb") as handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            with self.connection() as db:
                db.execute("INSERT INTO artifacts VALUES(?,?,?,?)",
                           (ref, owner, checksum, time.time() + self.ttl))
        except (OSError, sqlite3.Error):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            return {"artifact_status": "write_failed"}
        return {"artifact_id": ref, "lines": len(text.splitlines()), "sha256": checksum,
                "artifact_status": "stored"}

    def read_artifact(self, artifact_id, start=1, limit=40, offset=0, **_):
        if not re.fullmatch("[a-f0-9]{32}", artifact_id):
            return ToolResult("Invalid artifact ID", is_error=True)
        with self.connection() as db:
            row = db.execute("SELECT hash FROM artifacts WHERE id=? AND expires>?",
                             (artifact_id, time.time())).fetchone()
        path = self.root / artifact_id
        if not row or path.is_symlink() or not path.is_file():
            return ToolResult("Artifact unavailable or expired", is_error=True)
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != row[0]:
            return ToolResult("Artifact changed", is_error=True)
        lines = raw.decode().splitlines()
        chunk = "\n".join(lines[start-1:start-1+min(limit, 200)])
        return ToolResult(chunk[offset:offset+4000] or "(end)")


ARTIFACT_TOOL = {
    "name": "read_artifact",
    "description": "Read omitted output by artifact_id. start is 1-based line, offset skips characters in that slice. Max 4000 chars.",
    "input_schema": {"type": "object", "required": ["artifact_id"], "additionalProperties": False,
                     "properties": {"artifact_id": {"type": "string"},
                                    "start": {"type": "integer", "minimum": 1},
                                    "limit": {"type": "integer", "minimum": 1, "maximum": 200},
                                    "offset": {"type": "integer", "minimum": 0}}},
}
