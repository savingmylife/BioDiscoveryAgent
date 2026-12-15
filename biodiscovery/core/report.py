"""Human-readable views of recorded research and its sources."""
import json
import re

from .context import estimate_request_tokens, reply_payload
from .literature import citation
from .model import request_messages
from .prompts import summary_prompt


def evidence_labels(report):
    keys = report.get("reference_ids", {}).get("E") or report["evidence"]
    return {key: f"E{number:02d}" for number, key in enumerate(keys, 1) if key in report["evidence"]}


def numbered(report, prefix):
    return {key: f"{prefix}{i:02d}" for i, key in enumerate(report.get("reference_ids", {}).get(prefix, []), 1)}


def ordered_notes(report):
    """Keep creation order and repair reversed numbering in older reports."""
    entries = [entry for entry in report["research_notes"].items() if entry[1]["status"] == "active"]
    for prefix in ("N", "L"):
        order = numbered(report, prefix)
        positions = [i for i, (key, _) in enumerate(entries) if key in order]
        ranks = {key: i for i, key in enumerate(order)}
        ordered = sorted((entries[i] for i in positions), key=lambda entry: ranks[entry[0]])
        for i, entry in zip(positions, ordered):
            entries[i] = entry
    return entries


def synthesis_context(report, manifest, output_tokens, *, exchanges=(), history=()):
    """Bound synthesis using actual observations and recent public corrections."""
    settings = manifest["model_limits"]
    system = summary_prompt()
    labels = evidence_labels(report)
    execution_labels = numbered(report, "X")
    note_labels = numbered(report, "N")
    context = dict(goal=report["goal"], background=manifest["background"], constraints=manifest["constraints"],
                   status=report["status"], stop_reason=report.get("reason"), evidence=[], recent_feedback=[], notes=[], evidence_index=[],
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

    def add_feedback(item, *, preview_only=False):
        if not preview_only and add("recent_feedback", item):
            return
        preview = dict(item)
        for field in ("text", "output", "message", "error"):
            if isinstance(preview.get(field), str):
                preview[field] = preview[field][:512]
        if isinstance(preview.get("facts", {}).get("output"), str):
            preview["facts"] = {**preview["facts"], "output": preview["facts"]["output"][:512]}
        if preview != item:
            preview["truncated"] = True
        add("recent_feedback", preview)

    active_notes = ordered_notes(report)
    stored_text = {note["text"].strip() for _, note in active_notes}
    feedback = []
    for exchange in reversed(exchanges):
        for reply in reversed(exchange["replies"]):
            name = reply["call"]["name"]
            if name == "write_markdown" and not reply["result"]["is_error"]:
                text = reply["call"]["input"]["markdown"]
                if text.strip() not in stored_text:
                    feedback.append(dict(attribution="model", text=text))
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
                        if block["type"] == "text" and block["text"].strip()
                        and block["text"].strip() not in stored_text)
    if not exchanges:
        feedback.extend(dict(attribution="recorded_tool_result", **item) for item in reversed(history)
                        if item.get("error") or item.get("execution_id"))

    # Seed corrections, counterevidence and several observations before expanding
    # any one record. A verbose newest result must not consume the entire view.
    latest_feedback = []
    for attribution in ("recorded_tool_result", "model"):
        if item := next((entry for entry in feedback if entry["attribution"] == attribution), None):
            add_feedback(item, preview_only=True)
            latest_feedback.append(item)

    external = {key: f"L{i:02d}" for i, key in enumerate(report.get("reference_ids", {}).get("L", []), 1)}
    notes = []
    for key, note in active_notes:
        notes.append(dict(kind=note["kind"], text=note["text"], attribution=note["attribution"],
                          **({"literature_id": external[key], "source": note["literature"],
                              "basis": note["basis"], "impact": note["impact"]} if key in external else {}),
                          note_id=note_labels.get(key),
                          note_ids=note.get("note_ids", []),
                          literature_ids=note.get("literature_ids", []),
                          evidence=[labels[key] for key in note["evidence_ids"] if key in labels]))
    critical = [note for note in notes if note["kind"] in {"counterevidence", "limitation"}]
    for note in critical:
        preview = {**note, "text": note["text"][:512]}
        if preview != note:
            preview["truncated"] = True
        add("notes", preview)

    observations = {}
    cited = {label for note in critical for label in note["evidence"]}
    records = sorted(reversed(list(report["evidence"].items())), key=lambda entry: labels[entry[0]] not in cited)
    for key, record in records:
        if "claim" in record:
            add("evidence", dict(id=labels[key], kind=record["kind"], claim=record["claim"],
                                 execution_ids=[execution_labels.get(i, i) for i in record["execution_ids"]],
                                 related_ids=[labels.get(i, external.get(i, i)) for i in record.get("related_ids", [])]))
            continue
        item = dict(id=labels[key], purpose=record["purpose"], scope=record["scope"],
                    partial_result=bool(record.get("partial_result")))
        if provenance := record.get("provenance"):
            item["provenance"] = provenance
        facts = record["facts"]
        if ("output" not in facts and facts) or str(facts.get("output", "")).strip():
            output = facts.get("output")
            preview = facts
            if isinstance(output, str) and len(output) > 512:
                preview = dict(output=output[:512], truncated=True)
            elif not isinstance(output, str) and len(serialized := json.dumps(facts, ensure_ascii=False)) > 512:
                preview = dict(json_excerpt=serialized[:512], truncated=True)
            if add("evidence", dict(item, facts=preview)):
                observations[item["id"]] = facts
    for note in notes:
        if note["kind"] not in {"counterevidence", "limitation"}:
            add("notes", note)
    positions = {(note.get("literature_id"), note.get("note_id")): i for i, note in enumerate(notes)}
    context["notes"].sort(key=lambda note: positions.get((note.get("literature_id"), note.get("note_id")), 0))
    for item in feedback:
        if item not in latest_feedback:
            add_feedback(item)
    included = {item["id"] for item in context["evidence"]}
    for key, record in reversed(list(report["evidence"].items())):
        if labels[key] not in included:
            add("evidence_index", dict(id=labels[key], purpose=record.get("purpose", record.get("claim", "")),
                                       partial_result=bool(record.get("partial_result")), facts_included=False))
    for item in context["evidence"]:
        if "facts" not in item:
            continue
        preview = item["facts"]
        item["facts"] = observations[item["id"]]
        if not fits():
            item["facts"] = preview
    return context


