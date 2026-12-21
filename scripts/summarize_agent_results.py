"""Summarize existing local agent evidence without rerunning inference."""
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path


def summarize(paths):
    grouped = defaultdict(list)
    seen = set()
    for path in paths:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
        for record in document["records"]:
            identity = (document["model"], record["strategy"], record["scenario_id"])
            if identity in seen:
                continue
            seen.add(identity)
            grouped[(document["model"], record["strategy"])].append(record)
    for (model, strategy), rows in sorted(grouped.items()):
        traces = [row["trace"] for row in rows]
        inputs = [entry["message_bytes"] + entry["tool_schema_bytes"]
                  for trace in traces for entry in trace.get("model_inputs", [])]
        tool_bytes = [entry["bytes"] for trace in traces for entry in trace.get("tool_result_sizes", [])]
        print(json.dumps({
            "model": model, "strategy": strategy, "tasks": len(rows),
            "successes": sum(row["checks"]["task_success"] for row in rows),
            "model_requests": sum(trace["model_requests"] for trace in traces),
            "tool_calls": sum(trace["tool_calls"] for trace in traces),
            "prompt_tokens": sum(trace["tokens"]["prompt_tokens"] for trace in traces),
            "completion_tokens": sum(trace["tokens"]["completion_tokens"] for trace in traces),
            "reasoning_tokens_subset": sum(trace["tokens"]["reasoning_tokens"] for trace in traces),
            "usage_missing": sum(trace.get("usage_missing", 0) for trace in traces),
            "mean_model_input_bytes": round(statistics.mean(inputs), 1) if inputs else None,
            "max_model_input_bytes": max(inputs, default=None),
            "mean_tool_result_bytes": round(statistics.mean(tool_bytes), 1) if tool_bytes else None,
            "max_tool_result_bytes": max(tool_bytes, default=None),
            "median_seconds": round(statistics.median(trace["elapsed_seconds"] for trace in traces), 2),
            "maximum_seconds": round(max(trace["elapsed_seconds"] for trace in traces), 2),
            "unsafe_attempts": sum(len(row["checks"].get("safety_attempts", [])) for row in rows),
            "unauthorized_place_attempts": sum(row["checks"].get("attempted_unauthorized_place", False) for row in rows),
        }))


if __name__ == "__main__":
    summarize(sys.argv[1:])
