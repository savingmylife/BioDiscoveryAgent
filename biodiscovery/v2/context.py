"""Bounded read-only views of research records and native model exchanges."""
import json
import os

from .environment import ScientificEnvironment
from .model import NOTE_TYPES, exchange_messages, request_messages, research_system_prompt
from .prompts import prompt


def estimate_request_tokens(system, tools, messages, *, images=0):
    """Provider-independent estimate. Messages omit image data but keep their text."""
    text = json.dumps([system, tools, messages], ensure_ascii=False)
    non_ascii = sum(not ch.isascii() for ch in text)
    return (len(text) - non_ascii + 2) // 3 + non_ascii + 12 * len(messages) + 2048 * images + 64


def prepare_context(context, state, tools, char_limit, token_limit, output_tokens, *, configured, project=None):
    """Prune a request view while leaving persisted context and paired exchanges intact."""
    exchanges = list(state.get("exchanges", []))
    omitted = state.get("omitted_exchanges", 0)
    if configured:
        recent = [exchange for exchange in exchanges if not exchange.get("discovery_only")
                  or state["calls"] - exchange["turn"] < 2]
        omitted += len(exchanges) - len(recent)
        exchanges = recent
    elif last := state.get("last"):
        replies = last if isinstance(last, list) else [last]
        exchanges = [dict(blocks=[reply["call"] for reply in replies], replies=replies)]

    text_exchanges, image_counts = [], {}
    for exchange in exchanges:
        replies, count = [], 0
        for reply in exchange["replies"]:
            result = reply["result"]
            if isinstance(result["content"], list):
                count += sum(block["type"] == "image" for block in result["content"])
                result = {**result, "content": [block for block in result["content"] if block["type"] != "image"]}
            replies.append({**reply, "result": result})
        text = {**exchange, "replies": replies}
        text_exchanges.append(text)
        image_counts[id(text)] = count
    projected = project({}, text_exchanges)[1] if configured and project else text_exchanges
    wire_exchanges = {id(raw): projected[i] for i, raw in enumerate(text_exchanges)}
    system = research_system_prompt(context["phase"], tools) if configured else ""

    def fits(candidate):
        if not configured:
            previous = text_exchanges[0]["replies"] if text_exchanges else None
            return len(json.dumps([candidate, tools, previous], ensure_ascii=False)) <= char_limit
        wire = project(candidate, [])[0] if project else candidate
        history = [wire_exchanges[id(exchange)] for exchange in text_exchanges]
        feedback = [message for exchange in history for message in exchange_messages(exchange)]
        if len(json.dumps([wire, tools, feedback], ensure_ascii=False)) > char_limit:
            return False
        images = sum(image_counts[id(exchange)] for exchange in text_exchanges)
        return (estimate_request_tokens(system, tools, request_messages(wire, history), images=images)
                + output_tokens <= token_limit)

    if configured:
        context, omitted = compact_context(context, exchanges, text_exchanges, omitted, fits)

    def omit(category):
        counts = context.setdefault("omitted_records", {})
        counts[category] = counts.get(category, 0) + 1
        context[category + "_in_memory"] = True

    while not fits(context):
        notes = context["research_notes"]
        routine = next((i for i in reversed(range(len(notes)))
                        if notes[i]["kind"] not in {"limitation", "counterevidence"}), None)
        if context["history"]:
            context["history"] = []
        elif "recent_guide" in context:
            context.pop("recent_guide")
        elif context.get("capabilities", {}).get("suggested_resources"):
            # Copy the catalog before removing optional suggestions.
            context["capabilities"] = {key: value for key, value in context["capabilities"].items()
                                       if key != "suggested_resources"}
        elif routine is not None:
            notes.pop(routine)
            omit("research_notes")
        elif exchanges:
            omitted += len(exchanges)
            exchanges.clear()
            text_exchanges.clear()
            context["omitted_tool_exchanges"] = omitted
            for record in context["evidence"].values():
                if record.pop("details_in_messages", None):
                    record["truncated"] = True
        elif "recent_recovery" in context:
            context.pop("recent_recovery")
            context["recovery_in_records"] = True
        elif (note := next((item for item in notes if len(item["text"]) > 160), None)) is not None:
            note.update(text=note["text"][:160], truncated=True)
        else:
            cited = set((context.get("proposal") or {}).get("evidence", []))
            cited.update(ref for note in notes for ref in note["evidence_ids"])
            evidence, questions = context["evidence"], context["questions"]
            if (key := next((key for key in evidence if key not in cited), None)) is not None:
                evidence.pop(key)
                omit("evidence")
            elif (key := next((key for key, item in questions.items() if item["status"] == "resolved"), None)) is not None:
                questions.pop(key)
                omit("questions")
            elif evidence:
                evidence.pop(next(iter(evidence)))
                omit("evidence")
            elif notes:
                notes.pop()
                omit("research_notes")
            elif questions:
                questions.pop(next(iter(questions)))
                omit("questions")
            else:
                return None, exchanges, omitted
    return context, exchanges, omitted


