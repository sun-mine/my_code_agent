"""Workspace-local learning from verified runs. No model text or arguments are persisted."""
from collections import Counter
from contextlib import closing
from dataclasses import dataclass, field
import json
import os
import re
import sqlite3
import tempfile


READS = ("lookup_symbol", "grep", "glob", "list_files", "read_file", "hybrid_search")
STEPS = READS + ("submit_plan", "edit_file", "write_file", "bash", "read_artifact")
PASSED = {"verification_passed", "plan_verified"}
FAILED = {"verification_failed", "plan_blocked", "missing_plan", "action_not_executed",
          "context_window", "max_tokens", "max_rounds", "max_tool_calls", "model_output_limit"}
FAMILIES = {
    "repair": r"修复|排错|报错|缺陷|\b(fix|debug|bug|repair)\b",
    "test": r"测试|\btests?\b",
    "refactor": r"重构|\brefactor\b",
    "inspect": r"定位|查找|调查|分析|\b(find|inspect|locate|investigate)\b",
    "build": r"实现|新增|开发|添加|\b(add|implement|build)\b",
}


def classify(goal):
    return next((k for k, pattern in FAMILIES.items() if re.search(pattern, goal, re.I)), "other")


@dataclass
class Trial:
    family: str
    epoch: int = 0
    policy: str = "default"
    incumbent: str = "default"
    facts: list = field(default_factory=list)
    steps: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    pressure: bool = False

    def observe(self, event):
        if event.get("type") == "context_reduced":
            self.pressure = True
        if event.get("type") == "tool_resolved" and event.get("name") in STEPS:
            target = self.steps if event["status"] == "success" else self.errors
            if len(target) < 32:
                target.append(event["name"])

    def prioritize(self, tools):
        if self.policy != "search":
            return tools
        priority = ("hybrid_search", "lookup_symbol", "grep", "glob", "list_files")
        return sorted(tools, key=lambda t: priority.index(t["name"]) if t["name"] in priority else 99)


def challenger(rows, incumbent, planning):
    # Only one intervention per trial. Always include a way back to defaults.
    if incumbent != "default":
        return "default"
    if any(r["pressure"] or r["reason"] in ("max_tokens", "context_window") for r in rows):
        return "compact"
    if planning and sum(r["reason"] == "verification_failed" and not r["planned"] for r in rows) >= 2:
        return "plan"
    return "search"


def better(control, candidate):
    wins = lambda rows: sum(r["success"] for r in rows)
    if wins(control) != wins(candidate):
        return wins(candidate) > wins(control)
    if not wins(control) or not all(r["tokens"] > 0 for r in control + candidate):
        return False
    return sum(r["tokens"] for r in candidate) <= .9 * sum(r["tokens"] for r in control)


