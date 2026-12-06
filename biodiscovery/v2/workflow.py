"""A single checkpointed graph. Only controller-owned tools can produce facts."""
import os
import json
import re
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
from urllib.error import URLError
from typing import TypedDict

from jsonschema import ValidationError, validate
from langgraph.graph import END, START, StateGraph

from .model import (
    ABANDON, EXECUTE, FINISH, LITERATURE, MEMORY, NOTE_TYPES, OBSERVE, OUTPUT, PLAN, READ, READ_NOTEBOOK, REVIEW, WRITE_MARKDOWN,
    SKILL, SKILL_RESOURCE, WRITE_NOTES, ConfiguredModel, ModelProtocolError, ModelResponse,
    append_model_trace, append_trace, exchange_messages, redact_credentials,
    retryable_request,
)
from .prompts import prompt
from ..literature import DATABASE_NAMES, publication_keys, search_literature
from .artifacts import view_file
from .runtime import ApprovalRequired, digest, execution_status, write_json


DISCOVERY_INTENTS = {"environment", "documentation"}


class State(TypedDict, total=False):
    stage: str
    calls: int
    usage: list
    history: list
    last: dict | list
    exchanges: list
    omitted_exchanges: int
    actions: list
    response_blocks: list
    response_ready: bool
    stop_reason: str | None
    recovery: dict
    recovery_episodes: list
    request_retries: int
    request_feedback: str
    retry_output_tokens: int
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
    reference_ids: dict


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
    reserved = manifest.get("finalization_budget", 0)
    total_budget = manifest["budget"]
    research_budget = total_budget - reserved
    history_size = settings["history_items"]
    note_count = settings["context_notes"]
    tools = deepcopy([PLAN, *([SKILL, SKILL_RESOURCE] if skills is not None else []),
                      *(OBSERVE if runtime.mode == "trusted" else [EXECUTE, ABANDON]),
                      MEMORY, WRITE_NOTES, READ, OUTPUT, READ_NOTEBOOK, *([LITERATURE] if manifest.get("literature") else []),
                      FINISH, WRITE_MARKDOWN, REVIEW])
    schemas = {tool["name"]: tool["input_schema"] for tool in tools}
    for schema in schemas.values():
        schema["properties"]["independent"] = dict(
            type="boolean", description=prompt("tools.independent"))
    schemas["read_artifact"]["properties"]["limit"]["maximum"] = settings["page_rows"]
    schemas["read_memory"]["properties"]["limit"]["maximum"] = settings["memory_page_records"]
    page_size = settings["output_chars"]
    skill_size = settings["skill_chars"]
    image_bytes = runtime.limits.image_mb << 20
    schemas["read_execution_output"]["properties"]["limit"]["maximum"] = page_size
    schemas["read_notebook"]["properties"]["limit"]["maximum"] = max(25, page_size)
    run_id = manifest["run_id"]
    capability_catalog = manifest.get("workflow") == "biodiscovery-v2.3"
    native_refs = capability_catalog or manifest.get("workflow") == "biodiscovery-v2.2"
    references = {prefix: [] for prefix in ("X", "N", "P", "V")}
    artifact_labels = {}

    def request_limit(state):
        return total_budget if state["stage"] == "critic" and state.get("proposal") else research_budget

    def budget_end(state, reason):
        result = dict(status="BUDGET_EXHAUSTED", reason=reason)
        if reserved and not state.get("proposal"):
            result["stage"] = "finalization"
        if (recovery := state.get("recovery")) and recovery.get("started_turn"):
            result["recovery"] = dict(recovery, status="failed", ended_by="request_budget")
        return result

    def short_reference(keys, key, prefix):
        return f"{prefix}{keys.index(key) + 1:02d}"

    def reference_lists(state):
        return {**references, "Q": state["questions"], "E": state["evidence"]}

    def resolve_reference(state, value, prefixes):
        short = re.fullmatch(r"([A-Z])([0-9]{2,9})", value)
        if not short:
            return value
        prefix, digits = short.groups()
        if prefix not in prefixes:
            raise ValueError(f"Wrong reference type. Expected {' or '.join(prefixes)}; use an ID returned by the relevant tool.")
        index = int(digits)
        keys = state["questions"] if prefix == "Q" else state["evidence"] if prefix == "E" else (
            state.get("reference_ids", {}).get(prefix, []))
        if not 1 <= index <= len(keys) or value != f"{prefix}{index:02d}":
            raise ValueError(f"Unknown {prefix} reference in this run. Read its index or a previous tool result.")
        return keys[index - 1]

    def resolve_arguments(state, args):
        for field, prefixes in (("question_id", "Q"), ("evidence_id", "E"), ("execution_id", "X"),
                                ("record_id", "QEXNPV"), ("note_id", "N")):
            if field in args:
                args[field] = resolve_reference(state, args[field], prefixes)
        for field in ("evidence", "evidence_ids"):
            if field in args:
                refs = [resolve_reference(state, value, "E") for value in args[field]]
                if len(set(refs)) != len(refs):
                    raise ValueError("Duplicate evidence references resolve to the same ID")
                args[field] = refs
        if "recovery" in args:
            args["recovery"] = resolve_arguments(state, dict(args["recovery"]))
        return args

    def artifact_refs(files):
        result = []
        for i, item in enumerate(files, 1):
            label = f"A{i:02d}"
            artifact_labels[item["artifact_id"]] = label
            result.append(dict(artifact_ref=label, artifact_id=item["artifact_id"], name=item["name"]))
        return result

    def public_references(state, context, exchanges):
        labels = {key: f"{prefix}{i:02d}" for prefix, keys in reference_lists(state).items()
                  for i, key in enumerate(keys, 1)}
        labels.update(artifact_labels)

        def replace(value):
            if isinstance(value, str):
                return labels.get(value, value)
            if isinstance(value, list):
                return [replace(item) for item in value]
            if isinstance(value, dict):
                return {labels.get(key, key): replace(item) if key != "rows" else item
                        for key, item in value.items() if key not in {"question_ref", "evidence_ref", "artifact_ref"}}
            return value

        def replace_reply(reply):
            result = reply["result"]
            content = result["content"]
            if isinstance(content, list):
                text, *other = content
                content = [{**text, "text": json.dumps(replace(json.loads(text["text"])), ensure_ascii=False)}, *other]
            else:
                content = json.dumps(replace(json.loads(content)), ensure_ascii=False)
            return {**reply, "result": {**result, "content": content}}

        return replace(context), [
            {**exchange, "replies": [replace_reply(reply) for reply in exchange["replies"]]} for exchange in exchanges
        ]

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
        summaries = [memory_summary(item, run_id, page_size) for item in candidates[:note_count]]
        for item in summaries:
            if len(item["text"]) > 600:
                item.update(text=item["text"][:600], truncated=True)
        return summaries

    def public_facts(state, active_questions, configured):
        result = {}
        cited = (state.get("proposal") or {}).get("evidence", [])
        for key in state["evidence"]:
            record = memory.read_memory(key)["content"]
            facts = record["facts"]
            brief = dict(evidence_ref=short_reference(state["evidence"], key, "E"),
                         operation=record["operation"], purpose=record["purpose"][:240],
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
                brief["artifacts"] = artifact_refs(record["files"])
            result[key] = brief
        return result

    def available(state):
        unavailable = {"write_markdown" if state["stage"] == "critic" else "review"}
        if not state.get("recovery"):
            unavailable.add("abandon_recovery")
        return [tool for tool in tools if tool["name"] not in unavailable]

    def recovery_target(state, execution_id, *, include_exhausted=False):
        recovery = state.get("recovery") or {}
        if not recovery and include_exhausted:
            episodes = state.get("recovery_episodes", [])
            if episodes and episodes[-1].get("ended_by") == "local_recovery_limit":
                recovery = episodes[-1]
        return next((attempt for attempt in recovery.get("failures", [])
                     if attempt["execution_id"] == execution_id), None)

    def build_context(state, configured, offered):
        questions = {key: memory.read_memory(key)["content"] for key in state["questions"]}
        active = {key for key, item in questions.items() if item["status"] == "investigating"}
        open_questions = {key for key, item in questions.items() if item["status"] in {"investigating", "unresolved"}}
        context = dict(goal=manifest["goal"], background=manifest.get("background",""),
                       constraints=manifest.get("constraints",""), history=state.get("history", []), design=public_design, phase=state["stage"],
                       remaining_calls=request_limit(state) - state["calls"],
                       questions={key: {**item, "question_ref": short_reference(state["questions"], key, "Q"),
                                        "question": item["question"][:600], "reason": item["reason"][:240]}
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
        if capability_catalog:
            names = [tool["name"] for tool in offered]
            catalog = {"agent_tools": names}
            if environment := getattr(runtime, "environment", None):
                context["runtime"]["environment"] = environment
            if "execute_r" in names:
                permission = ("Per-cell local approval required." if runtime.mode == "reviewed"
                              else "Available in the isolated R session.")
                catalog["r_packages"] = dict(access="execute_r", status="available", permission=permission,
                                             description=prompt("runtime.r_discovery"))
                catalog["documentation"] = dict(access="execute_r", status="available", permission=permission,
                                                 description=prompt("runtime.r_documentation"))
            if "load_skill" in names and skills.index:
                catalog["skills"] = dict(index="skill_index", access=["load_skill", "read_skill_resource"],
                                         status="available", permission="Local indexed text only.")
            if "search_literature" in names:
                catalog["external_services"] = [
                    dict(name=DATABASE_NAMES[key], access="search_literature", database=key, status="enabled",
                         description="Published bibliographic records and abstracts.",
                         permission="Public search terms only. Service reachability is checked on use.")
                    for key in schemas["search_literature"]["properties"]["database"]["enum"]
                ]
            context["capabilities"] = catalog
        guide = state.get("active_guide")
        if state["stage"] == "research" and guide and 0 < state["calls"] - guide["turn"] <= 3:
            context["recent_guide"] = {key: value for key, value in guide.items() if key != "turn"}
        if state.get("request_feedback"):
            context["request_feedback"] = state["request_feedback"]
        if state.get("recovery"):
            context["execution_recovery"] = state["recovery"]
        if (episodes := state.get("recovery_episodes")) and episodes[-1].get("ended_by") == "local_recovery_limit":
            episode = episodes[-1]
            if state["calls"] - episode["ended_turn"] < 2:
                context["recent_recovery"] = episode
        if reserved:
            context["reserved_finalization_calls"] = reserved
        return context

    def decide(state):
        budget = request_limit(state)
        if state["calls"] >= budget:
            return budget_end(state, "Model request budget exhausted; findings and open questions retained")
        recovery = state.get("recovery", {})
        if state["stage"] != "critic" and recovery.get("started_turn") and state["calls"] - recovery["started_turn"] >= 3:
            question_ids = dict.fromkeys(item["question_id"] for item in recovery["failures"]
                                         if item.get("question_id"))
            unresolved = [key for key in question_ids
                          if memory.read_memory(key)["content"]["status"] in {"investigating", "unresolved"}]
            episode = dict(recovery, status="failed", ended_by="local_recovery_limit", ended_turn=state["calls"],
                           unresolved_question_ids=unresolved,
                           action="The local recovery window ended. The R session remains available. "
                                  "Choose whether to keep repairing, try another method, set the question aside, "
                                  "or investigate another question.")
            update = dict(recovery={}, recovery_episodes=[*state.get("recovery_episodes", []), episode])
            return {**update, **request_decision({**state, **update}, budget)}
        return request_decision(state, budget)

    def request_decision(state, budget):
        configured = isinstance(model, ConfiguredModel)
        offered = available(state)
        context = build_context(state, configured, offered)
        last = state.get("last")
        exchanges = list(state.get("exchanges", []))
        if not configured and last:
            replies = last if isinstance(last, list) else [last]
            exchanges = [dict(blocks=[reply["call"] for reply in replies], replies=replies)]
        omitted = state.get("omitted_exchanges", 0)
        if configured:
            recent = [exchange for exchange in exchanges if not exchange.get("discovery_only")
                      or state["calls"] - exchange["turn"] < 2]
            omitted += len(exchanges) - len(recent)
            exchanges = recent
        if omitted:
            context["omitted_tool_exchanges"] = omitted
        base_tokens = (model_settings.get("critic_output_tokens", model_settings["output_tokens"])
                       if state["stage"] == "critic" else model_settings["output_tokens"])
        output_tokens = state.get("retry_output_tokens") or base_tokens

        def text_reply(reply):
            result = reply["result"]
            if isinstance(result["content"], list):
                return {**reply, "result": {**result, "content": result["content"][:1]}}
            return reply

        text_exchanges = [{**exchange, "replies": [text_reply(reply) for reply in exchange["replies"]]}
                          for exchange in exchanges]

        def fits(candidate):
            feedback = ([message for exchange in text_exchanges for message in exchange_messages(exchange)]
                        if configured else text_exchanges[0]["replies"] if text_exchanges else None)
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
                             for reply in exchange["replies"]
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
            elif "recent_recovery" in context:
                context.pop("recent_recovery")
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
            append_model_trace(root, dict(turn=attempt, phase=state["stage"], kind=kind, payload=payload,
                                          retry=bool(state.get("request_retries"))))

        usage = None
        previous = exchanges[-1] if exchanges else None
        if not configured:
            previous = last if exchanges else None
        response = None
        try:
            if configured:
                wire_context, wire_exchanges = public_references(state, context, exchanges) if native_refs else (context, exchanges)
                response = model.turn(wire_context, offered, wire_exchanges[-1] if wire_exchanges else None,
                                      older_exchanges=wire_exchanges[:-1],
                                      audit=audit, output_tokens=output_tokens)
            else:
                audit("driver_context", dict(context=context, tools=offered, previous=previous))
                value = model.turn(context, offered, previous)
                if isinstance(value, ModelResponse):
                    response = value
                else:
                    action, usage = value
                    response = ModelResponse(action if isinstance(action, list) else [action], usage, "tool_use")
                audit("driver_action", dict(content=response.blocks, usage=response.usage,
                                            stop_reason=response.stop_reason))
            actions, usage = response.calls, response.usage
            if not response.blocks or any(not isinstance(block, dict) or block.get("type") not in {"text", "tool_use"}
                                          for block in response.blocks) or any(
                not isinstance(call, dict) or call.get("type") != "tool_use"
                or not isinstance(call.get("id"), str) or not call["id"].strip()
                or not isinstance(call.get("name"), str) or not call["name"].strip()
                or not isinstance(call.get("input"), dict)
                for call in actions
            ) or len({call["id"] for call in actions}) != len(actions):
                raise ModelProtocolError("Malformed tool calls or duplicate call IDs", usage, response=response)
        except KeyboardInterrupt:
            return dict(status="HUMAN_REQUIRED", calls=attempt, usage=[*state["usage"], usage],
                        reason="Model request interrupted", stop_phase="model_request", error_type="KeyboardInterrupt")
        except Exception as error:
            usage = getattr(error, "usage", usage)
            update = dict(calls=attempt, usage=[*state["usage"], usage], actions=[], response_ready=False)
            if isinstance(error, ModelProtocolError) and (invalid := error.response) is not None:
                public_text = [block for block in invalid.blocks
                               if isinstance(block, dict) and block.get("type") == "text" and block["text"].strip()]
                if public_text and configured:
                    incomplete_exchange = dict(blocks=public_text, replies=[], stop_reason=invalid.stop_reason,
                                               incomplete=True)
                    update.update(exchanges=[*exchanges, incomplete_exchange], omitted_exchanges=omitted)
            error_type = type(error).__name__
            if not retryable_request(error):
                return dict(update, status="FAILED", reason=f"Model request failed ({error_type})",
                            stop_phase="model_request", error_type=error_type)
            retries = state.get("request_retries", 0)
            if attempt >= budget or retries >= model_settings["retries"]:
                reason = f"Model request recovery ended ({error_type})"
                stop = budget_end(state, reason) if attempt >= budget else dict(status="PARTIAL", reason=reason)
                return dict(update, **stop, stop_phase="model_request", error_type=error_type)
            feedback = str(error) if isinstance(error, ModelProtocolError) else f"Temporary model request failure ({error_type})."
            if isinstance(error, ModelProtocolError) and error.truncated:
                output_tokens = min(output_tokens * 2, model_settings["max_output_tokens"])
                feedback += (" The previous response was incomplete and its tools were not executed. "
                             "Request complete tool calls with shorter code or fewer actions if needed.")
            return dict(update, request_retries=retries + 1, request_feedback=feedback,
                        retry_output_tokens=output_tokens)
        update = dict(actions=actions, calls=attempt, usage=[*state["usage"], usage],
                      response_blocks=response.blocks, stop_reason=response.stop_reason, response_ready=True,
                      request_retries=0, request_feedback="", retry_output_tokens=0)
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

    def prepare_notes(state, notes, reference_state):
        revisions = set()
        prepared = []
        for note in notes:
            note = resolve_arguments(reference_state, dict(note))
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
                if existing := memory.identical_active_note(body):
                    saved.append(dict(record_id=existing["id"], version=existing["version"], reused=True))
                    continue
                key = memory.save_memory("research_note", body, refs, [body["kind"]])
                references["N"].append(key)
                version = 1
            saved.append(dict(record_id=key, version=version))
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
            try:
                memory.read_memory(key, args.get("version"))
            except KeyError as exc:
                raise ValueError("Unknown record or version. Use an existing reference and revision from read_memory.") from exc
        offset, limit = args.get("offset", 0), args.get("limit", min(4, settings["memory_page_records"]))
        rows = memory.search_memory(args.get("query", ""), kind, limit + 1, key=key,
                                    version=args.get("version"), question_id=question_id, tag=tag, offset=offset,
                                    research_only=key is None and category is None)
        for record in rows[:limit]:
            if record["kind"] == "evidence":
                verify_reference(state, record["id"])
        records = []
        for record in rows[:limit]:
            detailed = args.get("detail", key is not None)
            item = memory_summary(record, run_id, min(600 if detailed else 160, max(1, page_size // limit)))
            if not detailed:
                for field in ("revision_reason", "reason", "rationale", "interpretation", "limitations", "error", "excerpt"):
                    item.pop(field, None)
            for field in ("text", "rationale", "interpretation", "limitations"):
                if isinstance(item.get(field), str):
                    item[field] = item[field][:600 if detailed else 160]
            key = record["id"]
            if key in state["questions"]:
                item["question_ref"] = short_reference(state["questions"], key, "Q")
            elif key in state["evidence"]:
                item["evidence_ref"] = short_reference(state["evidence"], key, "E")
            if item.get("artifacts"):
                for artifact, label in zip(item["artifacts"], artifact_refs(item["artifacts"])):
                    artifact["artifact_ref"] = label["artifact_ref"]
            records.append(item)
        return dict(records=records,
                    offset=offset, offset_unit="records", limit=limit,
                    next_offset=offset + limit if len(rows) > limit else None)

    def guide_excerpt(name, page, turn):
        text = page["text"][:1600]
        offset = page["offset"]
        next_offset = offset + len(text) if len(text) < len(page["text"]) else page["next_offset"]
        return dict(name=name, path="SKILL.md", offset=offset, text=text, next_offset=next_offset, turn=turn)

    def apply_one(state, call, offered, reviewed_proposal, reference_state):
        name, raw_args = call["name"], call["input"]
        args = {key: val for key, val in raw_args.items() if key not in {"notes", "independent"}}
        update = {}
        is_error = False
        png = None
        try:
            if redact_credentials(call) != call:
                raise ValueError("Remove the configured API credential from the tool arguments.")
            if name not in offered:
                raise ValueError("Tool was not offered for this request")
            validate(raw_args, schemas[name])
            args = resolve_arguments(reference_state, args)
            if name == "review" and reviewed_proposal != state.get("proposal_id"):
                raise ValueError("Review the proposal shown before this request")
            notes = prepare_notes(state, raw_args.get("notes", []), reference_state)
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
                result = dict(question_id=key, question_ref=short_reference(update.get("questions", state["questions"]),
                                                                           key, "Q"), version=version)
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
            elif name == "write_markdown":
                refs = args.get("evidence_ids", [])
                for key in refs:
                    verify_reference(state, key)
                result = runtime.notebook.write_markdown(args["markdown"], refs)
            elif name == "read_notebook":
                cell_id = args.get("cell_id")
                limit = args.get("limit", page_size if cell_id else 8)
                result = runtime.notebook.read_notebook(cell_id=cell_id, offset=args.get("offset", 0),
                                                        limit=limit, source_budget=page_size)
            elif name == "abandon_recovery":
                target = recovery_target(reference_state, args["execution_id"])
                if target is None:
                    raise ValueError("Use a failed execution from execution_recovery to abandon the analysis")
                episode = dict(state["recovery"], status="abandoned", target=target, reason=args["reason"])
                update.update(recovery={}, recovery_episodes=[*state.get("recovery_episodes", []), episode])
                result = dict(status="abandoned", execution_id=target["execution_id"])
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
                offset, limit = args.get("offset", 0), args.get("limit", page_size)
                with path.open(encoding="utf-8", newline="") as stream:
                    remaining = min(offset, path.stat().st_size)
                    while remaining and (skipped := stream.read(min(remaining, 65536))):
                        remaining -= len(skipped)
                    chunk = stream.read(limit + 1)
                result = dict(text=chunk[:limit], offset=offset, offset_unit="characters",
                              truncated=len(chunk) > limit, execution_id=execution["id"],
                              status=execution["status"], output_source=field, cell_id=rec["cell_id"],
                              next_offset=offset + limit if len(chunk) > limit else None)
                if rec.get("request", {}).get("intent") in DISCOVERY_INTENTS:
                    result["intent"] = rec["request"]["intent"]
                if rec.get("partial_result"):
                    result.update(partial_result=True, evidence_id=rec["evidence_id"])
            elif name == "read_artifact":
                parent = verify_reference(state, args["evidence_id"])
                files = parent.get("files", [])
                if re.fullmatch(r"A[0-9]{2,9}", args["name"]):
                    item = next((x for i, x in enumerate(files, 1) if args["name"] == f"A{i:02d}"), None)
                else:
                    item = next((x for x in files if args["name"] in (x["name"], x["artifact_id"])), None)
                if not item:
                    raise ValueError("Unknown artifact for this evidence. Use an A reference or filename listed for that evidence.")
                page, png = view_file(root, item, args.get("offset", 0),
                                      args.get("limit", min(25, settings["page_rows"])), args.get("columns", []),
                                      page_chars=page_size, image_bytes=image_bytes)
                result = dict(evidence_id=args["evidence_id"], execution_id=item["execution_id"],
                              artifact_id=item["artifact_id"], cell_id=item["cell_id"], facts=page)
            elif name == "search_literature":
                database = args.get("database", "europe_pmc")
                args.setdefault("limit", 5)
                try:
                    hits = search_literature(**args)
                except (URLError, TimeoutError, OSError, ValueError, KeyError, TypeError) as exc:
                    raise ValueError(f"{DATABASE_NAMES[database]} lookup failed ({type(exc).__name__})") from exc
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
                    runtime.notebook.record_literature(eid, location)
                else:
                    result["retrieval"] = location
                update["literature_seen"] = seen
            elif name in runtime.operations or name == "execute_r":
                discovery = args.get("intent") in DISCOVERY_INTENTS
                key = args.get("question_id")
                if key and key not in state["questions"]:
                    raise ValueError("Unknown research question")
                if recovery_action := args.get("recovery"):
                    if discovery:
                        raise ValueError("Capability queries do not change analysis recovery. Use an analysis intent to resume.")
                    linked_failure = recovery_target(reference_state, recovery_action["execution_id"],
                                                     include_exhausted=True)
                    if linked_failure is None:
                        raise ValueError("Use a failed execution from execution_recovery")
                    if key and linked_failure["question_id"] and key != linked_failure["question_id"]:
                        raise ValueError("Use the original question reference for this recovery attempt")
                    if not key and linked_failure["question_id"]:
                        key = args["question_id"] = linked_failure["question_id"]
                question_refs = [key] if key else []
                op = memory.save_memory("analysis", dict(operation=name, request=args, question_id=key),
                                        question_refs, ["execution_started"])
                references["X"].append(op)
                try:
                    if name == "execute_r":
                        record = runtime.execute(args["code"], args["purpose"], args.get("files", []),
                                                 execution_id=op, question_id=key)
                    else:
                        record = runtime.observe(name, args["purpose"], execution_id=op, question_id=key)
                except ApprovalRequired as exc:
                    memory.update_memory(op, dict(status="needs_approval"), str(exc))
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
                elif discovery:
                    status = record["status"]
                    memory.update_memory(op, dict(status=status, content=dict(request=args, **record)),
                                         "Recorded local capability query")
                    result = dict(status=status, intent=args["intent"], execution_id=op, facts=record["facts"])
                    is_error = status == "code_error"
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
                    update["evidence"] = [*state["evidence"], eid]
                    result = dict(evidence_id=eid, execution_id=op, facts=verify(memory, root, eid)["facts"])
                    if partial:
                        is_error = True
                        result.update(status=status, partial_result=True, note=(
                            "Cite this evidence only for output produced before the recorded error. "
                            "The execution failed and may have left partial assignments."
                        ))
                cell = runtime.notebook.executions[op]
                runtime.notebook.record_result(cell, result.get("evidence_id"))
                result["cell_id"] = cell.id
                if result.get("evidence_id"):
                    result["artifacts"] = artifact_refs(record.get("files", []))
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
                refs = args.setdefault("evidence", [])
                for key in refs:
                    verify_reference(state, key)
                if args["status"] == "COMPLETED" and (not refs or args["outcome"] == "UNRESOLVED"):
                    raise ValueError("Completion requires an evidence-backed result")
                if args["status"] == "INSUFFICIENT_DATA" and args["outcome"] != "UNRESOLVED":
                    raise ValueError("Insufficient data requires an unresolved outcome")
                pid = memory.save_memory("critique", args, refs, ["proposal"])
                references["P"].append(pid)
                update.update(proposal=args, proposal_id=pid)
                if args.get("request_review"):
                    update["stage"] = "critic"
                    result = dict(proposal_id=pid, status="submitted_for_review")
                    runtime.notebook.record_proposal(pid, args, "pending", "INCOMPLETE")
                else:
                    update.update(status=args["status"], reason="Model ended the study without requesting review")
                    result = dict(proposal_id=pid, status="unreviewed")
                    runtime.notebook.record_proposal(pid, args, "unreviewed", args["status"])
            else:
                refs = state["proposal"]["evidence"]
                if args["decision"] == "accept":
                    for key in refs:
                        verify_reference(state, key)
                rid = memory.save_memory("critique", args, [state["proposal_id"], *refs], ["scientific_review"])
                references["V"].append(rid)
                update["review"] = dict(args, review_id=rid, proposal_id=state["proposal_id"])
                if args["decision"] == "accept":
                    update.update(status=state["proposal"]["status"], reason=args["reason"])
                else:
                    update.update(stage="research", proposal={}, proposal_id="")
                    runtime.notebook.record_proposal(state["proposal_id"], state["proposal"],
                                                     "returned for analysis", "INCOMPLETE")
                result = update["review"]
            if notes:
                saved = save_notes(notes)
                result = dict(result, research_notes=saved)
            if isinstance(result, dict) and result.get("evidence_id") in update.get("evidence", state["evidence"]):
                result["evidence_ref"] = short_reference(update.get("evidence", state["evidence"]),
                                                         result["evidence_id"], "E")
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
            if isinstance(result, dict):
                message = result.get("error") or result.get("reason") or result.get("facts", {}).get("error")
                entry["message"] = str(message or result.get("status"))[:400]
            else:
                entry["message"] = result[:400]
            entry["failure_kind"] = result["status"] if isinstance(result, dict) else "tool_error"
        if name == "execute_r" and isinstance(result, dict) and args.get("intent") not in DISCOVERY_INTENTS:
            recovery = state.get("recovery", {})
            if not recovery and args.get("recovery"):
                recovery = dict(failures=[linked_failure])
            if recovery:
                action = args.get("recovery", {}).get("action", "diagnose")
                target = args.get("recovery", {}).get("execution_id", recovery["failures"][0]["execution_id"])
                step = dict(action=action, target_execution_id=target, execution_id=result["execution_id"],
                            status=result["status"], evidence_id=result.get("evidence_id"))
                recovery = dict(recovery, attempts=[*recovery.get("attempts", []), step],
                                status={"diagnose": "diagnosing", "validate": "repair_validation",
                                        "resume": "resuming"}[action])
                if args.get("recovery") and not recovery.get("started_turn"):
                    recovery["started_turn"] = max(1, state["calls"] - 1)
                update["recovery"] = recovery
            if result.get("status") == "code_error":
                error = str(result.get("facts", result).get("error", ""))[:400]
                prior = recovery.get("failures", [])
                attempt = dict(execution_id=result["execution_id"], error=error, purpose=args["purpose"][:240],
                               turn=state["calls"], code_sha256=sha256(args["code"].encode("utf-8")).hexdigest(),
                               question_id=args.get("question_id"))
                failures = [*prior, attempt]
                update["recovery"] = dict(recovery, consecutive=recovery.get("consecutive", 0) + 1, failures=failures,
                                          repeated=any(item["error"] == error for item in prior),
                                          started_turn=recovery.get("started_turn") or (
                                              state["calls"] if recovery.get("consecutive", 0) else None),
                                          status="analysis_failed" if not recovery.get("started_turn")
                                          and not recovery.get("consecutive") else recovery["status"])
                if update["recovery"]["started_turn"]:
                    if not recovery.get("started_turn"):
                        update["recovery"]["status"] = "diagnosing"
                    update["recovery"]["action"] = (
                        "Link diagnosis, repair verification or resumption to a failed execution. "
                        "Use abandon_recovery if the analysis should stop.")
            elif recovery and not is_error:
                update["recovery"]["consecutive"] = 0
                if action == "resume" and result.get("evidence_id"):
                    episode = dict(recovery, status="recovered", target=linked_failure,
                                   resolution_execution_id=result["execution_id"], resolution_evidence_id=result["evidence_id"])
                    update.update(recovery={}, recovery_episodes=[*state.get("recovery_episodes", []), episode])
        update["history"] = [*state.get("history", []), entry][-history_size:]
        return update

    def apply(state):
        offered = {tool["name"] for tool in available(state)}
        reviewed_proposal = state.get("proposal_id")
        update = {}
        replies = []
        failed = False
        r_state_uncertain = False
        requires_stable_r = {"execute_r", "review", "propose_finish", *runtime.operations}
        blocks = state["response_blocks"]
        try:
            for block in blocks:
                if block["type"] == "text":
                    continue
                call = block
                if update.get("status"):
                    reply = log_reply(call, "Skipped after a terminal action.", True)
                elif failed and (call["input"].get("independent") is not True
                                 or r_state_uncertain and call["name"] in requires_stable_r):
                    reply = log_reply(call, "Skipped after an earlier error. Dependencies or R state are uncertain.", True)
                else:
                    try:
                        action_update = apply_one({**state, **update}, call, offered, reviewed_proposal, state)
                    except (Exception, KeyboardInterrupt) as error:
                        status = "HUMAN_REQUIRED" if isinstance(error, KeyboardInterrupt) else "FAILED"
                        reason = ("Evidence integrity check failed" if isinstance(error, IntegrityError)
                                  else f"Tool execution stopped ({type(error).__name__})")
                        update.update(status=status, reason=reason, stop_phase="tool_execution",
                                      error_type=type(error).__name__)
                        reply = log_reply(call, reason, True)
                    else:
                        reply = action_update.pop("last")
                        update.update(action_update)
                        if reply["result"]["is_error"]:
                            failed = True
                            failure = update.get("history", [{}])[-1].get("failure_kind")
                            r_state_uncertain |= failure in {"code_error", "output_restricted"}
                replies.append(reply)
        except (Exception, KeyboardInterrupt) as error:
            status = "HUMAN_REQUIRED" if isinstance(error, KeyboardInterrupt) else "FAILED"
            update.update(status=status, reason=f"Could not record the response ({type(error).__name__})",
                          stop_phase="notebook_recording", error_type=type(error).__name__)
        update["last"] = replies[0] if len(replies) == 1 else replies
        update["reference_ids"] = {prefix: list(keys) for prefix, keys in reference_lists({**state, **update}).items()}
        if "exchanges" in state and len(replies) == len(state["actions"]):
            discovery_only = bool(replies)
            for reply in replies:
                call = reply["call"]
                if call["name"] == "execute_r" and call["input"].get("intent") in DISCOVERY_INTENTS:
                    continue
                content = reply["result"]["content"]
                if call["name"] == "read_execution_output" and isinstance(content, str):
                    record = json.loads(content)
                    if isinstance(record, dict) and record.get("intent") in DISCOVERY_INTENTS:
                        continue
                discovery_only = False
                break
            exchange = redact_credentials(dict(blocks=blocks, replies=replies, stop_reason=state["stop_reason"],
                                                turn=state["calls"], discovery_only=discovery_only))
            update["exchanges"] = [*state["exchanges"], exchange]
        next_state = {**state, **update}
        if state["calls"] >= request_limit(next_state) and not next_state.get("status"):
            update.update(budget_end(next_state, "Model request budget exhausted; findings and open questions retained"))
        return update

    builder = StateGraph(State)
    builder.add_node("decide", decide)
    builder.add_node("apply", apply)
    builder.add_edge(START, "decide")
    builder.add_conditional_edges("decide", lambda s: END if s.get("status") else "apply" if s["response_ready"] else "decide", ["apply", "decide", END])
    builder.add_conditional_edges("apply", lambda s: END if s.get("status") else "decide", ["decide", END])
    return builder.compile(checkpointer=saver)