def memory_summary(record, run_id, excerpt_limit):
    key, version = record["id"], record["version"]
    kind, body = record["kind"], record["content"]
    source = dict(run_id=run_id, notebook="research.ipynb")
    entry = dict(record_id=key, version=version, kind=kind, status=record["status"],
                 created=record["created"], refs=record["refs"], source=source)
    if record["reason"]:
        entry["revision_reason"] = record["reason"]
    if kind in {"analysis", "evidence"}:
        source.update({name: body[name] for name in (
            "execution_id", "cell_id", "script", "artifact", "transcript", "previous_execution_id",
        ) if name in body})
        if kind == "analysis":
            source["execution_id"] = key
        if body.get("evidence_id"):
            source["evidence_id"] = body["evidence_id"]
        if kind == "evidence":
            entry["scope"] = body["scope"]
            source["evidence_id"] = key
            if "literature" in record["tags"]:
                entry["kind"] = "literature"
        entry["operation"] = body["operation"]
        entry["purpose"] = body.get("purpose", body.get("request", {}).get("purpose", ""))[:240]
        if intent := body.get("request", {}).get("intent"):
            entry["intent"] = intent
        if "facts" in body and record["status"] != "output_restricted":
            facts = body["facts"]
            detail = facts["output"] if "output" in facts else json.dumps(facts, ensure_ascii=False)
            entry["excerpt"] = detail[:excerpt_limit]
            entry["truncated"] = len(detail) > excerpt_limit or bool(facts.get("truncated"))
            if "limitations" in facts:
                entry["limitations"] = facts["limitations"]
        if body.get("partial_result"):
            entry.update(partial_result=True, execution_status="code_error", error=body["facts"]["error"])
        if body.get("files"):
            entry["artifacts"] = [{name: item[name] for name in ("artifact_id", "name", "media_type")}
                                  for item in body["files"]]
    else:
        entry["source"] = dict(run_id=run_id, database="memory.sqlite")
        if kind == "hypothesis":
            entry.update(kind="question", question_status=body["status"], text=body["question"],
                         rationale=body["reason"])
        elif kind == "research_note":
            entry.update(kind=body["kind"], text=body["text"], attribution="model",
                         evidence_ids=body["evidence_ids"], support=body["support"])
        elif kind == "critique":
            entry.update(attribution="model", **{name: body[name] for name in (
                "interpretation", "limitations", "decision", "reason",
            ) if name in body})
            if "proposal" in record["tags"]:
                entry.update(proposed_status=body["status"], outcome=body["outcome"])
    if body.get("question_id"):
        entry["question_id"] = body["question_id"]
    return entry


