"""A single checkpointed graph. Only controller-owned tools can produce facts."""
import os
import json
from copy import deepcopy
from pathlib import Path
from uuid import uuid4
from urllib.error import URLError
from typing import TypedDict

from jsonschema import ValidationError, validate
from langgraph.graph import END, START, StateGraph

from .model import (
    EXECUTE, FINISH, LITERATURE, MEMORY, NOTE_TYPES, OBSERVE, OUTPUT, PLAN, READ, REVIEW,
    SKILL, SKILL_RESOURCE, WRITE_NOTES, ConfiguredModel, ModelProtocolError, append_model_trace, append_trace, redact_credentials,
    retryable_request,
)
from .prompts import prompt
from ..literature import DATABASE_NAMES, publication_keys, search_literature
from .artifacts import view_file
from .runtime import ApprovalRequired, digest, execution_status, write_json


class State(TypedDict, total=False):
    stage: str
    calls: int
    usage: list
    history: list
    last: dict | list
    exchanges: list
    omitted_exchanges: int
    actions: list
    request_retries: int
    request_feedback: str
    output_tokens: int
    proposal: dict
    proposal_id: str
    review: dict
    status: str
    reason: str
    stop_phase: str
    error_type: str
    questions: list
    evidence: list
    literature_seen: dict
    loaded: dict
    active_guide: dict


class IntegrityError(Exception):
    pass


def verify(memory, root, key):
    record = memory.read_memory(key)
    if record["kind"] != "evidence" or "verified" not in record["tags"]:
        raise ValueError("Expected a verified evidence ID")
    data = record["content"]
    if execution_id := data.get("execution_id"):
        execution = memory.read_memory(execution_id)
        partial = "partial_output" in record["tags"]
        expected_status = "code_error" if partial else "completed"
        if (execution["kind"] != "analysis" or execution["status"] != expected_status
                or bool(data.get("partial_result")) != partial
                or bool(execution["content"].get("partial_result")) != partial
                or (partial and (data.get("status") != "code_error" or data["facts"].get("error") is None
                                 or not data.get("visible_output")))
                or execution_id not in record["refs"]
                or execution["content"].get("evidence_id") != key
                or any(execution["content"].get(field) != data[field] for field in (
                    "cell_id", "script", "artifact", "sha256",
                ))):
            raise IntegrityError("Evidence does not match its recorded execution")
    path = root / data["artifact"]
    sources = {**data["inputs"], data["script"]: data["script_sha256"], data["artifact"]: data["sha256"]}
    sources.update({f["path"]: f["sha256"] for f in data.get("files", [])})
    for field in ("transcript", "output_blocks"):
        if field in data:
            sources[data[field]] = data[field + "_sha256"]
    if (any(not (root / p).is_file() or digest(root / p) != h for p, h in sources.items())
            or json.loads(path.read_text()) != data["facts"]):
        raise IntegrityError("Registered computation or evidence has changed")
    return data


