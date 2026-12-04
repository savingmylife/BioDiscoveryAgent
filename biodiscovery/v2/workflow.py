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
    SKILL, SKILL_RESOURCE, ConfiguredModel, ModelProtocolError, append_trace, retryable_request,
)
from ..literature import search_literature
from .artifacts import view_file
from .release import OutputRestricted, ReleaseBlocked, ReleaseCheck
from .runtime import ApprovalRequired, digest, execution_status, write_json


class State(TypedDict, total=False):
    stage: str
    calls: int
    usage: list
    history: list
    last: dict | list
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
    safety_rule: str
    questions: list
    evidence: list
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
        if (execution["kind"] != "analysis" or execution["status"] != "completed"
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
        entry["revision_reason"] = record["reason"][:240]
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
        if body.get("files"):
            entry["artifacts"] = [{name: item[name] for name in ("artifact_id", "name", "media_type")}
                                  for item in body["files"]]
    else:
        source["cell_id"] = record_cell_id(key, version)
        if kind == "hypothesis":
            entry.update(kind="question", question_status=body["status"], text=body["question"][:600],
                         rationale=body["reason"][:240], truncated=len(body["question"]) > 600)
        elif kind == "research_note":
            entry.update(kind=body["kind"], text=body["text"], attribution="model",
                         evidence_ids=body["evidence_ids"], support=body["support"])
        elif kind == "critique":
            entry.update(attribution="model", **{name: body[name][:600] for name in (
                "interpretation", "limitations", "decision", "reason",
            ) if name in body})
            if "proposal" in record["tags"]:
                entry.update(proposed_status=body["status"], outcome=body["outcome"])
    if body.get("question_id"):
        entry["question_id"] = body["question_id"]
    return entry


def context_limits():
    defaults = dict(context_chars=65536, output_chars=6000, skill_chars=8000, code_chars=64000,
                    action_notes=8, note_chars=4000, context_notes=12, history_items=16,
                    page_rows=50, memory_page_records=6)
    limits = {key: int(os.getenv(f"BDA_{key.upper()}", default)) for key, default in defaults.items()}
    if (min(limits.values()) < 1 or limits["context_notes"] > 100
            or limits["memory_page_records"] >= 100 or limits["skill_chars"] > 2_000_000):
        raise ValueError("Invalid context, code, page or note limit")
    return limits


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
    tools = deepcopy([PLAN, SKILL, SKILL_RESOURCE, *(OBSERVE if runtime.mode == "trusted" else [EXECUTE]),
                      MEMORY, READ, OUTPUT, *([LITERATURE] if manifest.get("literature") else []), FINISH, REVIEW])
    schemas = {tool["name"]: tool["input_schema"] for tool in tools}
    schemas["read_artifact"]["properties"]["limit"]["maximum"] = settings["page_rows"]
    schemas["read_memory"]["properties"]["limit"]["maximum"] = settings["memory_page_records"]
    for schema in schemas.values():
        properties = schema["properties"]
        if "notes" in properties:
            properties["notes"]["maxItems"] = settings["action_notes"]
            properties["notes"]["items"]["properties"]["text"]["maxLength"] = settings["note_chars"]
    if "execute_r" in schemas:
        schemas["execute_r"]["properties"]["code"]["maxLength"] = settings["code_chars"]
    page_size = settings["output_chars"]
    skill_size = settings["skill_chars"]
    release = ReleaseCheck(design)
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
        candidates = [item for item in candidates
                      if item["content"].get("question_id") is None
                      or item["content"]["question_id"] in active_questions
                      or item["content"]["kind"] in {"counterevidence", "limitation"}]
        candidates.sort(key=lambda item: (
            item["content"]["kind"] in {"counterevidence", "limitation"},
            item["content"].get("question_id") in active_questions,
            item["created"],
        ), reverse=True)
        return [memory_summary(item, run_id, page_size) for item in candidates[:note_count]]

    def public_facts(state, active_questions):
        result = {}
        cited = (state.get("proposal") or {}).get("evidence", [])
        for key in state["evidence"]:
            record = memory.read_memory(key)["content"]
            facts = record["facts"]
            brief = dict(operation=record["operation"], purpose=record["purpose"][:240],
                         limitations=facts.get("limitations", []))
            if runtime.mode == "trusted" and record["operation"] in runtime.operations:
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

    def build_context(state):
        questions = {key: memory.read_memory(key)["content"] for key in state["questions"]}
        active = {key for key, item in questions.items() if item["status"] == "investigating"}
        open_questions = {key for key, item in questions.items() if item["status"] in {"investigating", "unresolved"}}
        context = dict(goal=manifest["goal"], background=manifest.get("background",""),
                       constraints=manifest.get("constraints",""), history=state.get("history", []), design=public_design, phase=state["stage"],
                       remaining_calls=manifest["budget"] - state["calls"], skill_index=skills.index,
                       guides=state["loaded"],
                       questions={key: {**item, "question": item["question"][:600], "reason": item["reason"][:240]}
                                  for key, item in questions.items() if item["status"] != "abandoned"},
                       research_notes=related_notes(open_questions),
                       memory_access="Use read_memory when offered for earlier records, exact IDs and revisions.",
                       evidence=public_facts(state, active), proposal=state.get("proposal"), review=state.get("review"),
                       literature_allowed=manifest.get("literature", False), limits=manifest["limits"],
                       runtime=dict(language="R", mode=runtime.mode, kernel=manifest["kernel"]))
        if runtime.mode != "trusted":
            context["r_session"] = {
                "obj": "The study's Seurat object is already loaded as the R variable obj. Analyze it directly.",
                "design": "The R list design holds the user's complete declared experimental design, including any role-to-column mappings.",
                "instructions": ("Use obj and design directly in this same live R session. Choose what to inspect. "
                                 "Standalone Skill examples do not change these bindings. "
                                 "A question ID is optional. Link a relevant question when useful. "
                                 "Keep cell and donor records in R. Return group-level summaries without printing "
                                 "rows or columns labelled with individual donor IDs or cell barcodes."),
                "skill_resources": "Skill files are held by the controller. Use read_skill_resource for referenced text.",
            }
        guide = state.get("active_guide")
        if state["stage"] == "research" and guide and 0 < state["calls"] - guide["turn"] <= 3:
            context["recent_guide"] = {key: value for key, value in guide.items() if key != "turn"}
        if state.get("request_feedback"):
            context["request_feedback"] = state["request_feedback"]
        return context

    def decide(state):
        context = build_context(state)
        offered = available(state)
        previous = state.get("last")
        output_tokens = state.get("output_tokens", model_settings["output_tokens"])
        previous_text = previous

        def text_reply(reply):
            result = reply["result"]
            if isinstance(result["content"], list):
                return {**reply, "result": {**result, "content": result["content"][:1]}}
            return reply

        if previous:
            previous_text = ([text_reply(reply) for reply in previous] if isinstance(previous, list)
                             else text_reply(previous))

        def fits():
            payload = json.dumps([context, offered, previous_text], ensure_ascii=False)
            if len(payload) > context_limit:
                return False
            # Estimate input size without a provider-specific tokenizer. Reserve
            # space for fixed instructions, response tokens and attached images.
            if isinstance(model, ConfiguredModel):
                non_ascii = sum(not ch.isascii() for ch in payload)
                estimate = (len(payload) - non_ascii + 2) // 3 + non_ascii
                messages = previous if isinstance(previous, list) else [previous] if previous else []
                images = sum(isinstance(reply["result"]["content"], list) for reply in messages)
                return estimate + 1024 + 2048 * images + output_tokens <= model_settings["context_tokens"]
            return True

        while not fits():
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
            elif previous_text:
                previous_text = previous = None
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
                return dict(status="HUMAN_REQUIRED", stop_phase="model_context", error_type="OutputRestricted",
                            reason="Required model context exceeds configured input budget")
        try:
            release.check((context, previous_text))
        except ReleaseBlocked as error:
            return dict(status="HUMAN_REQUIRED", reason=str(error), **error.diagnostic("model_request"))

        attempt = state["calls"] + 1

        def audit(kind, payload):
            if kind in {"response", "driver_action"}:
                try:
                    release.check(payload)
                except ReleaseBlocked:
                    payload = {"omitted": "outbound content check"}
            append_trace(root / "model_turns.jsonl", dict(turn=attempt, kind=kind, payload=payload))

        usage = None
        try:
            if isinstance(model, ConfiguredModel):
                actions, usage = model.turn(context, offered, previous, audit=audit, output_tokens=output_tokens)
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
        return dict(actions=actions, calls=attempt, usage=[*state["usage"], usage],
                    request_retries=0, request_feedback="", output_tokens=output_tokens)

    def log_reply(call, result, is_error, png=None):
        release.check(result)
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
        stop_phase = "tool_input"
        try:
            # The tool call is also replayed to the model. Check its literals,
            # while reserving data-record checks for actual output.
            release.check(call)
            if name not in offered:
                raise ValueError("Tool was not offered for this request")
            validate(raw_args, schemas[name])
            if name == "review" and reviewed_proposal != state.get("proposal_id"):
                raise ValueError("Review the proposal shown before this request")
            stop_phase = "tool_output"
            notes = prepare_notes(state, raw_args.get("notes", []))
            if name == "set_question":
                key = args.get("question_id")
                body = {k: v for k, v in args.items() if k != "question_id"}
                if key:
                    if key not in state["questions"]:
                        raise ValueError("Unknown question ID. Use an empty string to create a question; reuse a returned ID to revise it.")
                    version = memory.update_memory(key, dict(content=body), args["reason"])["version"]
                else:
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
            elif name == "read_execution_output":
                try:
                    execution = memory.read_memory(args["execution_id"])
                except KeyError as exc:
                    raise ValueError("Unknown execution ID in this run. Use an execution_id returned by an R tool.") from exc
                if execution["kind"] != "analysis" or "transcript" not in execution["content"]:
                    raise ValueError("Expected a recorded R execution in this run")
                rec = execution["content"]
                if execution["status"] == "output_restricted" and rec["status"] == "output_restricted":
                    raise OutputRestricted("This execution exceeded the 2 MiB output capture limit. "
                                           "Run a smaller summary in the current R session.")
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
                with path.open(encoding="utf-8", newline="") as stream:
                    output = stream.read()
                release.check(output, raw=True)
                chunk = output[args["offset"]:args["offset"] + page_size + 1]
                result = dict(text=chunk[:page_size], offset=args["offset"], offset_unit="characters",
                              truncated=len(chunk) > page_size, execution_id=execution["id"],
                              status=execution["status"], output_source=field, cell_id=rec["cell_id"],
                              next_offset=args["offset"] + page_size if len(chunk) > page_size else None)
            elif name == "read_artifact":
                parent = verify_reference(state, args["evidence_id"])
                item = next((x for x in parent.get("files", [])
                             if args["name"] in (x["name"], x["artifact_id"])), None)
                if not item:
                    raise ValueError("Unknown registered file")
                path = root / item["path"]
                if Path(item["name"]).suffix.lower() in {".csv", ".tsv", ".txt", ".json", ".md", ".log"}:
                    if item["bytes"] > 2 << 20:
                        raise OutputRestricted("Text artifact exceeds the 2 MiB outbound inspection limit. "
                                               "Create a smaller group-level summary in R.")
                    release.check(path.read_text(encoding="utf-8-sig"), raw=True)
                page, png = view_file(root, item, args["offset"], args["limit"], args["columns"], page_chars=page_size)
                result = dict(evidence_id=args["evidence_id"], execution_id=item["execution_id"],
                              artifact_id=item["artifact_id"], cell_id=item["cell_id"], facts=page)
            elif name == "search_literature":
                try:
                    hits = search_literature(**args)
                except (URLError, TimeoutError, OSError, ValueError, KeyError, TypeError) as exc:
                    raise ValueError(f"Europe PMC lookup failed ({type(exc).__name__})") from exc
                result = {**hits, "records": [{**p, "abstract": (p["abstract"] or "")[:1000]}
                                              for p in hits["records"]]}
                location = f"artifacts/{uuid4().hex}.json"
                script = f"executions/{uuid4().hex}.py"
                source = Path(__file__).resolve().parents[1] / "literature.py"
                (root / script).write_bytes(source.read_bytes())
                write_json(root / location, hits)
                record = dict(operation=name, scope="retrieved bibliography",
                              purpose=args["query"], params=args, artifact=location,
                              sha256=digest(root / location), script=script, script_sha256=digest(root / script),
                              inputs={}, facts=hits)
                if hits["records"]:
                    eid = memory.save_memory("evidence", record, [], ["verified", "literature"])
                    update["evidence"] = [*state["evidence"], eid]
                    result = dict(evidence_id=eid, facts=result)
                    runtime.notebook.note(f"**Europe PMC retrieval**\n\n{args['query']}\n\n[Retrieved records]({location})",
                                          cell_id=record_cell_id(eid), kind="literature", evidence_id=eid)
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
                blocked_output = None
                if name == "execute_r":
                    try:
                        release.check((root / record["transcript"]).read_text(encoding="utf-8"), raw=True)
                        if record["status"] == "output_restricted":
                            raise OutputRestricted("R output exceeded the 2 MiB capture limit. "
                                                   "Return a smaller summary in the current R session.")
                    except OutputRestricted:
                        memory.update_memory(op, dict(status="output_restricted", content=dict(request=args, **record)),
                                             "R output retained locally")
                        raise
                    except ReleaseBlocked as error:
                        # Preserve local execution and evidence records for human review.
                        blocked_output = error
                if record["facts"].get("error") is not None:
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
                    eid = memory.save_memory("evidence", record, [op, *question_refs], ["verified"])
                    memory.update_memory(op, dict(status="completed", content=dict(request=args, evidence_id=eid, **record)),
                                         "Recorded output " + eid)
                    runtime.notebook.executions[op].metadata["evidence_id"] = eid
                    runtime.notebook.save()
                    update["evidence"] = [*state["evidence"], eid]
                    result = dict(evidence_id=eid, execution_id=op, facts=verify(memory, root, eid)["facts"])
                    image = next((a for a in record.get("files", []) if a["name"].endswith(".png")
                                  and a["bytes"] <= 768 * 1024), None)
                    if image:
                        _, png = view_file(root, image, 0, 1, [])
                if name == "execute_r":
                    if blocked_output:
                        raise blocked_output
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
        except ReleaseBlocked as error:
            # Keep the underlying execution and output local, without echoing the matched content.
            return dict(update, status="HUMAN_REQUIRED", reason=str(error), **error.diagnostic(stop_phase))
        except OutputRestricted as error:
            is_error = True
            result = dict(status="output_restricted", reason=str(error))
            if name == "execute_r":
                result["execution_id"] = op
        except ValidationError as error:
            is_error = True
            field = ".".join(map(str, error.absolute_path)) or "input"
            result = f"Invalid tool parameters at {field} ({error.validator}). Check the supplied tool schema."
        except (ValueError, KeyError) as error:
            is_error = True
            result = str(error).split("\n")[0][:300]
        try:
            update["last"] = log_reply(call, result, is_error, png)
        except ReleaseBlocked as error:
            return dict(update, status="HUMAN_REQUIRED", reason=str(error), **error.diagnostic("tool_reply"))
        entry = dict(action=name, purpose=str(args.get("purpose", args.get("reason", args.get("query", ""))))[:240],
                     evidence=result.get("evidence_id") if isinstance(result, dict) else None,
                     error=is_error)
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
                    release.check(call)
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
        except ReleaseBlocked as error:
            update.update(status="HUMAN_REQUIRED", reason=str(error), **error.diagnostic("tool_input"))
        except IntegrityError:
            update.update(status="FAILED", reason="Evidence integrity check failed",
                          stop_phase="tool_execution", error_type="IntegrityError")
        except (Exception, KeyboardInterrupt) as error:
            status = "HUMAN_REQUIRED" if isinstance(error, KeyboardInterrupt) else "FAILED"
            update.update(status=status, reason=f"Tool execution stopped ({type(error).__name__})",
                          stop_phase="tool_execution", error_type=type(error).__name__)
        if replies:
            update["last"] = replies[0] if len(replies) == 1 else replies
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
