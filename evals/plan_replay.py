"""Offline scheduler timings. Run python -m evals.plan_replay without model credentials."""
import argparse
import json
import math
import statistics
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from components.command_runner import CancellationToken
from components.runtime_store import RuntimeStore
from core.orchestrator import Orchestrator
from core.planning import create, validate
from core.tool_runtime import ToolExecutor, ToolStep
from tools.base import BASE_TOOLS, create_handlers


class Replay:
    def __init__(self, delay):
        self.delay = delay
        self.active = self.peak = 0
        self.lock = threading.Lock()

    def ask(self, purpose, payload, tool):
        if purpose == "final review":
            return {"verdict": "pass" if len(payload["observed"]) == 3 else "blocked", "reason": "复核"}
        if purpose != "worker":
            raise ValueError(purpose)
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            time.sleep(self.delay)
            return dict(outcome="ready", summary="找到目标字段", edits=[])
        finally:
            with self.lock:
                self.active -= 1


def trial(root, workers, delay):
    def node(name, requires):
        return dict(node_id=name, goal="定位字段", depends_on=requires,
                    read_set=[name], write_set=[],
                    checks=[dict(kind="contains", path=name, expected="tokens")])
    nodes = [node("A", []), node("B", []), node("C", ["A", "B"])]
    state = create("调查并汇总", validate(dict(nodes=nodes), root), True, None)
    events = []
    store = RuntimeStore(root, state["plan_id"], keep_open=True)
    runtime = ToolExecutor(run="replay", emit=events.append, token=CancellationToken(),
                           deadline=time.monotonic() + 60, limit=20, store=store,
                           remaining=lambda: 100000)
    step = ToolStep(BASE_TOOLS, create_handlers(config=SimpleNamespace(workdir=root)))
    model = Replay(delay)
    graph = Orchestrator(state, root, step, runtime, model, workers=workers)
    try:
        started = time.perf_counter()
        graph.record("plan_created")
        status, reason = graph.run()
        duration = (time.perf_counter() - started) * 1000
        if status != "completed" or state["attempts"] != dict(A=1, B=1, C=1):
            raise RuntimeError(reason)
        order = [(e["type"], e.get("node_id")) for e in events]
        if not all(order.index(("node_verified", key)) < order.index(("node_started", "C"))
                   for key in ("A", "B")):
            raise RuntimeError("依赖未满足")
        return duration, model.peak
    finally:
        store.close()


def main():
    parser = argparse.ArgumentParser(description="只回放调度，不调用真实模型")
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--delay-ms", type=int, default=80)
    args = parser.parse_args()
    if args.runs < 1 or not 0 <= args.delay_ms <= 10000:
        parser.error("请设置正整数轮数，每个节点延迟 0 至 10000 毫秒")
    with TemporaryDirectory() as work:
        root = Path(work)
        for name in "ABC":
            (root / name).write_text("tokens")
        samples = {1: [], 2: []}
        for i in range(args.runs):
            for count in ((1, 2) if i % 2 == 0 else (2, 1)):
                samples[count].append(trial(root, count, args.delay_ms / 1000))
    for count, results in samples.items():
        times, peaks = zip(*results)
        print(json.dumps(dict(workers=count, runs=len(times), delay_ms=args.delay_ms,
                              median_ms=round(statistics.median(times), 2),
                              p95_ms=round(sorted(times)[math.ceil(.95 * len(times)) - 1], 2),
                              peak=max(peaks))))


if __name__ == "__main__":
    main()
