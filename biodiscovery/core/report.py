"""Human-readable views of recorded research and its sources."""
import json

from .context import estimate_request_tokens
from .model import request_messages
from .prompts import phase_prompt

def evidence_labels(report):
    return {key: f"E{number:02d}" for number, key in enumerate(report["evidence"], 1)}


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


def synthesis_context(report, manifest, output_tokens):
    """Bound a prose-only request using existing verified records and active notes."""
    settings = manifest["model_limits"]
    system = phase_prompt("summary")
    labels = evidence_labels(report)
    context = dict(goal=report["goal"], background=manifest["background"], constraints=manifest["constraints"],
                   status=report["status"], questions=[], notes=[], evidence=[],
                   scope="Selected recorded material. Some records may be omitted to fit the request.")
    def fits():
        return (len(json.dumps(context, ensure_ascii=False)) <= manifest["context_limits"]["context_chars"]
                and estimate_request_tokens(system, [], request_messages(context)) + output_tokens
                <= settings["context_tokens"])

    if not fits():
        return None

    def add(field, item):
        context[field].append(item)
        if not fits():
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
        if not fits():
            context.pop("proposal")
    for note in sorted(report["research_notes"].values(),
                       key=lambda item: item["kind"] not in {"counterevidence", "limitation"}):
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
        if not fits():
            item.pop("facts")
    return context