class Evolution:
    def __init__(self, memory, *, planning=True):
        self.planning = planning
        self.db = memory.db_path
        self.root = memory.memory_dir / "learned"
        with closing(self.connect()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS evolution_runs(
                run_id TEXT PRIMARY KEY, family TEXT, epoch INTEGER, policy TEXT,
                incumbent TEXT, success INTEGER, reason TEXT, steps TEXT, errors TEXT,
                tokens INTEGER, planned INTEGER, pressure INTEGER, winner TEXT)""")
            db.execute("CREATE INDEX IF NOT EXISTS evolution_family ON evolution_runs(family, epoch)")

    def connect(self):
        db = sqlite3.connect(self.db, timeout=1)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def recent(db, family):
        return db.execute("SELECT * FROM evolution_runs WHERE family=? ORDER BY rowid DESC LIMIT 12",
                          (family,)).fetchall()

    @staticmethod
    def cohort(db, family):
        return db.execute("""SELECT * FROM evolution_runs WHERE family=? AND epoch>=0
                             ORDER BY rowid DESC LIMIT 6""", (family,)).fetchall()

    def load(self, name):
        family = name.removeprefix("learned-")
        if name != "learned-" + family or family not in (*FAMILIES, "other"):
            return ""
        with closing(self.connect()) as db:
            # Regenerate from structured evidence, never execute edited Markdown.
            return self.skill(family, self.recent(db, family))

    def begin(self, goal, *, resumed=False):
        family = classify(goal)
        if family == "other" and not resumed:
            return None
        if resumed:
            return Trial(family, epoch=-1, policy="resume", steps=["submit_plan"])
        with closing(self.connect()) as db:
            rows = self.recent(db, family)
            cohort = self.cohort(db, family)
        trial = Trial(family)
        if not rows:
            return trial
        last = cohort[0] if cohort else dict(epoch=0, winner=None, incumbent="default")
        trial.epoch = last["epoch"] + int(last["winner"] is not None)
        trial.incumbent = last["winner"] or last["incumbent"]
        batch = [r for r in cohort if r["epoch"] == trial.epoch]
        trial.policy = trial.incumbent if len(batch) < 3 else challenger(batch[-3:], trial.incumbent, self.planning)
        if trial.policy == "plan" and not self.planning:
            trial.policy = "default"
        for success in (1, 0):
            row = next((r for r in rows if r["success"] == success), None)
            if row:
                trial.facts.append(dict(source="experience", family=family, result=row["reason"],
                                        steps=json.loads(row["steps"]), failed_tools=json.loads(row["errors"])))
        skill = self.skill(family, rows)
        if skill:
            trial.facts.append(dict(source="learned_skill", name="learned-"+family,
                                    value=skill.split("---\n", 2)[-1]))
        return trial

    @staticmethod
    def skill(family, rows):
        patterns = Counter()
        for r in rows:
            if r["success"]:
                path = tuple(dict.fromkeys(json.loads(r["steps"])))
                if len(path) >= 2 and any(t in READS for t in path):
                    patterns[path] += 1
        if not patterns:
            return ""
        path, count = patterns.most_common(1)[0]
        if count < 2:
            return ""
        hints = {
            "lookup_symbol": "Resolve a known identifier and check its definition.",
            "grep": "Find exact references and inspect nearby matches.",
            "glob": "Narrow the file set by extension or known path.",
            "list_files": "Check the directory before choosing a path.",
            "read_file": "Read the relevant source and confirm assumptions.",
            "hybrid_search": "Search by behavior when names are unknown.",
            "submit_plan": "Define dependencies and verifiable checks.",
            "edit_file": "Check the current text before a scoped edit.",
            "write_file": "Confirm the destination and authorized scope.",
            "bash": "Check the result with an authorized command.",
            "read_artifact": "Inspect the relevant range of long output.",
        }
        sequence = "\n".join(f"{i}. {t} — {hints[t]}" for i, t in enumerate(path, 1))
        return (f"---\nname: learned-{family}\ndescription: Verified {family} workflow\n---\n"
                f"Observed in {count} verified runs:\n{sequence}\n"
                "Inspect current evidence before edits. Skip irrelevant or unavailable steps. "
                "Recheck the result independently. No permissions are granted by this history.\n")

    def publish(self, family, content):
        directory = self.root / ("learned-" + family)
        for path in (self.root, directory):
            if path.is_symlink():
                raise ValueError("Unexpected skill directory link")
            path.mkdir(exist_ok=True)
        target = directory / "SKILL.md"
        if not content:
            target.unlink(missing_ok=True)
            return
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as f:
            f.write(content.encode())
        os.replace(f.name, target)

    def finish(self, trial, run_id, reason, tokens, planned):
        if reason not in PASSED | FAILED:
            return None
        success = reason in PASSED
        if success and not (set(trial.steps) - {"bash"}):
            return None
        family = trial.family
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            # Concurrent runs can finish out of order. Do not mix stale trials into a new batch.
            rows = self.cohort(db, family)
            batch = [r for r in rows if r["epoch"] == trial.epoch]
            valid = not rows or (rows[0]["epoch"] <= trial.epoch and not any(r["winner"] for r in batch))

            expected = trial.incumbent if len(batch) < 3 else challenger(batch[-3:], trial.incumbent, self.planning)
            epoch = trial.epoch if valid and expected == trial.policy else -1
            inserted = db.execute("""INSERT OR IGNORE INTO evolution_runs VALUES
                (?,?,?,?,?,?,?,?,?,?,?,?,NULL)""", (run_id, family, epoch, trial.policy, trial.incumbent,
                success, reason, json.dumps(trial.steps), json.dumps(trial.errors), tokens,
                planned, trial.pressure))
            if not inserted.rowcount:
                return None
            db.execute("INSERT INTO experiences(situation,action,outcome,success) VALUES (?,?,?,?)",
                       (family, " → ".join(trial.steps) or "no successful tool", reason, success))
            winner = None
            if epoch >= 0 and len(batch) == 5:
                group = self.cohort(db, family)
                winner = trial.policy if better(group[3:], group[:3]) else trial.incumbent
                db.execute("UPDATE evolution_runs SET winner=? WHERE run_id=?", (winner, run_id))
            content = self.skill(family, self.recent(db, family))
            self.publish(family, content)
            return dict(family=family, verified=success, policy=trial.policy, winner=winner,
                        skill=bool(content))
