"""Human-readable views of recorded research and its sources."""
import re
from pathlib import Path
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


def report_markdown(report, manifest):
    labels = evidence_labels(report)
    title, proposal = displayed_proposal(report)
    questions = report["questions"]
    question_labels = {key: f"Q{number:02d}" for number, key in enumerate(questions, 1)}
    notes = report["research_notes"]
    names = {**labels, **question_labels, **{
        key: f"Note {number:02d}" for number, key in enumerate(notes, 1)
    }}
    names.update({item["execution_id"]: f"R{item['execution_number']:03d}" for item in report["executions"]})
    references = re.compile("|".join(re.escape(key) for key in names)) if names else None

    def prose(text):
        return references.sub(lambda match: names[match[0]], text) if references else text

    def note_lines(*kinds):
        items = []
        for note in notes.values():
            if note["status"] != "active" or note["kind"] not in kinds:
                continue
            links = evidence_links(note["evidence_ids"], labels)
            question = question_labels.get(note.get("question_id"))
            annotation = " · ".join(filter(None, (question, links or "No cited evidence")))
            text = prose(note["text"]).replace("\n", "\n  ")
            kind = note["kind"].capitalize()
            items.append(f"- **{kind}** · {text}  \n  {annotation}")
        return items

    design = manifest.get("design", {})
    lines = ["# Research report", "", f"**{report['status']}** · {prose(report['reason'])}",
             "", "## Research objective", "", report["goal"]]
    for field in ("background", "constraints"):
        if manifest.get(field):
            lines += ["", manifest[field]]
    lines += ["", "## Data overview", "",
              f"- Input format · {manifest['format'].upper()}",
              f"- Dataset file · `{Path(manifest['dataset']).name}`"]
    for field, label in (("unit_field", "Experimental unit field"), ("group_field", "Grouping field"),
                         ("batch_field", "Batch field"), ("reference", "Reference group"),
                         ("target", "Target group"), ("paired", "Paired design"),
                         ("independent_units", "Independent units")):
        if field in design:
            lines.append(f"- {label} · {design[field]}")
    lines += ["", "[Declared design](design.json) · [Run configuration](workflow.json)",
              "", "## Exploration", ""]
    for key, question in questions.items():
        lines.append(f"- **{question_labels[key]}** · {prose(question['question'])} ({question['status']})")
    by_execution = {item.get("execution_id"): key for key, item in report["evidence"].items() if "execution_id" in item}
    exploration = [item for item in report["executions"] if item["origin"] != "initialization"]
    if questions and exploration:
        lines.append("")
    for item in exploration:
        anchor = execution_anchor(item)
        number = item["execution_number"]
        key = by_execution.get(item["execution_id"])
        evidence = f" · {evidence_links([key], labels)}" if key else ""
        lines.append(f"- [R{number:03d}](research.ipynb#{anchor}) · {prose(item['purpose'])} "
                     f"· {item['status'].replace('_', ' ')}{evidence}")
    if not questions and not exploration:
        lines.append("No research questions or analysis executions were recorded.")

    lines += ["", "## Main findings", ""]
    if findings := note_lines("finding", "interpretation", "counterevidence"):
        lines += ["### Research notes", "", *findings, ""]
    model_hypothesis = follow_up = ""
    if proposal:
        interpretation, model_hypothesis, follow_up = labeled_synthesis(prose(proposal["interpretation"]))
        lines += ['<a id="model-interpretation"></a>', "", f"### {title}", "",
                  interpretation_markdown(interpretation), ""]
        if links := evidence_links(proposal["evidence"], labels):
            lines += [f"Evidence · {links}"]
    elif not findings:
        lines.append("No model findings or final interpretation were recorded. See the evidence index for recorded output.")

    lines += ["", "## Scientific hypotheses", ""]
    hypotheses = note_lines("hypothesis")
    if hypotheses:
        lines += [*hypotheses, ""]
    if model_hypothesis:
        lines += [model_hypothesis, "", "[Model interpretation and cited evidence](#model-interpretation)"]
    elif not hypotheses and proposal:
        lines.append("See the [model interpretation](#model-interpretation) for hypotheses included in the synthesis.")
    elif not hypotheses:
        lines.append("No scientific hypotheses were recorded.")

    lines += ["", "## Limitations and follow-up", ""]
    if proposal:
        lines += [prose(proposal["limitations"]), ""]
    if limitations := note_lines("limitation"):
        lines += [*limitations, ""]
    if report["open_questions"]:
        lines += ["### Open questions", "", *(
            f"- **{question_labels[key]}** · {prose(questions[key]['question'])}"
            for key in report["open_questions"]
        ), ""]
    if follow_up:
        lines += ["### Model-proposed follow-up", "", follow_up]
    elif proposal:
        lines.append("See the [model interpretation](#model-interpretation) for any follow-up proposed by the model.")
    elif not limitations and not report["open_questions"]:
        lines.append("No limitations or follow-up were recorded.")
    if report.get("cleanup_error") and report["cleanup_error"] != report["reason"]:
        lines += ["", prose(report["cleanup_error"])]

    figures = [(labels[key], record, item) for key, record in report["evidence"].items()
               for item in png_figures(record)]
    if figures:
        lines += ["", "## Figures", ""]
        for number, (label, record, item) in enumerate(figures, 1):
            caption = f"Figure {number}"
            lines += [figure_markdown(item, caption), "",
                      f"**{caption}** · {prose(record['purpose'])} · [{label}](#evidence-{label.lower()})", ""]
    if labels:
        lines += ["", "## Evidence index", ""]
    for key, record in report["evidence"].items():
        label = labels[key]
        links = []
        if "execution_number" in record:
            links.append(f"[Notebook](research.ipynb#{execution_anchor(record)})")
        if "script" in record:
            links.append(f"[R script]({quote(record['script'])})")
        if path := record.get("transcript") or record.get("artifact"):
            links.append(f"[Recorded output]({quote(path)})")
        links.extend(f"[{file['name']}]({quote(file['path'])})" for file in record.get("files", []))
        links_text = " · ".join(links)
        scope = " · Partial output before an R error" if record.get("partial_result") else ""
        lines.append(f'- <a id="evidence-{label.lower()}"></a>**{label}** · {prose(record["purpose"])}'
                     + scope
                     + (f" · {links_text}" if links_text else ""))
    lines += ["", "[Research notebook](research.ipynb) · [Machine-readable report](report.json)"]
    return "\n".join(lines) + "\n"