def markdown_report(report):
    """Render recorded interpretations with links to the original computational evidence."""
    lines = ["# 研究报告", "", report["goal"], "", f"运行状态 · {report['status']}", ""]
    conclusion = report.get("conclusion") or {}
    summary = report.get("summary") or {}
    notes = ordered_notes(report)
    draft = next((note["text"] for _, note in reversed(notes) if note.get("origin") == "write_markdown"), "")
    labels = evidence_labels(report)
    external = numbered(report, "L")
    note_labels = numbered(report, "N")
    executions = numbered(report, "X")
    narrative = conclusion.get("interpretation") or (summary["text"] if summary.get("status") == "completed" else draft)

    def section(heading, entries):
        if entries:
            lines.extend([f"## {heading}", "", *entries, ""])

    def basis(note):
        refs = [labels[key] for key in note["evidence_ids"] if key in labels]
        return ", ".join(dict.fromkeys([*refs, *note.get("literature_ids", []), *note.get("note_ids", [])]))

    def note_text(note):
        refs = basis(note)
        return note["text"] + (f"（依据：{refs}）" if refs else "")

    if conclusion:
        section("核心发现与推演", [narrative])
    elif summary.get("status") == "completed":
        lines.extend([narrative, ""])
    else:
        lines.extend([report["reason"], "", "本次运行尚无最终科研结论。", ""])
        if draft:
            section("阶段性研究推演", [draft])
        else:
            section("当前观察与检验", [note_text(note) + "\n" for _, note in notes
                    if note["kind"] not in {"hypothesis", "limitation", "question"} and "literature" not in note])

    figures = {}
    for key, label in labels.items():
        record = report["evidence"][key]
        for entry in record.get("artifacts", record.get("files", [])):
            if entry.get("media_type", "").startswith("image/") and entry["path"] not in narrative:
                figure = figures.setdefault(entry["path"], (entry["name"], []))
                if label not in figure[1]:
                    figure[1].append(label)
    section("关键诊断图", [f"- [{name}]({path})（{', '.join(refs)}）"
                           for path, (name, refs) in figures.items()])

    if conclusion:
        section("可检验假说", [f"- {text}" for text in conclusion.get("hypotheses", [])])
        section("局限性", [conclusion["limitations"]])
        section("未解问题与下一步验证", [f"- {text}" for text in conclusion.get("unresolved_questions", [])])
    elif not narrative:
        section("可检验假说", [f"- {note_text(note)}" for _, note in notes if note["kind"] == "hypothesis"])
        section("局限性", [f"- {note_text(note)}" for _, note in notes if note["kind"] == "limitation"])
        section("未解问题与下一步验证", [f"- {note_text(note)}" for _, note in notes if note["kind"] == "question"])

    if notes:
        lines.extend(["## 研究笔记与来源索引", ""])
        for key, note in notes:
            label = note_labels.get(key, external.get(key))
            title = "外部知识" if "literature" in note else "科研笔记"
            tag = f" {label}" if label else ""
            refs = basis(note)
            lines.append(f"- **{title}{tag} · {note['kind']}**" + (f"　依据：{refs}" if refs else ""))
            if "literature" in note:
                if not narrative:
                    lines.append(f"  {note['text']}")
                lines.extend("  " + line for line in citation(note["literature"]).splitlines())
        lines.append("")
    if not narrative and any(
            "claim" not in item for item in report["evidence"].values()):
        lines.extend(["## 最近的已归档计算输出", ""])
        for key in list(labels)[-4:]:
            item = report["evidence"][key]
            output = item.get("facts", {}).get("output")
            if isinstance(output, str) and output.strip():
                excerpt = output[:1600]
                fence = "~" * max(3, 1 + max(map(len, re.findall(r"~+", excerpt)), default=0))
                partial = "（执行失败前的部分输出）" if item.get("partial_result") else ""
                lines.extend([f"### {labels[key]} {partial}".rstrip(), "", fence, excerpt, fence, ""])
                if len(output) > len(excerpt) or item["facts"].get("truncated"):
                    lines.extend(["预览已截断，完整记录见下方证据链接。", ""])
    lines.extend(["## 精选计算证据", ""])
    for key, label in labels.items():
        item = report["evidence"][key]
        if "claim" in item:
            links = ", ".join(f"[{executions.get(source['execution_id'], source['execution_id'])}]"
                              f"({source['artifact']})" for source in item["executions"])
            lines.extend([f"- **{label} · {item['kind']}** {item['claim']}", f"  支撑执行：{links}"])
            files = [f for f in item.get("artifacts", []) if f["path"] not in figures and f["path"] not in narrative]
            if files:
                lines.append("  产物：" + ", ".join(f"[{f['name']}]({f['path']})" for f in files))
            if related := item.get("related_ids"):
                lines.append("  相关证据：" + ", ".join(labels.get(i, external.get(i, i)) for i in related))
            continue
        partial = "（部分结果）" if item.get("partial_result") else ""
        exploratory = "（自定义 R 探索）" if item.get("provenance", {}).get("path") == "custom_r" else ""
        lines.append(f"- [{label}]({item['artifact']}) {partial}{exploratory}{item['purpose']}")
    lines.extend(["", "[研究 Notebook](research.ipynb) · [结构化报告](report.json)", ""])
    return "\n".join(lines)
