"""Summarize observed execution and retrieval metrics from a BioDiscoveryAgent run."""
import argparse
from collections import Counter
import json
from pathlib import Path


def jsonl(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def result_body(result):
    content = result["content"]
    if isinstance(content, list):
        content = next(block["text"] for block in content if block["type"] == "text")
    return json.loads(content)


def evaluate(root):
    rows = jsonl(root / "tool_calls.jsonl") if (root / "tool_calls.jsonl").exists() else []
    turns = jsonl(root / "model_turns.jsonl") if (root / "model_turns.jsonl").exists() else []
    report = json.loads((root / "report.json").read_text(encoding="utf-8"))
    usage = json.loads((root / "usage.json").read_text(encoding="utf-8"))
    executions, actual, output_pages, output_targets = Counter(), Counter(), Counter(), Counter()
    empty_pages = 0
    for row in rows:
        call, result = row["call"], row["result"]
        tool = call["name"]
        body = result_body(result)
        executions[f"{tool}:{'error' if result['is_error'] else 'ok'}"] += 1
        if tool in {"run_skill", "execute_r"} and isinstance(body, dict) and body.get("execution_id"):
            actual[f"{tool}:{'error' if result['is_error'] else 'ok'}"] += 1
        if tool == "read_execution_output" and isinstance(body, dict):
            args = call["input"]
            page = (body.get("execution_id"), body.get("output_source"), args.get("offset", 0),
                    args.get("limit") or body.get("next_offset", 0))
            output_pages[page] += 1
            output_targets[args.get("execution_id", "unknown")] += 1
            empty_pages += not bool(body.get("text", "").strip())
    tokens = {
        key: sum((entry or {}).get(key, 0) or 0 for entry in usage["responses"])
        for key in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    }
    truncations = sum(row["kind"] == "response" and row["payload"].get("stop_reason") == "max_tokens"
                      for row in turns)
    response_turn = {
        block["id"]: row["turn"] for row in turns if row["kind"] == "response"
        for block in row["payload"].get("content", []) if block["type"] == "tool_use"
    }
    retrieval_turns = {
        response_turn[row["call"]["id"]] for row in rows
        if row["call"]["name"] == "read_execution_output" and row["call"]["id"] in response_turn
    }
    output_read_turn_tokens = sum(
        sum(row["payload"].get("usage", {}).get(key, 0) or 0 for key in ("input_tokens", "output_tokens"))
        for row in turns if row["kind"] == "response" and row["turn"] in retrieval_turns
    )
    harness_calls = Counter(
        block["name"] for row in turns if row["kind"] == "response"
        for block in row["payload"].get("content", [])
        if block["type"] == "tool_use" and block["name"] in {
            "write_todos", "read_file", "write_file", "edit_file", "ls", "glob", "grep", "task",
        }
    )
    return dict(
        harness=json.loads((root / "workflow.json").read_text(encoding="utf-8")).get("harness", "v5"),
        runtime_context_tools=dict(sorted(harness_calls.items())),
        run=root.name, model=usage["model"], status=report["status"], model_requests=usage["calls"],
        tokens=tokens, truncated_responses=truncations, tool_calls=dict(sorted(executions.items())),
        calls_with_execution_id=dict(sorted(actual.items())), output_reads=sum(output_pages.values()),
        output_reads_by_target=dict(output_targets), output_read_turn_tokens=output_read_turn_tokens,
        exact_page_repeats=sum(count - 1 for count in output_pages.values()), empty_pages=empty_pages,
        evidence=len(report["evidence"]), notes=len(report["research_notes"]),
        summary_status=(report.get("summary") or {}).get("status"),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path, nargs="+")
    args = parser.parse_args()
    print(json.dumps([evaluate(run) for run in args.runs], ensure_ascii=False, indent=2))
