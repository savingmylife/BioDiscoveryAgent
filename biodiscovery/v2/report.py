"""Human-readable views of recorded research and its sources."""
import json
import re
from urllib.parse import quote


def evidence_labels(report):
    return {key: f"E{number:02d}" for number, key in enumerate(report["evidence"], 1)}


def evidence_links(keys, labels):
    links = [f"[{labels[key]}](#evidence-{labels[key].lower()})" for key in keys if key in labels]
    if any(key not in labels for key in keys):
        links.append("evidence record unavailable")
    return ", ".join(links)


def displayed_proposal(report):
    for field, label in (
        ("accepted_proposal", "Reviewed model interpretation"),
        ("unreviewed_proposal", "Unreviewed model interpretation"),
        ("pending_proposal", "Model proposal awaiting approval"),
        ("returned_proposal", "Model proposal returned for analysis"),
    ):
        if proposal := report.get(field):
            return label, proposal
    return None, None


def execution_anchor(record):
    return f"execution-{record['execution_number']:03d}"


def png_figures(record):
    return [item for item in record.get("files", []) if item.get("media_type") == "image/png"]


def figure_markdown(item, caption):
    return f"![{caption}]({quote(item['path'])})"


def interpretation_markdown(text):
    # Recover paragraph breaks in an explicitly numbered inline model narrative.
    if re.search(r"^\s*(?:#|```|~~~)", text, re.MULTILINE):
        return text
    markers = list(re.finditer(r"(?<!\d)\(([1-9]\d*)\)[ \t]+", text))
    if len(markers) < 2 or [int(match[1]) for match in markers] != list(range(1, len(markers) + 1)):
        return text
    paragraphs = [text[:markers[0].start()].strip()]
    for index, marker in enumerate(markers):
        end = markers[index + 1].start() if index + 1 < len(markers) else len(text)
        paragraphs.append(text[marker.start():end].strip())
    return "\n\n".join(part for part in paragraphs if part)


def labeled_synthesis(text):
    """Lift an explicitly labeled final hypothesis and recommendation into their sections."""
    if "\n" in text:
        return text, "", ""
    match = re.search(
        r"(?:^|(?<=。))(?P<hypothesis>[^\n。；：:]{0,24}假设[：:][^\n]+?)；(?P<follow_up>建议[^\n]+)$",
        text,
    )
    if match is None or not text[:match.start()].strip():
        return text, "", ""
    return text[:match.start()].rstrip(), match["hypothesis"], match["follow_up"]


def narrative_label(goal, english, chinese):
    return chinese if re.search(r"[\u3400-\u9fff]", goal) and not re.search(r"[\u3040-\u30ff]", goal) else english


def synthesis_context(report, manifest):
    """Bound a prose-only request using existing verified records and active notes."""
    settings = manifest["model_limits"]
    output_tokens = min(settings["output_tokens"], 4096)
    capacity = min(manifest["context_limits"]["context_chars"], settings["context_tokens"] - output_tokens - 1024)
    labels = evidence_labels(report)
    context = dict(goal=report["goal"], background=manifest["background"], constraints=manifest["constraints"],
                   status=report["status"], questions=[], notes=[], evidence=[],
                   scope="Selected recorded material. Some records may be omitted to fit the request.")
    if len(json.dumps(context, ensure_ascii=False)) > capacity:
        return None, output_tokens

    def add(field, item):
        context[field].append(item)
        if len(json.dumps(context, ensure_ascii=False)) > capacity:
            context[field].pop()

    questions = report["questions"]
    for key in dict.fromkeys([*report["open_questions"], *questions]):
        item = questions[key]
        add("questions", dict(question=item["question"], status=item["status"]))
    review_state, proposal = displayed_proposal(report)
    if proposal:
        context["proposal"] = dict(review_state=review_state, interpretation=proposal["interpretation"],
                                   limitations=proposal["limitations"],
                                   evidence=[labels[key] for key in proposal["evidence"] if key in labels])
        if len(json.dumps(context, ensure_ascii=False)) > capacity:
            context.pop("proposal")
    for note in report["research_notes"].values():
        if note["status"] == "active":
            add("notes", dict(kind=note["kind"], text=note["text"],
                              evidence=[labels[key] for key in note["evidence_ids"] if key in labels]))
    included = []
    for key, record in reversed(list(report["evidence"].items())):
        size = len(context["evidence"])
        add("evidence", dict(id=labels[key], purpose=record["purpose"], scope=record["scope"],
                             partial_result=bool(record.get("partial_result"))))
        if len(context["evidence"]) > size:
            included.append((context["evidence"][-1], record["facts"]))
    for item, facts in included:
        item["facts"] = facts
        if len(json.dumps(context, ensure_ascii=False)) > capacity:
            item.pop("facts")
    return context, output_tokens


