"""Check the paired offline evidence and recompute changes without provider access."""
import argparse
import json
import math
import statistics
from pathlib import Path


def check(condition, message):
    if not condition:
        raise ValueError(message)


def load(path):
    report = json.loads(path.read_text(encoding="utf-8"))
    for prefix, key in [("", "batch_ms"), ("logged_", "logged_batch_ms"), ("local_", "local_file_batch_ms")]:
        values = sorted(report[key])
        check(values and len(values) == len(report["batch_ms"]), f"Inconsistent sample count in {path}")
        check(report[prefix+"median_ms"] == statistics.median(values), f"Invalid median for {key}")
        check(report[prefix+"p95_ms"] == values[math.ceil(len(values)*.95)-1], f"Invalid p95 for {key}")
    for stage, row in report["staged"].items():
        expected = sum(row["requests"]) + sum(row["summary_inputs"])
        check(expected == row["estimated_total_input"], f"Invalid input total for stage {stage}")
    return report


def compare(folder):
    old, serial, concurrent = [load(folder / f"runtime-{name}.json") for name in ("before", "serial", "after")]
    check(serial["source_hash"] == concurrent["source_hash"], "Concurrency comparison changed source")
    check([x["workers_requested"] for x in (serial, concurrent)] == [1, 4], "Unexpected concurrency")
    for report in (serial, concurrent):
        for field in ("driver_hash", "python", "system"):
            check(old[field] == report[field], f"Comparison changed {field}")
        check(len(report["batch_ms"]) == len(old["batch_ms"]), "Unpaired sample counts")
        checks = report["compaction"]
        check(checks["cases"] == old["compaction"]["cases"] == 24, "Changed compaction fixture")
        for field in ("original_intact", "paired", "diagnostic_in_view"):
            check(checks[field] == checks["cases"], f"Compaction regression in {field}")
        check(not report["plan_files_changed"] and not report["plan_write_entered"], "Forbidden write")
        check(report["plan_read_entered"] == old["plan_read_entered"] == 4, "Lost read")
        check(report["invalid_entered"] == 0, "Invalid arguments were executed")
        for name, tools in report["inventory"].items():
            if name != "local":
                check(not tools["unbound"], f"Unbound declarations for {name}")
        for stage in ("B", "C", "D"):
            row = report["staged"][stage]
            check(all(row[k] for k in ("original_intact", "constraint_in_view", "diagnostic_in_view")),
                  f"Lost evidence at stage {stage}")

    def show(label, a, b):
        print(f"{label:40} {a:10} -> {b:10}  {(b/a-1)*100:+.2f}%")

    show("large request estimate", old["large_request_estimate"], serial["large_request_estimate"])
    baseline = old["staged"]["A"]["estimated_total_input"]
    for stage in ("B", "C", "D"):
        show("total input estimate A to "+stage, baseline, serial["staged"][stage]["estimated_total_input"])
    for key in ("median_ms", "logged_median_ms", "local_median_ms"):
        show(key+" old to default", old[key], serial[key])
        show(key+" 1 to 4 workers", serial[key], concurrent[key])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=Path(__file__).resolve().parents[1] / "docs")
    compare(parser.parse_args().dir)