def record_cell_id(key, version=1):
    return f"{key}-v{version}"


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
                source["cell_id"] = record_cell_id(key)
        entry["operation"] = body["operation"]
        entry["purpose"] = body.get("purpose", body.get("request", {}).get("purpose", ""))[:240]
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
        source["cell_id"] = record_cell_id(key, version)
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
        replies = exchange if isinstance(exchange, list) else [exchange]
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
        drop = next((i for i, batch in enumerate(feedback) if batch and all(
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


def compile_graph(manifest, root, model, runtime, skills, memory, saver):
    design = manifest["design"]
    # Keep arbitrary design notes, group labels and individual assignments local.
    public_design = {
        "declared_roles": [k for k in ("unit_field", "group_field", "batch_field") if k in design],
        "contrast": "target minus reference" if all(k in design for k in ("reference", "target")) else None,
        "independent_units": design.get("independent_units") if type(design.get("independent_units")) is bool else None,
        "paired": design.get("paired") if type(design.get("paired")) is bool else None,
        "additional_design_information_local": bool(set(design) - {
            "unit_field", "group_field", "batch_field", "reference", "target", "independent_units", "paired"}),
    }
    settings = manifest["context_limits"]
    context_limit = settings["context_chars"]
    model_settings = manifest["model_limits"]
    budget = manifest["budget"]
    history_size = settings["history_items"]
    note_count = settings["context_notes"]
    tools = deepcopy([PLAN, *([SKILL, SKILL_RESOURCE] if skills is not None else []),
                      *(OBSERVE if runtime.mode == "trusted" else [EXECUTE]),
                      MEMORY, WRITE_NOTES, READ, OUTPUT, *([LITERATURE] if manifest.get("literature") else []),
                      FINISH, REVIEW])
    schemas = {tool["name"]: tool["input_schema"] for tool in tools}
    schemas["read_artifact"]["properties"]["limit"]["maximum"] = settings["page_rows"]
    schemas["read_memory"]["properties"]["limit"]["maximum"] = settings["memory_page_records"]
    page_size = settings["output_chars"]
    skill_size = settings["skill_chars"]
    image_bytes = runtime.limits.image_mb << 20
    schemas["read_execution_output"]["properties"]["limit"]["maximum"] = page_size
    run_id = manifest["run_id"]

    def verify_reference(state, key):
        if key not in state["evidence"]:
            raise ValueError("Evidence must belong to this run")
        return verify(memory, root, key)

    def related_notes(active_questions):
        candidates = []
        for kind in NOTE_TYPES:
            matches = memory.search_memory(kind="research_note", tag=kind, status="active", limit=note_count)
            candidates.extend(matches)
        candidates.sort(key=lambda item: (
            item["content"]["kind"] in {"counterevidence", "limitation"},
            item["content"].get("question_id") in active_questions,
            item["created"],
        ), reverse=True)
        return [memory_summary(item, run_id, page_size) for item in candidates[:note_count]]

    def public_facts(state, active_questions, configured):
        result = {}
        cited = (state.get("proposal") or {}).get("evidence", [])
        for key in state["evidence"]:
            record = memory.read_memory(key)["content"]
            facts = record["facts"]
            brief = dict(operation=record["operation"], purpose=record["purpose"][:240],
                         limitations=facts.get("limitations", []))
            if record.get("partial_result"):
                brief.update(partial_result=True, execution_status="code_error", error=facts["error"])
            if configured:
                detail = facts.get("output")
                if detail is None:
                    detail = json.dumps(facts, ensure_ascii=False)
                if len(detail) <= page_size:
                    brief["excerpt"] = detail
                brief["truncated"] = "excerpt" not in brief or bool(facts.get("truncated"))
            elif runtime.mode == "trusted" and record["operation"] in runtime.operations:
                brief["facts"] = facts
            else:
                detail = facts["output"] if "output" in facts else json.dumps(facts, ensure_ascii=False)
                relevant = record.get("question_id") in active_questions or key in cited
                size = 600 if relevant or key == state["evidence"][-1] else 180
                size = min(size, page_size)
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
            result[key] = brief
        return result

    def available(state):
        return tools if state["stage"] == "critic" else tools[:-1]

    def build_context(state, configured):
        questions = {key: memory.read_memory(key)["content"] for key in state["questions"]}
        active = {key for key, item in questions.items() if item["status"] == "investigating"}
        open_questions = {key for key, item in questions.items() if item["status"] in {"investigating", "unresolved"}}
        context = dict(goal=manifest["goal"], background=manifest.get("background",""),
                       constraints=manifest.get("constraints",""), history=state.get("history", []), design=public_design, phase=state["stage"],
                       remaining_calls=manifest["budget"] - state["calls"],
                       questions={key: {**item, "question": item["question"][:600], "reason": item["reason"][:240]}
                                  for key, item in questions.items() if item["status"] != "abandoned"},
                       research_notes=related_notes(open_questions),
                       memory_access=prompt("runtime.memory_access"),
                       evidence=public_facts(state, active, configured), proposal=state.get("proposal"), review=state.get("review"),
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
        guide = state.get("active_guide")
        if state["stage"] == "research" and guide and 0 < state["calls"] - guide["turn"] <= 3:
            context["recent_guide"] = {key: value for key, value in guide.items() if key != "turn"}
        if state.get("request_feedback"):
            context["request_feedback"] = state["request_feedback"]
        return context

    def decide(state):
        configured = isinstance(model, ConfiguredModel)
        context = build_context(state, configured)
        offered = available(state)
        last = state.get("last")
        exchanges = [last] if last else []
        if configured and "exchanges" in state:
            exchanges = list(state["exchanges"])
        omitted = state.get("omitted_exchanges", 0)
        if omitted:
            context["omitted_tool_exchanges"] = omitted
        output_tokens = state.get("output_tokens", model_settings["output_tokens"])

        def text_reply(reply):
            result = reply["result"]
            if isinstance(result["content"], list):
                return {**reply, "result": {**result, "content": result["content"][:1]}}
            return reply

        text_exchanges = [
            [text_reply(reply) for reply in exchange] if isinstance(exchange, list) else text_reply(exchange)
            for exchange in exchanges
        ]

        def fits(candidate):
            feedback = text_exchanges if configured else text_exchanges[0] if text_exchanges else None
            payload = json.dumps([candidate, offered, feedback], ensure_ascii=False)
            if len(payload) > context_limit:
                return False
            # Estimate input size without a provider-specific tokenizer. Reserve
            # space for fixed instructions, response tokens and attached images.
            if configured:
                non_ascii = sum(not ch.isascii() for ch in payload)
                estimate = (len(payload) - non_ascii + 2) // 3 + non_ascii
                images = sum(block["type"] == "image"
                             for exchange in exchanges
                             for reply in (exchange if isinstance(exchange, list) else [exchange])
                             for block in (reply["result"]["content"] if isinstance(reply["result"]["content"], list) else []))
                return (estimate + 1024 + 24 * len(exchanges) + 2048 * images + output_tokens
                        <= model_settings["context_tokens"])
            return True

        if configured:
            context, omitted = compact_context(context, exchanges, text_exchanges, omitted, fits)

        while not fits(context):
            if len(context["history"]) > 1:
                context["history"] = context["history"][1:]
            elif "recent_guide" in context:
                context.pop("recent_guide")
            elif context["research_notes"]:
                context["research_notes"].pop()
            elif len(context["evidence"]) > 1:
                cited = (context.get("proposal") or {}).get("evidence", [])
                discard = next((key for key in context["evidence"] if key not in cited), next(iter(context["evidence"])))
                context["evidence"].pop(discard)
                context["evidence_in_memory"] = True
            elif exchanges:
                exchanges.clear()
                text_exchanges.clear()
                context["previous_exchange_omitted"] = True
            elif context["evidence"]:
                context["evidence"].clear()
                context["evidence_in_memory"] = True
            elif context["questions"]:
                context["questions"].pop(next(iter(context["questions"])))
                context["questions_in_memory"] = True
            elif context["history"]:
                context["history"] = []
            else:
                return dict(status="FAILED", stop_phase="model_context", error_type="ContextBudgetExceeded",
                            reason="Required model context exceeds configured input budget")
        attempt = state["calls"] + 1

        def audit(kind, payload):
            append_model_trace(root, dict(turn=attempt, kind=kind, payload=payload))

        usage = None
        previous = exchanges[-1] if exchanges else None
        try:
            if configured:
                actions, usage = model.turn(context, offered, previous, older_exchanges=exchanges[:-1],
                                            audit=audit, output_tokens=output_tokens)
            else:
                audit("driver_context", dict(context=context, tools=offered, previous=previous))
                actions, usage = model.turn(context, offered, previous)
                audit("driver_action", dict(call=actions, usage=usage))
            actions = actions if isinstance(actions, list) else [actions]
            if not actions or any(
                not isinstance(call, dict) or call.get("type") != "tool_use"
                or not isinstance(call.get("id"), str) or not call["id"].strip()
                or not isinstance(call.get("name"), str) or not call["name"].strip()
                or not isinstance(call.get("input"), dict)
                for call in actions
            ) or len({call["id"] for call in actions}) != len(actions):
                raise ModelProtocolError("Malformed tool calls or duplicate call IDs", usage)
        except KeyboardInterrupt:
            return dict(status="HUMAN_REQUIRED", calls=attempt, usage=[*state["usage"], usage],
                        reason="Model request interrupted", stop_phase="model_request", error_type="KeyboardInterrupt")
        except Exception as error:
            usage = getattr(error, "usage", usage)
            update = dict(calls=attempt, usage=[*state["usage"], usage], actions=[])
            error_type = type(error).__name__
            if not retryable_request(error):
                return dict(update, status="FAILED", reason=f"Model request failed ({error_type})",
                            stop_phase="model_request", error_type=error_type)
            retries = state.get("request_retries", 0)
            if attempt >= budget or retries >= model_settings["retries"]:
                status = "BUDGET_EXHAUSTED" if attempt >= budget else "PARTIAL"
                return dict(update, status=status, reason=f"Model request recovery ended ({error_type})",
                            stop_phase="model_request", error_type=error_type)
            feedback = str(error) if isinstance(error, ModelProtocolError) else f"Temporary model request failure ({error_type})."
            if isinstance(error, ModelProtocolError) and error.truncated:
                output_tokens = min(output_tokens * 2, model_settings["max_output_tokens"])
                feedback += " Request complete tool calls with shorter code or fewer actions if needed."
            return dict(update, request_retries=retries + 1, request_feedback=feedback, output_tokens=output_tokens)
        update = dict(actions=actions, calls=attempt, usage=[*state["usage"], usage],
                      request_retries=0, request_feedback="", output_tokens=output_tokens)
        if configured:
            update.update(exchanges=exchanges, omitted_exchanges=omitted)
        return update

    def log_reply(call, result, is_error, png=None):
        content = json.dumps(result, ensure_ascii=False)
        if png:
            content = [dict(type="text", text=content),
                       dict(type="image", source=dict(type="base64", media_type="image/png", data=png))]
        reply = dict(call=call, result=dict(type="tool_result", tool_use_id=call["id"],
                                            is_error=is_error, content=content))
        append_trace(root / "tool_calls.jsonl", reply)
        return reply

    def prepare_notes(state, notes):
        revisions = set()
        prepared = []
        for note in notes:
            question_id = note.get("question_id")
            if question_id is not None and question_id not in state["questions"]:
                raise ValueError("Unknown note question ID in this run")
            evidence_ids = note.get("evidence_ids", [])
            for key in evidence_ids:
                verify_reference(state, key)
            key, reason = note.get("note_id"), note.get("reason")
            status = note.get("status", "active")
            if not note["text"].strip():
                raise ValueError("A research note requires nonblank text")
            if key:
                old = memory.read_memory(key)
                if (old["kind"] != "research_note" or old["content"]["kind"] != note["kind"]
                        or not reason or not reason.strip() or key in revisions):
                    raise ValueError("A note revision requires its original kind, a reason and a unique note ID")
                revisions.add(key)
            elif status != "active" or reason is not None:
                raise ValueError("A new note starts active. Give a revision reason with an existing note ID.")
            body = dict(kind=note["kind"], text=note["text"], question_id=question_id,
                        evidence_ids=evidence_ids, support="cited_evidence" if evidence_ids else "uncited")
            refs = ([question_id] if question_id else []) + evidence_ids
            prepared.append((key, body, refs, status, reason))
        return prepared

    def save_notes(notes):
        saved = []
        for key, body, refs, status, reason in notes:
            if key:
                record = memory.update_memory(key, dict(content=body, refs=refs, status=status), reason)
                version = record["version"]
            else:
                key = memory.save_memory("research_note", body, refs, [body["kind"]])
                version = 1
            cell_id = record_cell_id(key, version)
            lines = [f"**Model research note · {body['kind']}**", body["text"],
                     f"Record {key} · version {version} · {status}"]
            if reason:
                lines.append(f"Revision reason  {reason}")
            if body["question_id"]:
                lines.append(f"Question  {body['question_id']}")
            lines.append("Evidence  " + (", ".join(body["evidence_ids"]) or "none cited"))
            runtime.notebook.note("\n\n".join(lines), cell_id=cell_id, kind="model_research_note",
                                  record_id=key, version=version, status=status, note_type=body["kind"],
                                  question_id=body["question_id"], evidence_ids=body["evidence_ids"],
                                  support=body["support"])
            saved.append(dict(record_id=key, version=version, cell_id=cell_id))
        return saved

    def read_memory(state, args):
        category = args.get("kind")
        kind, tag = {
            "question": ("hypothesis", "question"), "literature": ("evidence", "literature"),
            **{kind: ("research_note", kind) for kind in NOTE_TYPES},
        }.get(category, (category, None))
        question_id = args.get("question_id")
        if question_id is not None and question_id not in state["questions"]:
            raise ValueError("Unknown research question in this run")
        key = args.get("record_id")
        if key:
            memory.read_memory(key, args.get("version"))
        offset, limit = args.get("offset", 0), args.get("limit", min(4, settings["memory_page_records"]))
        rows = memory.search_memory(args.get("query", ""), kind, limit + 1, key=key,
                                    version=args.get("version"), question_id=question_id, tag=tag, offset=offset)
        for record in rows[:limit]:
            if record["kind"] == "evidence":
                verify_reference(state, record["id"])
        return dict(records=[memory_summary(record, run_id, max(1, page_size // limit)) for record in rows[:limit]],
                    offset=offset, offset_unit="records", limit=limit,
                    next_offset=offset + limit if len(rows) > limit else None)

    def guide_excerpt(name, page, turn):
        text = page["text"][:1600]
        offset = page["offset"]
        next_offset = offset + len(text) if len(text) < len(page["text"]) else page["next_offset"]
        return dict(name=name, path="SKILL.md", offset=offset, text=text, next_offset=next_offset, turn=turn)

    def apply_one(state, call, offered, reviewed_proposal):
        name, raw_args = call["name"], call["input"]
        args = {key: val for key, val in raw_args.items() if key != "notes"}
        update = {}
        is_error = False
        png = None
        try:
            if redact_credentials(call) != call:
                raise ValueError("Remove the configured API credential from the tool arguments.")
            if name not in offered:
                raise ValueError("Tool was not offered for this request")
            validate(raw_args, schemas[name])
            if name == "review" and reviewed_proposal != state.get("proposal_id"):
                raise ValueError("Review the proposal shown before this request")
            notes = prepare_notes(state, raw_args.get("notes", []))
            if name == "set_question":
                key = args.get("question_id")
                body = {field: args[field] for field in ("question", "reason", "status")}
                if args["operation"] == "update":
                    if key is None:
                        raise ValueError("Updating a question requires its original question_id.")
                    if key not in state["questions"]:
                        raise ValueError("Unknown question ID. Use an existing question_id from this run to update.")
                    version = memory.update_memory(key, dict(content=body), args["reason"])["version"]
                else:
                    if key is not None:
                        raise ValueError("Creating a question requires omitting question_id. Use operation=update for an existing question.")
                    key = memory.save_memory("hypothesis", body, [], ["question"])
                    version = 1
                    update["questions"] = [*state["questions"], key]
                runtime.notebook.note(
                    f"**Model research question**  {body['question']}\n\n{body['status']} · {body['reason']}",
                    cell_id=record_cell_id(key, version), kind="model_question", question_id=key, version=version,
                )
                result = dict(question_id=key, version=version)
            elif name == "load_skill":
                page = skills.resource(args["name"], "SKILL.md", limit=skill_size)
                body = page["text"]
                result = dict(body=body, resources=skills.resources(args["name"]), next_offset=page["next_offset"])
                update["loaded"] = {**state["loaded"], args["name"]: {"path": "SKILL.md"}}
                update["active_guide"] = guide_excerpt(args["name"], page, state["calls"])
            elif name == "read_skill_resource":
                if args["name"] not in state["loaded"]:
                    raise ValueError("Load the skill before reading its resources")
                try:
                    result = skills.resource(args["name"], args["path"], args["offset"], limit=min(page_size, skill_size))
                except OSError as exc:
                    raise ValueError("Skill resource unavailable") from exc
                if args["path"] == "SKILL.md":
                    update["active_guide"] = guide_excerpt(args["name"], result, state["calls"])
            elif name == "read_memory":
                result = read_memory(state, args)
            elif name == "write_research_notes":
                result = {}
            elif name == "read_execution_output":
                try:
                    execution = memory.read_memory(args["execution_id"])
                except KeyError as exc:
                    raise ValueError("Unknown execution ID in this run. Use an execution_id returned by an R tool.") from exc
                if execution["kind"] != "analysis" or "transcript" not in execution["content"]:
                    raise ValueError("Expected a recorded R execution in this run")
                rec = execution["content"]
                if args.get("format") == "notebook_json":
                    if isinstance(model, ConfiguredModel):
                        raise ValueError("Raw notebook MIME is local. Use text or a registered artifact.")
                    field, hash_field = "output_blocks", "output_blocks_sha256"
                elif rec["operation"] in runtime.operations:
                    field, hash_field = "artifact", "sha256"
                else:
                    field, hash_field = "transcript", "transcript_sha256"
                path = root / rec[field]
                if not path.is_file() or digest(path) != rec[hash_field]:
                    raise IntegrityError("Execution output has changed")
                offset, limit = args["offset"], args.get("limit", page_size)
                with path.open(encoding="utf-8", newline="") as stream:
                    remaining = min(offset, path.stat().st_size)
                    while remaining and (skipped := stream.read(min(remaining, 65536))):
                        remaining -= len(skipped)
                    chunk = stream.read(limit + 1)
                result = dict(text=chunk[:limit], offset=offset, offset_unit="characters",
                              truncated=len(chunk) > limit, execution_id=execution["id"],
                              status=execution["status"], output_source=field, cell_id=rec["cell_id"],
                              next_offset=offset + limit if len(chunk) > limit else None)
                if rec.get("partial_result"):
                    result.update(partial_result=True, evidence_id=rec["evidence_id"])
            elif name == "read_artifact":
                parent = verify_reference(state, args["evidence_id"])
                item = next((x for x in parent.get("files", [])
                             if args["name"] in (x["name"], x["artifact_id"])), None)
                if not item:
                    raise ValueError("Unknown registered file")
                page, png = view_file(root, item, args["offset"], args["limit"], args["columns"],
                                      page_chars=page_size, image_bytes=image_bytes)
                result = dict(evidence_id=args["evidence_id"], execution_id=item["execution_id"],
                              artifact_id=item["artifact_id"], cell_id=item["cell_id"], facts=page)
            elif name == "search_literature":
                database = args.get("database", "europe_pmc")
                try:
                    hits = search_literature(**args)
                except (URLError, TimeoutError, OSError, ValueError, KeyError, TypeError) as exc:
                    raise ValueError(f"{DATABASE_NAMES[database]} lookup failed ({type(exc).__name__})") from exc
                label = hits.get("database", DATABASE_NAMES[database])
                seen = dict(state.get("literature_seen", {}))
                records, duplicates = [], []
                for paper in hits["records"]:
                    keys = publication_keys(paper)
                    refs = list(dict.fromkeys(seen[key] for key in keys if key in seen))
                    if refs:
                        duplicates.append({**paper, "evidence_ids": refs})
                        for key in keys:
                            seen.setdefault(key, refs[0])
                    else:
                        records.append(paper)
                hits = {**hits, "records": records, "duplicates": duplicates}
                result = {**hits, **{
                    group: [{**paper, "abstract": (paper.get("abstract") or "")[:1000]} for paper in hits[group]]
                    for group in ("records", "duplicates")
                }}
                location = f"artifacts/{uuid4().hex}.json"
                script = f"executions/{uuid4().hex}.py"
                source = Path(__file__).resolve().parents[1] / "literature.py"
                (root / script).write_bytes(source.read_bytes())
                write_json(root / location, hits)
                record = dict(operation=name, scope="retrieved bibliography",
                              purpose=args["query"], params=args, artifact=location,
                              sha256=digest(root / location), script=script, script_sha256=digest(root / script),
                              inputs={}, facts=hits)
                if records:
                    eid = memory.save_memory("evidence", record, [], ["verified", "literature"])
                    update["evidence"] = [*state["evidence"], eid]
                    seen.update({key: eid for paper in records for key in publication_keys(paper)})
                    result = dict(evidence_id=eid, facts=result)
                    runtime.notebook.note(f"**{label} retrieval**\n\n{args['query']}\n\n[Retrieved records]({location})",
                                          cell_id=record_cell_id(eid), kind="literature", evidence_id=eid)
                else:
                    result["retrieval"] = location
                    runtime.notebook.note(f"**{label} retrieval**\n\n{args['query']}\n\n[Retrieved records]({location})",
                                          kind="literature")
                update["literature_seen"] = seen
            elif name in runtime.operations or name == "execute_r":
                key = args.get("question_id")
                if key and key not in state["questions"]:
                    raise ValueError("Unknown research question")

                question_refs = [key] if key else []
                op = memory.save_memory("analysis", dict(operation=name, request=args, question_id=key),
                                        question_refs, ["execution_started"])
                try:
                    if name == "execute_r":
                        record = runtime.execute(args["code"], args["purpose"], args["files"],
                                                 execution_id=op, question_id=key)
                    else:
                        record = runtime.observe(name, args["purpose"], execution_id=op, question_id=key)
                except ApprovalRequired as exc:
                    memory.update_memory(op, dict(status="needs_approval"), str(exc))
                    runtime.notebook.note(f"**Execution requires approval**\n\n{args['purpose']}\n\n{exc}",
                                          kind="execution_refused", execution_id=op, status="needs_approval")
                    return dict(status="HUMAN_REQUIRED", reason=str(exc), stop_phase="r_execution",
                                error_type=type(exc).__name__,
                                last=log_reply(call, dict(execution_id=op, reason=str(exc)), True))
                except (Exception, KeyboardInterrupt) as error:
                    fault = execution_status(error)
                    cell = runtime.notebook.executions.get(op)
                    content = dict(operation=name, request=args, execution_id=op, question_id=key)
                    if cell is not None:
                        content.update(**cell.metadata, cell_id=cell.id)
                    memory.update_memory(op, dict(status=fault, content=content), type(error).__name__)
                    detail = f" {str(error)[:400]}" if isinstance(error, ValueError) else ""
                    reason = f"R execution {fault} ({type(error).__name__}).{detail}"
                    return dict(status="HUMAN_REQUIRED" if isinstance(error, KeyboardInterrupt) else "FAILED", reason=reason,
                                stop_phase="r_execution", error_type=type(error).__name__,
                                last=log_reply(call, dict(execution_id=op, reason=reason), True))
                if name == "execute_r" and record["status"] == "output_restricted":
                    memory.update_memory(op, dict(status="output_restricted", content=dict(request=args, **record)),
                                         "R output exceeded the capture budget")
                    result = dict(status="output_restricted", execution_id=op,
                                  reason=f"R output exceeded the {runtime.limits.capture_mb} MiB capture limit. "
                                         "Read the captured portion or query a smaller page in R.")
                    is_error = True
                elif record["facts"].get("error") is not None and not record.get("partial_result"):
                    memory.update_memory(op, dict(status="code_error", content=dict(request=args, **record)),
                                         "R returned an ordinary error")
                    result = dict(status="code_error", execution_id=op, **record["facts"], note="State may include partial assignments; repair the code.")
                    is_error = True
                elif name == "execute_r" and not record["visible_output"]:
                    memory.update_memory(op, dict(status="no_visible_output", content=dict(request=args, **record)),
                                         "No visible output")
                    result = dict(status="no_visible_output", execution_id=op, facts=record["facts"],
                                  note="No visible output. Variables may have changed; inspect a compact summary in this session.")
                else:
                    partial = record.get("partial_result", False)
                    tags = ["verified", "partial_output"] if partial else ["verified"]
                    eid = memory.save_memory("evidence", record, [op, *question_refs], tags)
                    status = "code_error" if partial else "completed"
                    memory.update_memory(op, dict(status=status, content=dict(request=args, evidence_id=eid, **record)),
                                         "Recorded output " + eid)
                    runtime.notebook.executions[op].metadata["evidence_id"] = eid
                    runtime.notebook.save()
                    update["evidence"] = [*state["evidence"], eid]
                    result = dict(evidence_id=eid, execution_id=op, facts=verify(memory, root, eid)["facts"])
                    if partial:
                        is_error = True
                        result.update(status=status, partial_result=True, note=(
                            "Cite this evidence only for output produced before the recorded error. "
                            "The execution failed and may have left partial assignments."
                        ))
                    image = next((a for a in record.get("files", []) if a["media_type"] == "image/png"
                                  and a["bytes"] <= image_bytes), None)
                    if image:
                        _, png = view_file(root, image, 0, 1, [], image_bytes=image_bytes)
                        result["attached_image"] = {"artifact_id": image["artifact_id"], "name": image["name"]}
                if name == "execute_r" and record["status"] != "output_restricted":
                    facts = result.get("facts", result)
                    output = facts["output"]
                    truncated = facts["truncated"] or len(output) > page_size
                    facts.update(output=output[:page_size], truncated=truncated)
                    if truncated:
                        result["continuation"] = dict(tool="read_execution_output", execution_id=op,
                                                      offset=len(facts["output"]))
                    result.setdefault("status", "completed")
            elif name == "propose_finish":
                refs = args["evidence"]
                for key in refs:
                    verify_reference(state, key)
                if args["status"] == "COMPLETED" and (not refs or args["outcome"] == "UNRESOLVED"):
                    raise ValueError("Completion requires an evidence-backed result")
                if args["status"] == "INSUFFICIENT_DATA" and args["outcome"] != "UNRESOLVED":
                    raise ValueError("Insufficient data requires an unresolved outcome")
                pid = memory.save_memory("critique", args, refs, ["proposal"])
                runtime.notebook.note(
                    f"**Model interpretation**\n\n{args['interpretation']}\n\n"
                    f"**Limitations**  {args['limitations']}\n\nEvidence  {', '.join(refs) if refs else 'none cited'}",
                    cell_id=record_cell_id(pid), kind="model_proposal", proposal_id=pid, evidence=refs,
                )
                update.update(proposal=args, proposal_id=pid)
                if args.get("request_review"):
                    update["stage"] = "critic"
                    result = dict(proposal_id=pid, status="submitted_for_review")
                else:
                    update.update(status=args["status"], reason="Model ended the study without requesting review")
                    result = dict(proposal_id=pid, status="unreviewed")
            else:
                refs = state["proposal"]["evidence"]
                if args["decision"] == "accept":
                    for key in refs:
                        verify_reference(state, key)
                rid = memory.save_memory("critique", args, [state["proposal_id"], *refs], ["scientific_review"])
                runtime.notebook.note(f"**Model review · {args['decision']}**\n\n{args['reason']}",
                                      cell_id=record_cell_id(rid), kind="model_review", review_id=rid,
                                      proposal_id=state["proposal_id"], evidence=refs)
                update["review"] = dict(args, review_id=rid, proposal_id=state["proposal_id"])
                if args["decision"] == "accept":
                    update.update(status=state["proposal"]["status"], reason=args["reason"])
                else:
                    update.update(stage="research", proposal={}, proposal_id="")
                result = update["review"]
            if notes:
                saved = save_notes(notes)
                result = dict(result, research_notes=saved)
        except ValidationError as error:
            is_error = True
            field = ".".join(map(str, error.absolute_path)) or "input"
            result = f"Invalid tool parameters at {field} ({error.validator}). Check the supplied tool schema."
        except (ValueError, KeyError) as error:
            is_error = True
            result = str(error).split("\n")[0][:300]
        update["last"] = log_reply(call, result, is_error, png)
        entry = dict(action=name, purpose=str(args.get("purpose", args.get("reason", args.get("query", ""))))[:240],
                     evidence=result.get("evidence_id") if isinstance(result, dict) else None,
                     error=is_error)
        if isinstance(model, ConfiguredModel):
            entry["call_id"] = call["id"]
        if isinstance(result, dict):
            for field in ("execution_id", "status"):
                if field in result:
                    entry[field] = result[field]
            if result.get("continuation"):
                entry["continuation"] = result["continuation"]
        if is_error:
            entry["message"] = str(result)[:400]
        update["history"] = [*state.get("history", []), entry][-history_size:]
        return update

    def apply(state):
        offered = {tool["name"] for tool in available(state)}
        reviewed_proposal = state.get("proposal_id")
        update = {}
        replies = []
        failed = False
        try:
            for call in state["actions"]:
                if failed:
                    reply = log_reply(call, "Skipped because an earlier action in this request returned an error.", True)
                else:
                    action_update = apply_one({**state, **update}, call, offered, reviewed_proposal)
                    reply = action_update.pop("last", None)
                    update.update(action_update)
                    if update.get("status"):
                        if reply is not None:
                            replies.append(reply)
                        break
                    failed = reply["result"]["is_error"]
                replies.append(reply)
        except IntegrityError:
            update.update(status="FAILED", reason="Evidence integrity check failed",
                          stop_phase="tool_execution", error_type="IntegrityError")
        except (Exception, KeyboardInterrupt) as error:
            status = "HUMAN_REQUIRED" if isinstance(error, KeyboardInterrupt) else "FAILED"
            update.update(status=status, reason=f"Tool execution stopped ({type(error).__name__})",
                          stop_phase="tool_execution", error_type=type(error).__name__)
        if replies:
            update["last"] = replies[0] if len(replies) == 1 else replies
            if "exchanges" in state:
                update["exchanges"] = [*state["exchanges"], update["last"]]
        if state["calls"] >= budget and "status" not in update:
            update.update(status="BUDGET_EXHAUSTED", reason="Model request budget exhausted; findings and open questions retained")
        return update

    builder = StateGraph(State)
    builder.add_node("decide", decide)
    builder.add_node("apply", apply)
    builder.add_edge(START, "decide")
    builder.add_conditional_edges("decide", lambda s: END if s.get("status") else "apply" if s["actions"] else "decide", ["apply", "decide", END])
    builder.add_conditional_edges("apply", lambda s: END if s.get("status") else "decide", ["decide", END])
    return builder.compile(checkpointer=saver)