def synthesis_markdown(report):
    def label(english, chinese):
        return narrative_label(report["goal"], english, chinese)

    labels = evidence_labels(report)
    title, proposal = displayed_proposal(report)
    proposal_labels = {
        "Reviewed model interpretation": "经模型评审的解读",
        "Unreviewed model interpretation": "未经评审的模型解读",
        "Model proposal awaiting approval": "待评审的模型解读",
        "Model proposal returned for analysis": "退回补充分析的模型解读",
    }
    notes = report["research_notes"]
    note_labels = {"finding": "发现", "interpretation": "解释", "counterevidence": "反证",
                   "hypothesis": "假设", "limitation": "局限"}
    question_labels = {key: f"Q{number:02d}" for number, key in enumerate(report["questions"], 1)}

    def refs(keys):
        return evidence_links(keys, labels) if keys else label("No cited evidence", "无证据引用")

    def note_lines(*kinds):
        return [
            f"- **{label(note['kind'].capitalize(), note_labels[note['kind']])}** · "
            + note["text"].replace("\n", "\n  ") + "  \n  " + refs(note["evidence_ids"])
            for note in notes.values() if note["status"] == "active" and note["kind"] in kinds
        ]

    lines = [f"## {label('Research synthesis', '研究总结')}", "", f"**{report['status']}** · {report['reason']}"]
    if report.get("cleanup_error") and report["cleanup_error"] != report["reason"]:
        lines += ["", report["cleanup_error"]]

    summary = report.get("summary", {})
    if summary.get("status") == "completed":
        visible_ids = set(summary["evidence"])
        text = re.sub(r"(?<![\w#-])(?:\[)?(E[0-9]+)(?:\])?(?![\w(-])",
                      lambda match: f"[{match[1]}](#evidence-{match[1].lower()})"
                      if match[1] in visible_ids else match[0], summary["text"])
        lines += ["", f"### {label('Model summary after budget exhaustion', '预算耗尽后的模型总结')}", "", text]
    elif summary:
        lines += ["", label("The separate summary was unavailable. The recorded research is listed below.",
                            "独立总结未生成。以下为已记录的研究内容。")]

    lines += ["", f"### {label('Main findings and interpretation', '主要发现与生物学解释')}", ""]
    findings = note_lines("finding", "interpretation", "counterevidence")
    lines += findings
    hypothesis = follow_up = ""
    if proposal:
        interpretation, hypothesis, follow_up = labeled_synthesis(proposal["interpretation"])
        lines += ["", '<a id="model-interpretation"></a>', "", f"#### {label(title, proposal_labels[title])}", "",
                  interpretation_markdown(interpretation), "", refs(proposal["evidence"])]
    elif not findings and summary.get("status") != "completed":
        lines.append(label("No model interpretation was recorded. See the evidence below.",
                           "未记录模型解读。实际计算输出见下方证据。"))

    hypotheses = note_lines("hypothesis")
    if hypothesis or hypotheses:
        lines += ["", f"### {label('Scientific hypotheses', '科学假设')}", "", *hypotheses]
        if hypothesis:
            lines += [hypothesis, "", refs(proposal["evidence"])]

    lines += ["", f"### {label('Limitations and open questions', '局限与未解决问题')}", ""]
    if proposal:
        lines += [proposal["limitations"], ""]
    limitations = note_lines("limitation")
    lines += limitations
    for key in report["open_questions"]:
        lines.append(f"- **{question_labels[key]}** · {report['questions'][key]['question']}")
    if follow_up:
        lines += ["", f"#### {label('Model-proposed follow-up', '模型提出的后续方向')}", "", follow_up]
    if not (proposal or limitations or report["open_questions"]) and summary.get("status") != "completed":
        lines.append(label("No limitations or open questions were recorded.", "未记录局限或未解决问题。"))

    if labels:
        lines += ["", '<a id="evidence-index"></a>', "", f"### {label('Evidence index', '证据索引')}", ""]
    for key, record in report["evidence"].items():
        evidence = labels[key]
        links = []
        if "execution_number" in record:
            links.append(f"[{label('Analysis cell', '分析单元')}](#{execution_anchor(record)})")
        if "script" in record:
            links.append(f"[R {label('script', '脚本')}]({quote(record['script'])})")
        if path := record.get("transcript") or record.get("artifact"):
            links.append(f"[{label('Recorded output', '原始输出')}]({quote(path)})")
        links.extend(f"[{item['name']}]({quote(item['path'])})" for item in record.get("files", []))
        scope = label(" · Partial output before an R error", " · R 报错前的部分输出") if record.get("partial_result") else ""
        lines.append(f'- <a id="evidence-{evidence.lower()}"></a>**{evidence}** · {record["purpose"]}'
                     + scope + (" · " + " · ".join(links) if links else ""))
    lines += ["", f"[{label('Machine-readable report', '机器可读报告')}](report.json)"]
    return "\n".join(lines)