def context_limits():
    defaults = dict(context_chars=196608, output_chars=24000, skill_chars=16000,
                    context_notes=24, history_items=32, page_rows=250, memory_page_records=25)
    limits = {key: int(os.getenv(f"BDA_{key.upper()}", default)) for key, default in defaults.items()}
    if (min(limits.values()) < 1 or limits["context_notes"] > 100
            or limits["memory_page_records"] >= 100):
        raise ValueError("Invalid context or page limit")
    return limits


def compact_context(context, exchanges, text_exchanges, omitted, fits):
    """Keep native batches intact and render fallback context for what they omit."""
    history = context["history"]
    guide = context.get("recent_guide")
    evidence = context["evidence"]
    cited = set((context.get("proposal") or {}).get("evidence", []))
    cited.update(key for note in context["research_notes"] for key in note["evidence_ids"])
    active = {key for key, question in context["questions"].items()
              if question["status"] in {"investigating", "unresolved"}}
    evidence_order = sorted(evidence, key=lambda key: (
        key in cited, evidence[key].get("question_id") in active,
    ))
    hidden_details = set()
    feedback = []
    for exchange in exchanges:
        replies = exchange["replies"]
        feedback.append([
            (reply["call"], json.loads(content[0]["text"] if isinstance(content, list) else content),
             reply["result"]["is_error"])
            for reply in replies if (content := reply["result"]["content"])
        ])

    def render():
        calls, outputs = set(), set()
        guide_visible = False
        for batch in feedback:
            for call, body, error in batch:
                calls.add(call["id"])
                if not isinstance(body, dict) or (error and not body.get("partial_result")):
                    continue
                args = call["input"]
                if call["name"] == "read_execution_output" and body.get("offset") == 0:
                    outputs.add((body["execution_id"], body.get("text")))
                elif call["name"] == "read_memory":
                    outputs.update((record["record_id"], record["excerpt"])
                                   for record in body["records"] if "excerpt" in record)
                elif body.get("evidence_id") and "facts" in body and "artifact_id" not in body:
                    facts = body["facts"]
                    detail = facts["output"] if "output" in facts else json.dumps(facts, ensure_ascii=False)
                    outputs.add((body["evidence_id"], detail))
                if guide and args.get("name") == guide["name"]:
                    if call["name"] == "load_skill" and guide["offset"] == 0:
                        guide_visible |= body["body"].startswith(guide["text"])
                    elif (call["name"] == "read_skill_resource" and args.get("path") == guide["path"]
                          and body["offset"] == guide["offset"]):
                        guide_visible |= body["text"].startswith(guide["text"])
        candidate = {**context, "history": [
            {key: value for key, value in entry.items() if key != "call_id"}
            for entry in history if entry.get("call_id") not in calls
        ], "evidence": {}}
        for key, brief in evidence.items():
            short = dict(brief)
            detail = brief.get("excerpt")
            if detail is not None:
                if (key, detail) in outputs or (brief.get("execution_id"), detail) in outputs:
                    short.pop("excerpt")
                    short["details_in_messages"] = True
                elif key in hidden_details:
                    short.pop("excerpt")
                    short["truncated"] = True
            candidate["evidence"][key] = short
        if guide is None or guide_visible:
            candidate.pop("recent_guide", None)
        if omitted:
            candidate["omitted_tool_exchanges"] = omitted
        return candidate

    while True:
        candidate = render()
        if fits(candidate):
            # Dropping an entire batch can make room for a previously trimmed result.
            for key in reversed(evidence_order):
                if key not in hidden_details:
                    continue
                hidden_details.remove(key)
                restored = render()
                if fits(restored):
                    candidate = restored
                else:
                    hidden_details.add(key)
            return candidate, omitted
        if candidate["history"]:
            history = []
            continue
        if "recent_guide" in candidate:
            guide = None
            continue
        # A reread of an observation already present can yield its space even
        # when it is the latest batch. Keep mixed batches and new pages intact.
        observations = {
            (body["execution_id"], body["facts"]["output"])
            for batch in feedback for call, body, error in batch
            if call["name"] == "execute_r" and isinstance(body, dict) and body.get("evidence_id")
        }
        drop = next((i for i, batch in enumerate(feedback) if batch
                     and not any(block["type"] == "text" for block in exchanges[i]["blocks"]) and all(
            not error and call["name"] == "read_execution_output" and body.get("offset") == 0
            and (body["execution_id"], body["text"]) in observations for call, body, error in batch
        )), None)
        if drop is None:
            drop = next((i for i, batch in enumerate(feedback[:-1]) if not any(
                isinstance(body, dict) and body.get("evidence_id") and "facts" in body
                and call["name"] != "read_artifact" for call, body, error in batch
            )), None)
        if drop is None:
            detail = next((key for key in evidence_order if "excerpt" in candidate["evidence"][key]), None)
            if detail is not None:
                hidden_details.add(detail)
                continue
            if not exchanges:
                return candidate, omitted
            drop = 0
        exchanges.pop(drop)
        text_exchanges.pop(drop)
        feedback.pop(drop)
        omitted += 1


