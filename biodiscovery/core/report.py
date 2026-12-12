"""Human-readable views of recorded research and its sources."""
import json

from .context import estimate_request_tokens, reply_payload
from .model import request_messages
from .prompts import summary_prompt


def evidence_labels(report):
    keys = report.get("reference_ids", {}).get("E") or report["evidence"]
    return {key: f"E{number:02d}" for number, key in enumerate(keys, 1) if key in report["evidence"]}


def synthesis_context(report, manifest, output_tokens, *, exchanges=(), history=()):
    """Bound synthesis using actual observations and recent public corrections."""
    settings = manifest["model_limits"]
    system = summary_prompt()
    labels = evidence_labels(report)
    execution_labels = {key: f"X{i:02d}" for i, key in enumerate(report.get("reference_ids", {}).get("X", ()), 1)}
    context = dict(goal=report["goal"], background=manifest["background"], constraints=manifest["constraints"],
                   status=report["status"], evidence=[], recent_feedback=[], notes=[], evidence_index=[],
                   scope="Records under evidence include observations. The evidence index is an index only. "
                         "Some records may be omitted for capacity.")

    def fits():
        return (len(json.dumps(context, ensure_ascii=False)) <= manifest["context_limits"]["context_chars"]
                and estimate_request_tokens(system, [], request_messages(context)) + output_tokens
                <= settings["context_tokens"])

    if not fits():
        return None

    def add(field, item):
        context[field].append(item)
        if fits():
            return True
        context[field].pop()
        return False

    def add_feedback(item):
        if add("recent_feedback", item):
            return
        preview = dict(item)
        for field in ("text", "output"):
            if isinstance(preview.get(field), str):
                preview[field] = preview[field][:512]
        if isinstance(preview.get("facts", {}).get("output"), str):
            preview["facts"] = {**preview["facts"], "output": preview["facts"]["output"][:512]}
        if preview != item:
            add("recent_feedback", dict(preview, truncated=True))

    feedback = []
    for exchange in reversed(exchanges):
        for reply in reversed(exchange["replies"]):
            name = reply["call"]["name"]
            if name == "write_markdown" and not reply["result"]["is_error"]:
                feedback.append(dict(attribution="model", text=reply["call"]["input"]["markdown"]))
            body, _ = reply_payload(reply)
            if not isinstance(body, dict):
                continue
            if body.get("intent") in {"environment", "documentation"} or (
                body.get("execution_id") and
                (reply["result"]["is_error"] or name == "read_execution_output")
            ):
                fields = ("intent", "status", "facts", "error", "output", "text", "offset",
                          "truncated", "partial_result", "capture_incomplete")
                feedback.append(dict(attribution="recorded_tool_result", action=name,
                                     execution_id=execution_labels.get(body.get("execution_id"), body.get("execution_id")),
                                     **{field: body[field] for field in fields if field in body}))
        feedback.extend(dict(attribution="model", text=block["text"]) for block in exchange["blocks"]
                        if block["type"] == "text" and block["text"].strip())
    if not exchanges:
        feedback.extend(dict(attribution="recorded_tool_result", **item) for item in reversed(history)
                        if item.get("error") or item.get("execution_id"))

    # Give the latest correction and the newest observation space before older records.
    latest_feedback = []
    for attribution in ("recorded_tool_result", "model"):
        if item := next((entry for entry in feedback if entry["attribution"] == attribution), None):
            add_feedback(item)
            latest_feedback.append(item)
    for key, record in reversed(list(report["evidence"].items())):
        item = dict(id=labels[key], purpose=record["purpose"], scope=record["scope"],
                    partial_result=bool(record.get("partial_result")))
        facts = record["facts"]
        if ("output" not in facts and facts) or str(facts.get("output", "")).strip():
            if add("evidence", dict(item, facts=facts)):
                continue
            if isinstance(facts.get("output"), str):
                output = facts["output"]
                lower, upper = 0, len(output)
                while lower < upper:
                    size = (lower + upper + 1) // 2
                    preview = dict(item, facts=dict(output=output[:size], truncated=True))
                    if add("evidence", preview):
                        context["evidence"].pop()
                        lower = size
                    else:
                        upper = size - 1
                if lower and output[:lower].strip() and add(
                    "evidence", dict(item, facts=dict(output=output[:lower], truncated=True))
                ):
                    continue
    for note in sorted(report["research_notes"].values(),
                       key=lambda item: item["kind"] not in {"counterevidence", "limitation"}):
        if note["status"] == "active":
            add("notes", dict(kind=note["kind"], text=note["text"], attribution=note["attribution"],
                              evidence=[labels[key] for key in note["evidence_ids"] if key in labels]))
    for item in feedback:
        if item not in latest_feedback:
            add_feedback(item)
    included = {item["id"] for item in context["evidence"]}
    for key, record in reversed(list(report["evidence"].items())):
        if labels[key] not in included:
            add("evidence_index", dict(id=labels[key], purpose=record["purpose"],
                                       partial_result=bool(record.get("partial_result")), facts_included=False))
    return context
