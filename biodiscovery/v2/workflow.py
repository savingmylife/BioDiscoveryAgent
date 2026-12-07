"""A single checkpointed graph. Only controller-owned tools can produce facts."""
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
    ABANDON, DOCUMENTATION, EXECUTE, FINISH, LITERATURE, MEMORY, NOTE_TYPES, OBSERVE, OUTPUT, PLAN, READ, READ_NOTEBOOK, REVIEW, WRITE_MARKDOWN,
    SKILL, SKILL_RESOURCE, WRITE_NOTES, ConfiguredModel, ModelProtocolError, ModelResponse,
    append_model_trace, append_trace, redact_credentials,
    retryable_request,
)
from .context import ResearchContext, memory_summary, prepare_context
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


def compile_graph(manifest, root, model, runtime, skills, memory, saver):
    settings = manifest["context_limits"]
    model_settings = manifest["model_limits"]
    reserved = manifest.get("finalization_budget", 0)
    total_budget = manifest["budget"]
    research_budget = total_budget - reserved
    history_size = settings["history_items"]
    tools = deepcopy([PLAN, *([SKILL, SKILL_RESOURCE] if skills is not None else []),
                      *(OBSERVE if runtime.mode == "trusted" else [EXECUTE, DOCUMENTATION, ABANDON]),
                      MEMORY, WRITE_NOTES, READ, OUTPUT, READ_NOTEBOOK, *([LITERATURE] if manifest.get("literature") else []),
                      FINISH, WRITE_MARKDOWN, REVIEW])
    schemas = {tool["name"]: tool["input_schema"] for tool in tools}
    for schema in schemas.values():
        schema["properties"]["independent"] = dict(
            type="boolean", description=prompt("tools.independent"))
        if notes := schema["properties"].get("notes"):
            method_fields = notes["items"]["properties"]["methodology"]["properties"]
            if skills is None:
                method_fields.pop("skill_resources", None)
    if skills is not None:
        schemas["write_research_notes"]["properties"]["notes"]["description"] += (
            " " + prompt("tools.methodology_skill_sources"))
    schemas["read_artifact"]["properties"]["limit"]["maximum"] = settings["page_rows"]
    schemas["read_memory"]["properties"]["limit"]["maximum"] = settings["memory_page_records"]
    page_size = settings["output_chars"]
    skill_size = settings["skill_chars"]
    image_bytes = runtime.limits.image_mb << 20
    schemas["read_execution_output"]["properties"]["limit"]["maximum"] = page_size
    schemas["read_notebook"]["properties"]["limit"]["maximum"] = max(25, page_size)
    # Advertise notes once; the validator still accepts notes on their original tools.
    tools = [
        {**tool, "input_schema": {**tool["input_schema"], "properties": {
            key: value for key, value in tool["input_schema"]["properties"].items() if key != "notes"}}}
        if tool["name"] != "write_research_notes" and "notes" in tool["input_schema"]["properties"]
        else tool
        for tool in tools
    ]
    run_id = manifest["run_id"]
    native_refs = manifest.get("workflow") in {"biodiscovery-v2.2", "biodiscovery-v2.3"}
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
        if "claims" in args:
            args["claims"] = [resolve_arguments(state, dict(claim)) for claim in args["claims"]]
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

    def available(state):
        unavailable = {"write_markdown", "propose_finish"} if state["stage"] == "critic" else {"review"}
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

    context_builder = ResearchContext(manifest, runtime, skills, memory, short_reference, artifact_refs)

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
        base_tokens = (model_settings.get("critic_output_tokens", model_settings["output_tokens"])
                       if state["stage"] == "critic" else model_settings["output_tokens"])
        output_tokens = state.get("retry_output_tokens") or base_tokens
        context = context_builder.build(state, configured, offered, budget - state["calls"])
        context, exchanges, omitted = prepare_context(
            context, state, offered, settings["context_chars"], model_settings["context_tokens"],
            output_tokens, configured=configured,
            project=(lambda candidate, history: public_references(state, candidate, history)) if native_refs else None,
        )
        if context is None:
            return dict(status="FAILED", stop_phase="model_context", error_type="ContextBudgetExceeded",
                        reason="Required model context exceeds configured input budget")
        originals = {id(exchange["blocks"]): exchange for exchange in state.get("exchanges", [])}
        retained_exchanges = [originals.get(id(exchange["blocks"]), exchange) for exchange in exchanges]
        last = state.get("last")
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
                    update.update(exchanges=[*retained_exchanges, incomplete_exchange], omitted_exchanges=omitted)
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
            update.update(exchanges=retained_exchanges, omitted_exchanges=omitted)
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

    def methodology_sources(state, reference_state, body):
        refs = []
        for field, intent in (("observation_ids", "environment"), ("documentation_ids", "documentation")):
            if field not in body:
                continue
            ids = [resolve_reference(reference_state, value, "X") for value in body[field]]
            if len(ids) != len(set(ids)):
                raise ValueError("Duplicate methodological execution references")
            for key in ids:
                row = memory.read_memory(key)
                rec = row["content"]
                if (row["kind"] != "analysis" or row["status"] != "completed" or intent not in row["tags"]
                        or not rec.get("facts", {}).get("output", "").strip()):
                    raise ValueError(f"Expected a completed {intent} execution with recorded output")
                source = root / rec["transcript"]
                if not source.is_file() or digest(source) != rec["transcript_sha256"]:
                    raise ValueError("Methodological source transcript failed integrity validation")
            body[field] = ids
            refs.extend(ids)
        if "evidence_ids" in body:
            ids = resolve_arguments(reference_state, {"evidence_ids": body["evidence_ids"]})["evidence_ids"]
            for key in ids:
                if not verify_reference(state, key).get("execution_id"):
                    raise ValueError("Methodology evidence_ids must cite computational evidence")
            body["evidence_ids"] = ids
            refs.extend(ids)
        return refs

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
            method = note.get("methodology")
            if (note["kind"] == "methodology") != (method is not None):
                raise ValueError("Use methodology with kind=methodology")
            if method is not None:
                if question_id is None or method["question_version"] != memory.read_memory(question_id)["version"]:
                    raise ValueError("Methodology requires the current question ID and its exact version")
                if key and old["content"].get("question_id") != question_id:
                    raise ValueError("A methodology revision must retain its original question")
                refs.extend(methodology_sources(state, reference_state, method))
                for assumption in method.get("assumptions", []):
                    support = methodology_sources(state, reference_state, assumption)
                    if assumption["status"] in {"verified", "contradicted"} and not support:
                        raise ValueError("A checked assumption requires observation_ids or computational evidence_ids")
                    refs.extend(support)
                for item in method.get("skill_resources", []):
                    if skills is None or item["name"] not in reference_state["loaded"]:
                        raise ValueError("Load the cited skill before recording a methodological source")
                    try:
                        page = skills.resource(item["name"], item["path"], limit=skill_size)
                    except OSError as exc:
                        raise ValueError("Skill source unavailable") from exc
                    item["preview_sha256"] = sha256(page["text"].encode()).hexdigest()
                    item["preview_chars"] = len(page["text"])
                body["methodology"] = method
            hypothesis = note.get("hypothesis")
            if hypothesis is not None:
                if note["kind"] != "hypothesis" or question_id is None:
                    raise ValueError("Structured hypothesis requires kind=hypothesis and a question ID")
                if hypothesis["question_version"] != memory.read_memory(question_id)["version"]:
                    raise ValueError("Hypothesis requires the current question version")
                if key and old["content"].get("question_id") not in {None, question_id}:
                    raise ValueError("A hypothesis revision must retain its original question")
                refs.extend(methodology_sources(state, reference_state, hypothesis))
                prediction_ids = set()
                for prediction in hypothesis.get("predictions", []):
                    pid = prediction["prediction_id"]
                    if pid in prediction_ids or not prediction["prediction"].strip():
                        raise ValueError("Provide distinct prediction IDs and nonblank predictions")
                    prediction_ids.add(pid)
                    cited = set()
                    for relation in prediction.get("relations", []):
                        eid = resolve_reference(reference_state, relation["evidence_id"], "E")
                        if eid in cited:
                            raise ValueError("Use one relation per evidence ID within each prediction")
                        verify_reference(state, eid)
                        relation["evidence_id"] = eid
                        cited.add(eid)
                        refs.append(eid)
                body["hypothesis"] = hypothesis
            elif key and "hypothesis" in old["content"]:
                raise ValueError("Provide the complete structured hypothesis on revision")
            discovery = note.get("discovery")
            if discovery is not None:
                if (note["kind"] != "finding" or question_id is None
                        or discovery["question_version"] != memory.read_memory(question_id)["version"]):
                    raise ValueError("Discovery requires kind=finding and the current question version")
                if key and old["content"].get("question_id") not in {None, question_id}:
                    raise ValueError("A discovery revision must retain its original question")
                literature = resolve_arguments(reference_state, {
                    "evidence_ids": discovery.get("literature_ids", [])
                })["evidence_ids"]
                for eid in literature:
                    source = verify_reference(state, eid)
                    if source.get("operation") != "search_literature" or not source.get("facts", {}).get("records"):
                        raise ValueError("literature_ids must cite retrieved bibliographic records")
                if discovery.get("novelty_status") == "possible_increment" or "possible_increment" in discovery:
                    if (discovery.get("novelty_status") != "possible_increment" or not literature
                            or not discovery.get("possible_increment", "").strip()):
                        raise ValueError("A possible increment requires a comparison and retrieved literature")
                hypotheses = [resolve_reference(reference_state, value, "N")
                              for value in discovery.get("hypothesis_ids", [])]
                if len(set(hypotheses)) != len(hypotheses):
                    raise ValueError("Duplicate discovery hypothesis references")
                versions = {}
                for nid in hypotheses:
                    row = memory.read_memory(nid)
                    content = row["content"]
                    hypothesis_version = content.get("hypothesis", {}).get("question_version")
                    if (row["kind"] != "research_note" or row["status"] != "active"
                            or content.get("kind") != "hypothesis" or content.get("question_id") != question_id
                            or hypothesis_version not in {None, discovery["question_version"]}):
                        raise ValueError("Cite an active hypothesis for this question and version")
                    versions[nid] = row["version"]
                discovery.update(literature_ids=literature, hypothesis_ids=hypotheses, hypothesis_versions=versions)
                body["discovery"] = discovery
                refs.extend([*literature, *hypotheses])
            prepared.append((key, body, list(dict.fromkeys(refs)), status, reason))
        return prepared

    def save_notes(notes):
        saved = []
        for key, body, refs, status, reason in notes:
            if key:
                record = memory.update_memory(key, dict(content=body, refs=refs, status=status), reason)
                version = record["version"]
            else:
                if body["kind"] != "methodology" and (existing := memory.identical_active_note(body)):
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
            **{intent: ("analysis", intent) for intent in DISCOVERY_INTENTS},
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
            if key is not None and detailed and "scientific_review" in record["tags"] and "claims" in record["content"]:
                claims = record["content"]["claims"]
                remaining = max(0, page_size - len(json.dumps(item, ensure_ascii=False)))
                item["claims"] = []
                for claim in claims:
                    remaining -= len(json.dumps(claim, ensure_ascii=False)) + 2
                    if remaining < 0:
                        item["claims_truncated"] = True
                        break
                    item["claims"].append(claim)
                if requested := record["content"].get("requested_decision"):
                    item["requested_decision"] = requested
            if key is not None and detailed:
                for field in ("methodology", "hypothesis", "discovery"):
                    if field in record["content"]:
                        item[field] = record["content"][field]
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
            if name == "propose_finish" and state["stage"] != "research":
                raise ValueError("A proposal is already awaiting review. Submit proposals in the research phase.")
            if name == "review" and (not reviewed_proposal or reviewed_proposal != state.get("proposal_id")):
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
                resources = skills.resources(args["name"])
                result = dict(body=body, resources=resources, next_offset=page["next_offset"],
                              resource_roles={path: ("standalone_script" if path.startswith("scripts/")
                                                     else "reference") for path in resources})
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
                    result["observation_scope"] = "at_execution"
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
            elif name in runtime.operations or name in {"execute_r", "read_r_documentation"}:
                documentation = name == "read_r_documentation"
                if documentation:
                    args["intent"] = "documentation"
                    args["purpose"] = f"Read local R help for {args['package']}::{args['topic']}"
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
                tags = ["execution_started"]
                if discovery:
                    tags.append(args["intent"])
                op = memory.save_memory("analysis", dict(operation=name, request=args, question_id=key),
                                        question_refs, tags)
                references["X"].append(op)
                try:
                    if name == "execute_r":
                        record = runtime.execute(args["code"], args["purpose"], args.get("files", []),
                                                 execution_id=op, question_id=key)
                    elif documentation:
                        record = runtime.read_documentation(args["package"], args["topic"], execution_id=op)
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
                if record["status"] == "output_restricted":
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
                    result = dict(status=status, intent=args["intent"], execution_id=op, cell_id=record["cell_id"],
                                  observation_scope="at_execution", facts=record["facts"])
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
                if name in {"execute_r", "read_r_documentation"} and record["status"] != "output_restricted":
                    facts = result.get("facts", result)
                    output = facts["output"]
                    limit = min(page_size, 1600) if documentation else page_size
                    if documentation and output.startswith("BDA_R_DOC ") and "\n" in output:
                        result["documentation"] = json.loads(output.split("\n", 1)[0][len("BDA_R_DOC "):])
                    truncated = facts["truncated"] or len(output) > limit
                    facts.update(output=output[:limit], truncated=truncated)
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
            elif name == "review":
                if not args["reason"].strip():
                    raise ValueError("Provide a reason for the review decision.")
                proposal = state["proposal"]
                proposal_text = tuple(" ".join(proposal[field].split()) for field in ("interpretation", "limitations"))
                reviewed_claims = set()
                claim_refs = []
                for item in args["claims"]:
                    excerpt = " ".join(item["claim"].split())
                    if not excerpt or not any(excerpt in text for text in proposal_text):
                        raise ValueError("Each reviewed claim must quote an excerpt from the pending proposal.")
                    if excerpt in reviewed_claims or not item["reason"].strip():
                        raise ValueError("Provide one assessment with a reason for each distinct claim.")
                    if item["assessment"] == "supported" and not item["evidence_ids"]:
                        raise ValueError("A supported claim must cite verified evidence.")
                    reviewed_claims.add(excerpt)
                    claim_refs.extend(item["evidence_ids"])
                refs = list(dict.fromkeys([*proposal["evidence"], *claim_refs]))
                if args["decision"] == "accept":
                    if not reviewed_claims and (proposal["status"] != "INSUFFICIENT_DATA" or proposal["evidence"]):
                        raise ValueError("Acceptance requires claim assessments for this proposal.")
                    if any(item["assessment"] != "supported" for item in args["claims"]):
                        args.update(decision="reanalyze", requested_decision="accept")
                for key in refs:
                    verify_reference(reference_state, key)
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
            if (name == "execute_r" and is_error and isinstance(result, dict)
                    and "read_r_documentation" in offered and re.search(
                        r"unused argument|could not find function|no applicable method|no slot of name",
                        str(record["facts"].get("error") or ""), re.I)):
                result["documentation_hint"] = "If the installed interface is uncertain, query its package and topic with read_r_documentation."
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
                        "Continue in the current session or move to another question. "
                        "Recovery annotations are optional; use resume to associate a new result explicitly.")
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
        requires_stable_r = {"execute_r", "read_r_documentation", "review", "propose_finish", *runtime.operations}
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
                if (call["name"] == "read_r_documentation" or
                        call["name"] == "execute_r" and call["input"].get("intent") in DISCOVERY_INTENTS):
                    continue
                if call["name"] == "read_memory" and call["input"].get("kind") in DISCOVERY_INTENTS:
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