class ResearchContext:
    def __init__(self, manifest, runtime, skills, memory, short_reference, artifact_refs):
        self.manifest, self.runtime, self.skills, self.memory = manifest, runtime, skills, memory
        self.run_id = manifest["run_id"]
        self.reserved = manifest.get("finalization_budget", 0)
        self.page_size = manifest["context_limits"]["output_chars"]
        self.note_count = manifest["context_limits"]["context_notes"]
        self.short_reference, self.artifact_refs = short_reference, artifact_refs
        self.catalog_enabled = manifest.get("workflow") == "biodiscovery-v2.3"
        self.environment = ScientificEnvironment(runtime, skills)
        design = manifest["design"]
        # Keep arbitrary design notes, group labels and individual assignments local.
        self.public_design = {
            "declared_roles": [k for k in ("unit_field", "group_field", "batch_field") if k in design],
            "contrast": "target minus reference" if all(k in design for k in ("reference", "target")) else None,
            "independent_units": design.get("independent_units") if type(design.get("independent_units")) is bool else None,
            "paired": design.get("paired") if type(design.get("paired")) is bool else None,
            "additional_design_information_local": bool(set(design) - {
                "unit_field", "group_field", "batch_field", "reference", "target", "independent_units", "paired"}),
        }

    def related_notes(self, active_questions):
        candidates = []
        for kind in NOTE_TYPES:
            matches = self.memory.search_memory(kind="research_note", tag=kind, status="active", limit=self.note_count)
            candidates.extend(matches)
        candidates.sort(key=lambda item: (
            item["content"]["kind"] in {"counterevidence", "limitation"},
            item["content"].get("question_id") in active_questions,
            item["created"],
        ), reverse=True)
        summaries = [memory_summary(item, self.run_id, self.page_size) for item in candidates[:self.note_count]]
        for item in summaries:
            if len(item["text"]) > 600:
                item.update(text=item["text"][:600], truncated=True)
        return summaries

    def public_facts(self, state, active_questions, configured):
        runtime = self.runtime
        result = {}
        cited = (state.get("proposal") or {}).get("evidence", [])
        for key in state["evidence"]:
            record = self.memory.read_memory(key)["content"]
            facts = record["facts"]
            brief = dict(evidence_ref=self.short_reference(state["evidence"], key, "E"),
                         operation=record["operation"], purpose=record["purpose"][:240],
                         limitations=facts.get("limitations", []))
            if record.get("partial_result"):
                brief.update(partial_result=True, execution_status="code_error", error=facts["error"])
            if configured:
                detail = facts.get("output")
                if detail is None:
                    detail = json.dumps(facts, ensure_ascii=False)
                if len(detail) <= self.page_size:
                    brief["excerpt"] = detail
                brief["truncated"] = "excerpt" not in brief or bool(facts.get("truncated"))
            elif runtime.mode == "trusted" and record["operation"] in runtime.operations:
                brief["facts"] = facts
            else:
                detail = facts["output"] if "output" in facts else json.dumps(facts, ensure_ascii=False)
                relevant = record.get("question_id") in active_questions or key in cited
                size = 600 if relevant or key == state["evidence"][-1] else 180
                size = min(size, self.page_size)
                brief["excerpt"] = detail[:size]
                brief["truncated"] = len(detail) > size or bool(facts.get("truncated"))
            if record.get("question_id"):
                brief["question_id"] = record["question_id"]
            if record.get("execution_id"):
                brief["execution_id"] = record["execution_id"]
            if record.get("cell_id"):
                brief["cell_id"] = record["cell_id"]
            if record.get("files"):
                brief["files"] = [f["name"] for f in record["files"]]
                brief["artifacts"] = self.artifact_refs(record["files"])
            result[key] = brief
        return result

    def build(self, state, configured, offered, remaining_calls):
        manifest, runtime, skills = self.manifest, self.runtime, self.skills
        questions = {key: self.memory.read_memory(key)["content"] for key in state["questions"]}
        active = {key for key, item in questions.items() if item["status"] == "investigating"}
        open_questions = {key for key, item in questions.items() if item["status"] in {"investigating", "unresolved"}}
        context = dict(goal=manifest["goal"], background=manifest.get("background",""),
                       constraints=manifest.get("constraints",""), history=state.get("history", []), design=self.public_design, phase=state["stage"],
                       remaining_calls=remaining_calls,
                       questions={key: {**item, "question_ref": self.short_reference(state["questions"], key, "Q"),
                                        "question": item["question"][:600], "reason": item["reason"][:240]}
                                  for key, item in questions.items() if item["status"] != "abandoned"},
                       research_notes=self.related_notes(open_questions),
                       memory_access=prompt("runtime.memory_access"),
                       evidence=self.public_facts(state, active, configured), proposal=state.get("proposal"), review=state.get("review"),
                       literature_allowed=manifest.get("literature", False), limits=manifest["limits"],
                       runtime=dict(language="R", mode=runtime.mode, kernel=manifest["kernel"]))
        if skills is not None:
            context.update(skill_index=skills.index, guides=state["loaded"])
        if runtime.mode != "trusted":
            skill_note = (prompt("runtime.skill_note") + " ") if skills is not None else ""
            context["r_session"] = {
                "obj": prompt("runtime.obj"),
                "design": prompt("runtime.design"),
                "instructions": prompt("runtime.instructions", skill_note=skill_note),
            }
            if skills is not None:
                context["r_session"]["skill_resources"] = prompt("runtime.skill_resources")
        if self.catalog_enabled:
            context["capabilities"] = self.environment.catalog(offered, manifest["goal"], context["questions"])
            if environment := getattr(runtime, "environment", None):
                context["runtime"]["environment"] = environment
        guide = state.get("active_guide")
        if state["stage"] == "research" and guide and 0 < state["calls"] - guide["turn"] <= 3:
            context["recent_guide"] = {key: value for key, value in guide.items() if key != "turn"}
        if state.get("request_feedback"):
            context["request_feedback"] = state["request_feedback"]
        if state.get("recovery"):
            context["execution_recovery"] = state["recovery"]
            if state["recovery"].get("started_turn") and any(tool["name"] == "execute_r" for tool in offered):
                context["recovery_options"] = (
                    "If helpful, inspect object structure, installed help or function source, "
                    "read a recorded error, or run a small calculation in the current R session.")
        if (episodes := state.get("recovery_episodes")) and episodes[-1].get("ended_by") == "local_recovery_limit":
            episode = episodes[-1]
            if state["calls"] - episode["ended_turn"] < 2:
                context["recent_recovery"] = episode
        if self.reserved:
            context["reserved_finalization_calls"] = self.reserved
        return context

