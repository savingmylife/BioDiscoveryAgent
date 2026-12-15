"""A single checkpointed graph. Only controller-owned tools can produce facts."""
import csv
import json
import os
import re
import sys
from time import monotonic
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from typing import TypedDict

from jsonschema import ValidationError, validate
from langgraph.graph import END, START, StateGraph

from .skill_calls import (LOCAL_RESOURCES, UnregisteredOperation, bind_sequence_references, catalog, check_named_arguments, compile_call,
                          operation_provenance, operation_hint, signatures, validate_design, validate_script_paths, validate_sequence)
from .model import (
    DOCUMENTATION, EXECUTE, FINISH, RECORD_EVIDENCE, MEMORY, NOTE_TYPES, OBSERVE, OUTPUT, READ, READ_NOTEBOOK, WRITE_MARKDOWN,
    SKILL, SKILL_RESOURCE, THINKING_BLOCK_TYPES, WRITE_NOTES, ConfiguredModel, ModelProtocolError, ModelResponse,
    ThinkingReplayRejected,
    append_model_trace, append_trace, redact_credentials,
    retryable_request,
)
from .literature import Literature, SEARCH, READ_PAPER, citation, literature_passage_budget
from .context import ResearchContext, configured_research_soft_limit, memory_summary, prepare_context
from .artifacts import view_file
from .runtime import ApprovalRequired, check_dataset, digest, execution_status, strip_progress


DISCOVERY_INTENTS = {"environment", "documentation"}


class State(TypedDict, total=False):
    calls: int
    usage: list
    history: list
    last: dict | list
    exchanges: list
    actions: list
    response_blocks: list
    response_ready: bool
    stop_reason: str | None
    request_retries: int
    request_feedback: str
    retry_output_tokens: int
    research_output_tokens: int
    conclusion: dict
    status: str
    reason: str
    stop_phase: str
    error_type: str
    evidence: list
    loaded: dict
    reference_ids: dict
    context_budget: dict


def cited_interpretations(blocks, evidence):
    labels = {f"E{i:02d}" for i in range(1, len(evidence) + 1)}
    for block in blocks:
        if block["type"] != "text":
            continue
        for paragraph in re.split(r"\n\s*\n", block["text"].strip()):
            if re.search(r"E[0-9]+\s*[-–—~至]\s*E?[0-9]+", paragraph):
                continue
            refs = list(dict.fromkeys(re.findall(r"(?<![A-Za-z0-9_])E[0-9]+(?![A-Za-z0-9_])", paragraph)))
            if refs and labels.issuperset(refs):
                yield dict(kind="interpretation", text=paragraph, evidence_ids=refs)


class IntegrityError(Exception):
    pass


def verify_archive(root, data):
    sources = {**data["inputs"], data["script"]: data["script_sha256"], data["artifact"]: data["sha256"]}
    sources.update({f["path"]: f["sha256"] for f in data.get("files", [])})
    for field in ("transcript", "output_blocks"):
        if field in data:
            sources[data[field]] = data[field + "_sha256"]
    if any(not (root / path).is_file() or digest(root / path) != checksum
           for path, checksum in sources.items()):
        raise IntegrityError("Registered computation or evidence has changed")
    if "facts" in data and json.loads((root / data["artifact"]).read_text()) != data["facts"]:
        raise IntegrityError("Registered computation or evidence has changed")


def verify_execution(memory, root, key):
    row = memory.read_memory(key)
    data = row["content"]
    if (row["kind"] != "analysis" or row["status"] != "completed" or data.get("partial_result") or
            data.get("facts", {}).get("error") or data.get("request", {}).get("intent") in DISCOVERY_INTENTS):
        raise ValueError("Evidence requires completed scientific executions without partial errors")
    verify_archive(root, data)
    return data


def verify(memory, root, key, version=None):
    record = memory.read_memory(key, version)
    if record["kind"] != "evidence" or "verified" not in record["tags"]:
        raise ValueError("Expected a verified evidence ID")
    data = record["content"]
    if "execution_ids" in data:
        ids = data["execution_ids"]
        if not ids or len(set(ids)) != len(ids) or record["refs"] != [*ids, *data.get("related_ids", [])]:
            raise IntegrityError("Selected evidence has invalid provenance")
        executions = []
        files = []
        for execution_id in ids:
            execution = verify_execution(memory, root, execution_id)
            files.extend(execution.get("files", []))
            executions.append({"execution_id": execution_id, **{field: execution[field] for field in
                               ("artifact", "cell_id", "script", "transcript", "provenance") if field in execution}})
        if any(file not in files for file in data.get("artifacts", [])):
            raise IntegrityError("Selected artifacts do not belong to the supporting executions")
        return {**data, "version": record["version"], "executions": executions}
    execution_id = data.get("execution_id")
    if not execution_id:
        raise IntegrityError("Evidence is missing its recorded execution")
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
    verify_archive(root, data)
    return data


def build_scientific_session(manifest, root, runtime, skills, memory, *, audit_call_ids=False):
    settings = manifest["context_limits"]
    tools = deepcopy([*([SKILL, SKILL_RESOURCE] if skills is not None else []),
                      *(OBSERVE if runtime.mode == "trusted" else [EXECUTE, DOCUMENTATION]),
                      SEARCH, READ_PAPER, MEMORY, WRITE_NOTES, READ, OUTPUT, READ_NOTEBOOK,
                      FINISH, WRITE_MARKDOWN, RECORD_EVIDENCE])
    schemas = {tool["name"]: tool["input_schema"] for tool in tools}
    notes_schema = schemas["write_research_notes"]["properties"]["notes"]
    properties = notes_schema["items"]["properties"]
    properties["record_id"] = {**properties["note_id"], "description": "Alias for note_id when revising a note."}
    notes_schema["description"] = (
        "Submit computation and literature notes together. Computation notes may cite E, L and earlier N in evidence_ids "
        "and optionally include basis and impact. For new literature notes use source_id, basis and impact "
        "without evidence_ids. Revise an existing note with note_id (or record_id), kind, text and reason. "
        "Literature revisions retain omitted source, basis and impact."
    )
    scripts = manifest.get("skill_scripts_sha256", {})
    operations = catalog(skills, scripts) if skills and scripts and "execute_r" in schemas else {}
    if "execute_r" in schemas:
        properties = schemas["execute_r"]["properties"]
        properties["notes"] = deepcopy(notes_schema)
        archived_paths = dict(type="array", uniqueItems=True, items=dict(type="string"),
                              description="Archived paths in Skill-name/scripts/file.R format.")
        if skills is not None and scripts:
            properties["scripts"] = archived_paths
    if operations:
        schemas["execute_r"]["required"].remove("code")
        fields = dict(operation=dict(type="string", description="Operation ID from skill_index or load_skill."),
                      dependencies=archived_paths,
                      arguments=dict(type="object", description='Named R arguments. Use {"$ref":"obj"} or '
                                     '{"$ref":"X01","field":"expression"} for stored objects.'),
                      purpose=properties["purpose"], notes=properties["notes"])
        schemas["run_skill"] = dict(type="object", properties=fields, additionalProperties=False,
                                    required=["purpose", "operation", "arguments"])
        tools.insert(0, dict(name="run_skill", input_schema=schemas["run_skill"], description=(
            "Run a catalog computation, query or plot listed in skill_index or load_skill. Shared and same-Skill scripts load automatically.")))
        step_fields = {key: fields[key] for key in ("operation", "arguments", "dependencies", "purpose")}
        step_fields["id"] = dict(type="string", pattern="^[A-Za-z][A-Za-z0-9_]{0,31}$")
        schemas["run_skill_sequence"] = dict(type="object", additionalProperties=False, required=["steps"],
            properties={"steps": dict(type="array", minItems=1, maxItems=6,
                items=dict(type="object", additionalProperties=False, properties=step_fields,
                           required=["id", "operation", "arguments", "purpose"]))})
        tools.insert(1, dict(name="run_skill_sequence", input_schema=schemas["run_skill_sequence"],
            description="Chain up to six catalog operations in order. Use $ref: @step_id for a prior step "
                        "and optionally field. Each successful step archives its own evidence; stop at first failure. "
                        "Use separate calls when a scientific decision depends on an intermediate result."))
        properties["inputs"] = dict(type="array", items=dict(
            type="object", additionalProperties=False, required=["name", "ref"], properties={
                "name": dict(type="string", pattern="^[A-Za-z][A-Za-z0-9_]*$"),
                "ref": dict(type="string", pattern="^X[0-9]{2,9}$"),
            }), description='Bind existing objects in custom R, e.g. [{"name":"prior","ref":"X01"}] '
                            'makes skill_inputs$prior available.')
        properties["capability_gap"] = dict(type="string", minLength=1,
            description="Specific capability missing from run_skill. Calling catalog functions manually does not qualify.")
        execute_tool = next(tool for tool in tools if tool["name"] == "execute_r")
        execute_tool["description"] = "Custom R outside the Skill catalog. " + EXECUTE["description"]
    for schema in schemas.values():
        schema["properties"]["independent"] = dict(
            type="boolean", description="True only if the call can safely run without preceding calls in this response.")
    schemas["read_artifact"]["properties"]["limit"]["maximum"] = settings["page_rows"]
    schemas["read_memory"]["properties"]["limit"]["maximum"] = settings["memory_page_records"]
    page_size = settings["output_chars"]
    skill_size = settings["skill_chars"]
    image_bytes = runtime.limits.image_mb << 20
    schemas["read_execution_output"]["properties"]["limit"]["maximum"] = page_size
    schemas["read_memory"]["properties"]["text_limit"]["maximum"] = page_size
    if skills is not None:
        schemas["read_skill_resource"]["properties"]["limit"]["maximum"] = skill_size
    schemas["read_notebook"]["properties"]["limit"]["maximum"] = max(25, page_size)
    run_id = manifest["run_id"]
    references = {"X": [], "N": [], "L": []}
    literature = Literature(page_size)
    offered = {tool["name"] for tool in tools}
    artifact_labels = {}

    def short_reference(keys, key, prefix):
        return f"{prefix}{keys.index(key) + 1:02d}"

    restored = False
    recovered_evidence = []

    def restore_references(state):
        nonlocal restored
        if restored:
            return
        for prefix, keys in references.items():
            if not keys:
                keys.extend(state.get("reference_ids", {}).get(prefix, []))
        if memory is not None:
            # SQLite can commit before the corresponding graph checkpoint.
            recovered_evidence.extend(state.get("reference_ids", {}).get("E", state.get("evidence", [])))
            maps = {**references, "E": recovered_evidence}
            for label, key in sorted(memory.numbered_records(), key=lambda tagged: (
                    tagged[0][0], int(tagged[0][1:]) if tagged[0][1:].isdigit() else 0)):
                if re.fullmatch(r"[EXLN][0-9]{2,9}", label):
                    keys = maps[label[0]]
                    if int(label[1:]) == len(keys) + 1 and key not in keys:
                        keys.append(key)
            for key in references["L"]:
                offset = 0
                while page := memory.search_memory(key=key, limit=100, offset=offset):
                    for record in page:
                        if source := record["content"].get("literature"):
                            literature.restore(source)
                    offset += len(page)
        exchanges = state.get("exchanges", [])
        last = state.get("last")
        replies = [reply for exchange in exchanges for reply in exchange["replies"]]
        if last and not exchanges:
            replies = last if isinstance(last, list) else [last]
        for reply in replies:
            result = reply["result"]
            if reply["call"]["name"] in {"search_literature", "read_literature"} and not result["is_error"]:
                body = json.loads(result["content"])
                for row in body.get("results", [body]):
                    literature.restore(row)
        restored = True

    def reference_lists(state):
        restore_references(state)
        return {**{prefix: list(keys) for prefix, keys in references.items()}, "E": list(dict.fromkeys([*state["evidence"], *recovered_evidence]))}

    def resolve_reference(state, value, prefixes):
        restore_references(state)
        short = re.fullmatch(r"([A-Z])([0-9]{2,9})", value)
        if not short:
            return value
        prefix, digits = short.groups()
        if prefix not in prefixes:
            raise ValueError(f"Wrong reference type. Expected {' or '.join(prefixes)}; use an ID returned by the relevant tool.")
        index = int(digits)
        keys = state["evidence"] if prefix == "E" else state.get("reference_ids", {}).get(
            prefix, references.get(prefix, []))
        if not 1 <= index <= len(keys) or value != f"{prefix}{index:02d}":
            raise ValueError(f"Unknown {prefix} reference in this run. Read its index or a previous tool result.")
        return keys[index - 1]

    def resolve_arguments(state, args):
        for field, prefixes in (("evidence_id", "E"), ("execution_id", "X"),
                                ("record_id", "EXNL"), ("note_id", "NL")):
            if field in args:
                args[field] = resolve_reference(state, args[field], prefixes)
        for field in ("evidence", "evidence_ids"):
            if field in args:
                if field == "evidence_ids" and any(value in state.get("reference_ids", {}).get("X", [])
                        or re.fullmatch(r"X[0-9]{2,9}", value) for value in args[field]):
                    raise ValueError("Use record_evidence to promote valuable X executions before citing them in notes.")
                refs = [resolve_reference(state, value, "ELN" if field == "evidence_ids" else "E") for value in args[field]]
                if len(set(refs)) != len(refs):
                    raise ValueError("Duplicate evidence references resolve to the same ID")
                args[field] = refs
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
                        for key, item in value.items()
                        if key not in {"evidence_ref", "artifact_ref"}
                        or (key == "evidence_ref" and "evidence_id" not in value)}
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

        visible_context = {key: value if key in {"design", "_wire_state"} else replace(value) for key, value in context.items()}
        return visible_context, [
            {**exchange, "replies": [replace_reply(reply) for reply in exchange["replies"]]} for exchange in exchanges
        ]

    def verify_reference(state, key):
        if key not in state["evidence"]:
            raise ValueError("Evidence must belong to this run")
        return verify(memory, root, key)

    declarations = {name: signatures(skills, operations, name) for name in skills.index} if operations else {}
    skill_index = skills.operation_index(declarations) if operations else None
    context_builder = ResearchContext(manifest, runtime, skills, memory, short_reference, artifact_refs,
                                      skill_index=skill_index)

    def log_reply(call, result, is_error, images=(), *, http_audit=()):
        content = json.dumps(result, ensure_ascii=False)
        if images:
            content = [dict(type="text", text=content), *(dict(type="image", source=dict(
                type="base64", media_type=mime, data=data)) for mime, data in images)]
        reply = dict(call=call, result=dict(type="tool_result", tool_use_id=call["id"],
                                            is_error=is_error, content=content))
        append_trace(root / "tool_calls.jsonl", dict(reply, literature_http=http_audit) if http_audit else reply)
        return reply

    def prepare_notes(reference_state, notes):
        restore_references(reference_state)
        revisions = set()
        prepared = []
        for item in notes:
            note = dict(item)
            if "record_id" in note:
                if "note_id" in note:
                    raise ValueError("Provide only one revision ID")
                note["note_id"] = note.pop("record_id")
            note = resolve_arguments(reference_state, note)
            if not note["text"].strip():
                raise ValueError("A research note requires nonblank text")
            evidence_ids = note.get("evidence_ids", [])
            external = reference_state.get("reference_ids", {}).get("L", [])
            linked = [key for key in evidence_ids if key in external]
            note_keys = reference_state.get("reference_ids", {}).get("N", [])
            linked_notes = [key for key in evidence_ids if key in note_keys]
            evidence_ids = [key for key in evidence_ids if key not in external and key not in note_keys]
            for key in evidence_ids:
                verify_reference(reference_state, key)
            key, reason = note.get("note_id"), note.get("reason")
            if key:
                if (key not in [*reference_state.get("reference_ids", {}).get("N", []), *external]
                        or memory.read_memory(key)["kind"] != "research_note"):
                    raise ValueError("Expected an existing research note ID in this run")
                if not reason or not reason.strip() or key in revisions:
                    raise ValueError("A note revision requires a nonblank reason and a unique note ID")
                revisions.add(key)
            elif reason is not None:
                raise ValueError("Provide a revision reason only with an existing note ID")
            body = dict(kind=note["kind"], text=note["text"], evidence_ids=evidence_ids, attribution="model")
            if key and note["kind"] == "interpretation":
                if memory.read_memory(key)["content"].get("origin") == "write_markdown":
                    body["origin"] = "write_markdown"
            if linked_notes:
                if key in note_keys and any(note_keys.index(ref) >= note_keys.index(key) for ref in linked_notes):
                    raise ValueError("A revised N note may only cite earlier N notes.")
                body["note_ids"] = [short_reference(note_keys, ref, "N") for ref in linked_notes]
            if linked:
                body["literature_ids"] = [short_reference(external, ref, "L") for ref in linked]
            if key in external:
                if "evidence_ids" in note:
                    raise ValueError("Literature notes do not accept evidence_ids. Use a separate computation note.")
                prior = memory.read_memory(key)["content"]
                source = literature.sources.get(note["source_id"]) if "source_id" in note else prior["literature"]
                impact = note.get("impact", prior["impact"])
                if not source or not impact.strip():
                    raise ValueError("A literature revision requires a valid source and nonblank impact")
                body.update(literature=source, basis=note.get("basis", prior["basis"]), impact=impact)
                if "evidence_ids" not in note:
                    for field in ("evidence_ids", "literature_ids"):
                        if field in prior:
                            body[field] = prior[field]
            elif "source_id" in note:
                source = literature.sources.get(note.get("source_id"))
                if not source or not note.get("basis") or not note.get("impact", "").strip() or key or "evidence_ids" in note:
                    raise ValueError("New external knowledge needs a returned passage source_id, basis and impact only alongside kind and text")
                body.update(literature=source, basis=note["basis"], impact=note["impact"])
            else:
                body.update({field: note[field] for field in ("basis", "impact") if field in note})
            prepared.append((key, body, reason))
        return prepared

    def save_notes(notes):
        saved = []
        for key, body, reason in notes:
            refs, tags = list(body["evidence_ids"]), [body["kind"]]
            refs.extend(references["L"][int(label[1:])-1] for label in body.get("literature_ids", []))
            refs.extend(references["N"][int(label[1:])-1] for label in body.get("note_ids", []))
            prefix = "L" if "literature" in body else "N"
            label = short_reference(references[prefix], key, prefix) if key else f"{prefix}{len(references[prefix]) + 1:02d}"
            tags.append(label)
            if key:
                record = memory.update_memory(key, dict(content=body, refs=refs, tags=tags), reason)
                version = record["version"]
            else:
                if existing := memory.identical_active_note(body):
                    saved.append(dict(record_id=existing["id"], version=existing["version"], reused=True))
                    if prefix == "L":
                        saved[-1]["literature_id"] = short_reference(references["L"], existing["id"], "L")
                    continue
                key = memory.save_memory("research_note", body, refs, tags)
                references[prefix].append(key)
                version = 1
            if prefix == "L":
                source = body["literature"]
                runtime.notebook.write_markdown(
                    f"### {label} · v{version} · {body['basis']} · {body['kind']}\n\n{body['text']}\n\n"
                    f"科研判断与后续分析 — {body['impact']}\n\n" + citation(source),
                    [], kind="literature_knowledge")
            saved.append(dict(record_id=key, version=version))
            if prefix == "L":
                saved[-1]["literature_id"] = label
        return saved

    def archived_artifact(executions, name):
        parent, separator, filename = name.partition("/")
        if not separator or not re.fullmatch(r"X[0-9]{2,9}", parent):
            parent, filename = None, name
        choices = [file for label, archive in executions if parent is None or parent == label
                   for i, file in enumerate(archive.get("files", []), 1)
                   if filename in {f"A{i:02d}", file["name"], file["artifact_id"]}]
        if len(choices) != 1:
            raise ValueError("Unknown or ambiguous artifact. Use its file UUID or a qualified reference such as X01/A01.")
        return choices[0]

    def promote_evidence(state, items):
        keys = list(state["evidence"])
        executions = state.get("reference_ids", {}).get("X", [])
        prepared = []
        revisions = set()
        for item in items:
            claim = item["claim"].strip()
            ids = [resolve_reference(state, ref, "X") for ref in item["execution_ids"]]
            if not claim or len(set(ids)) != len(ids):
                raise ValueError("Supply a nonblank claim and distinct execution IDs.")
            if any(key not in executions for key in ids):
                raise ValueError("All supporting X executions must exist in this run.")
            sources = [(short_reference(executions, key, "X"), verify_execution(memory, root, key)) for key in ids]
            prior = {}
            revision = None
            if "note_id" in item:
                revision = resolve_reference(state, item["note_id"], "E")
                if revision not in keys:
                    raise ValueError("Revise an existing selected E reference from this run.")
                prior = verify_reference(state, revision)
            artifact_names = item.get("artifacts", [file["artifact_id"] for file in prior.get("artifacts", [])])
            artifacts = [archived_artifact(sources, name) for name in artifact_names]
            if len({entry["artifact_id"] for entry in artifacts}) != len(artifacts):
                raise ValueError("Duplicate artifact references.")
            related = [resolve_reference(state, ref, "EL")
                       for ref in item.get("related_ids", prior.get("related_ids", []))]
            external = state.get("reference_ids", {}).get("L", [])
            if len(set(related)) != len(related) or any(ref not in [*keys, *external] for ref in related):
                raise ValueError("Related references must be distinct E or L IDs in this run.")
            for ref in related:
                if ref in keys:
                    verify_reference(state, ref)
            key = revision
            reason = item.get("reason", "").strip()
            if key:
                if (key not in keys or key in revisions or not reason or
                        "execution_ids" not in prior or
                        any(ref in keys and keys.index(ref) >= keys.index(key) for ref in related)):
                    raise ValueError("Revise one selected E per item with a reason and earlier related E references.")
                revisions.add(key)
            elif "reason" in item:
                raise ValueError("Provide a revision reason only with note_id.")
            prepared.append((key, reason, dict(kind=item["kind"], claim=claim, execution_ids=ids,
                                               artifacts=artifacts, related_ids=related)))
        saved = []
        for key, reason, body in prepared:
            label = short_reference(keys, key, "E") if key else f"E{len(keys) + 1:02d}"
            body["evidence_ref"] = label
            record_id, version = memory.record_evidence(body, key=key, reason=reason)
            if key is None:
                keys.append(record_id)
            saved.append(dict(evidence_id=record_id, evidence_ref=label, version=version))
        return keys, saved

    def read_memory(state, args):
        category = args.get("kind")
        kind, tag = {
            **{intent: ("analysis", intent) for intent in DISCOVERY_INTENTS},
            **{kind: ("research_note", kind) for kind in NOTE_TYPES},
        }.get(category, (category, None))
        key = args.get("record_id")
        if key:
            try:
                target = memory.read_memory(key, args.get("version"))
            except KeyError as exc:
                raise ValueError("Unknown record or version. Use an existing reference and revision from read_memory.") from exc
        if {"text_limit", "text_offset"} & args.keys():
            if not key or "version" not in args or target["kind"] != "research_note":
                raise ValueError("Text paging requires the record_id and version of a research note")
            text_offset = args.get("text_offset", 0)
            text = target["content"]["text"]
            excerpt = text[text_offset:text_offset + args.get("text_limit", page_size)]
            end = text_offset + len(excerpt)
            item = memory_summary(target, run_id, 0)
            record = {**item, "text": excerpt, "truncated": end < len(text)}
            return dict(records=[record], offset=text_offset, offset_unit="characters",
                        next_offset=end if end < len(text) else None)
        offset, limit = args.get("offset", 0), args.get("limit", min(4, settings["memory_page_records"]))
        if key is None and kind is None:
            kind = "research_note"
        rows = memory.search_memory(args.get("query", ""), kind, limit + 1, key=key,
                                    version=args.get("version"), tag=tag, offset=offset)
        for record in rows[:limit]:
            if record["kind"] == "evidence":
                if record["id"] not in state["evidence"]:
                    raise ValueError("Evidence must belong to this run")
                verify(memory, root, record["id"], record["version"])
        records = []
        for record in rows[:limit]:
            detailed = args.get("detail", key is not None)
            excerpt_limit = max(1, page_size // limit)
            if not detailed or record["kind"] != "research_note":
                excerpt_limit = min(excerpt_limit, 600 if detailed else 160)
            body = record["content"]
            if record["kind"] == "analysis" and "facts" not in body and body.get("evidence_id"):
                evidence = verify_reference(state, body["evidence_id"])
                record = {**record, "content": {**body, "facts": evidence["facts"]}}
            item = memory_summary(record, run_id, excerpt_limit)
            if record["kind"] == "research_note" and item.get("truncated"):
                item["continuation"] = dict(tool="read_memory", record_id=record["id"],
                                            version=record["version"], text_offset=len(item["text"]))
            if not detailed:
                for field in ("revision_reason", "limitations", "error", "excerpt"):
                    item.pop(field, None)
                if item.get("continuation", {}).get("tool") == "read_execution_output":
                    item["continuation"]["offset"] = 0
            key = record["id"]
            if key in state["evidence"]:
                item["evidence_ref"] = short_reference(state["evidence"], key, "E")
            if item.get("artifacts"):
                for artifact, label in zip(item["artifacts"], artifact_refs(item["artifacts"])):
                    artifact["artifact_ref"] = label["artifact_ref"]
            records.append(item)
        return dict(records=records,
                    offset=offset, offset_unit="records", limit=limit,
                    next_offset=offset + limit if len(rows) > limit else None)

    def apply_one(state, call, reference_state, *, passage_budget=None):
        restore_references(reference_state)
        name, raw_args = call["name"], call["input"]
        args = {key: val for key, val in raw_args.items() if key != "independent"}
        update = {}
        is_error = False
        images = []
        note_feedback = {}
        http_audit = ()
        try:
            if redact_credentials(call) != call:
                raise ValueError("Remove the configured API credential from the tool arguments.")
            if name not in offered:
                raise ValueError("Tool was not offered for this request")
            if name == "execute_r" and isinstance(args.get("inputs"), dict):
                args["inputs"] = [{"name": alias, "ref": ref} for alias, ref in args["inputs"].items()]
                raw_args = {**raw_args, "inputs": args["inputs"]}
            if name in {"execute_r", "run_skill"} and "notes" in args:
                validate({key: value for key, value in raw_args.items() if key != "notes"}, schemas[name])
                try:
                    validate(args["notes"], schemas[name]["properties"]["notes"])
                except ValidationError as error:
                    field = ".".join(map(str, error.absolute_path))
                    note_feedback["notes_error"] = (
                        f"Invalid note parameters at notes{'.' + field if field else ''} "
                        f"({error.validator}). Retry only the notes with write_research_notes."
                    )
                    args.pop("notes")
            else:
                validate(raw_args, schemas[name])
            if name == "run_skill":
                invocation = {key: args.pop(key) for key in ("operation", "arguments", "dependencies") if key in args}
                args["skill_call"] = invocation
                name = "execute_r"
            args = resolve_arguments(reference_state, args)
            if name in {"search_literature", "read_literature"}:
                try:
                    result = literature.run(args, passage_budget=passage_budget)
                finally:
                    http_audit = list(literature.audit)
            elif name == "load_skill":
                page = skills.resource(args["name"], "SKILL.md", limit=skill_size)
                body = page["text"]
                if operations and args["name"] != "literature-investigation":
                    body = ("Use run_skill with the exact argument names below. "
                            'Pass the dataset as {"$ref":"obj"} or a saved result as {"$ref":"X01"}.\n' + body)
                resources = skills.resources(args["name"])
                result = dict(body=body, resources=resources, next_offset=page["next_offset"],
                              resource_roles={path: ("standalone_script" if skills.is_r_script(path)
                                                     else "reference") for path in resources})
                if runtime.mode != "trusted":
                    result["source_paths"] = [
                        f'{args["name"]}/{path}' for path in resources if skills.is_r_script(path)
                    ]
                    result["source_root"] = "BDA_SKILL_ROOT"
                    result["operations"] = declarations.get(args["name"], {})
                if page["next_offset"] is not None:
                    result["continuation"] = dict(tool="read_skill_resource", name=args["name"],
                                                  path="SKILL.md", offset=page["next_offset"])
                update["loaded"] = {**state["loaded"], args["name"]: {"path": "SKILL.md", "operations": result.get("operations", {})}}
            elif name == "read_skill_resource":
                if args["name"] not in state["loaded"]:
                    raise ValueError("Load the skill before reading its resources")
                try:
                    result = skills.resource(args["name"], args["path"], args.get("offset", 0),
                                             limit=args.get("limit", skill_size))
                except OSError as exc:
                    raise ValueError("Skill resource unavailable") from exc
            elif name == "read_memory":
                result = read_memory(state, args)
            elif name == "record_evidence":
                keys, saved = promote_evidence(reference_state, args["items"])
                update["evidence"] = keys
                result = dict(items=saved)
            elif name == "write_research_notes":
                result = dict(research_notes=save_notes(prepare_notes(reference_state, args["notes"])))
            elif name == "write_markdown":
                refs = args.get("evidence_ids", [])
                prepared = prepare_notes(reference_state, [dict(kind="interpretation", text=args["markdown"],
                                                                evidence_ids=refs)])
                prepared[0][1]["origin"] = "write_markdown"
                result = runtime.notebook.write_markdown(args["markdown"], prepared[0][1]["evidence_ids"])
                result["research_notes"] = save_notes(prepared)
            elif name == "read_notebook":
                cell_id = args.get("cell_id")
                limit = args.get("limit", page_size if cell_id else 8)
                result = runtime.notebook.read_notebook(cell_id=cell_id, offset=args.get("offset", 0),
                                                        limit=limit, source_budget=page_size)
            elif name == "run_skill_sequence":
                steps = args["steps"]
                validate_sequence(steps, operations)
                for step in steps:
                    validate_script_paths(step.get("dependencies", ()), scripts)
                    validate_design(step["operation"], step["arguments"], manifest["design"])
                    owner = step["operation"].split("/", 1)[0]
                    signature = declarations.get(owner, {}).get(step["operation"])
                    if signature is not None:
                        check_named_arguments(step["id"], step["arguments"], signature)
                local = {}
                outcomes = []
                remaining_image_bytes = image_bytes
                for step in steps:
                    combined = {**state, **update}
                    combined["reference_ids"] = reference_lists(combined)
                    parameters = {key: value for key, value in step.items() if key != "id"}
                    parameters["arguments"] = bind_sequence_references(step["arguments"], local)
                    child = dict(type="tool_use", id=f'{call["id"]}:{step["id"]}',
                                 name="run_skill", input=parameters)
                    delta = apply_one(combined, child, combined)
                    child_reply = delta.pop("last")["result"]
                    update.update(delta)
                    content = child_reply["content"]
                    payload = json.loads(content[0]["text"] if isinstance(content, list) else content)
                    if isinstance(payload, dict):
                        output = payload.get("facts", {}).get("output", payload.get("output", ""))
                        outcome = {k: payload[k] for k in ("status", "object_ref", "skill_status",
                                   "execution_id", "notes_error", "artifacts", "reason") if k in payload}
                        if output:
                            outcome["preview"] = output[:2400]
                            outcome["preview_truncated"] = len(output) > 2400
                        if payload.get("attached_images"):
                            outcome["attached_images"] = payload["attached_images"]
                            for block in content if isinstance(content, list) else ():
                                if block["type"] != "image":
                                    continue
                                source = block["source"]
                                data = source["data"]
                                size = len(data) // 4 * 3 - (len(data) - len(data.rstrip("=")))
                                if size <= remaining_image_bytes:
                                    images.append((source["media_type"], data))
                                    remaining_image_bytes -= size
                    else:
                        outcome = {"message": payload}
                    outcomes.append(dict(id=step["id"], **outcome))
                    if child_reply["is_error"] or not outcome.get("object_ref"):
                        is_error = True
                        break
                    local[step["id"]] = outcome["object_ref"]
                result = dict(status="stopped" if is_error else "completed", steps=outcomes)
            elif name == "read_execution_output":
                try:
                    execution = memory.read_memory(args["execution_id"])
                except KeyError as exc:
                    raise ValueError("Unknown execution ID in this run. Use an execution_id returned by an R tool.") from exc
                if execution["kind"] != "analysis" or "transcript" not in execution["content"]:
                    raise ValueError("Expected a recorded R execution in this run")
                rec = execution["content"]
                if args.get("format") == "notebook_json":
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
                page = chunk[:limit]
                at_end = not chunk
                if field == "transcript":
                    page = strip_progress(page)
                result = dict(text=page, offset=offset, offset_unit="raw_characters",
                              read_status="end_of_output" if at_end else "ok",
                              truncated=len(chunk) > limit, execution_id=execution["id"],
                              status=execution["status"], output_source=field, cell_id=rec["cell_id"],
                              next_offset=offset + limit if len(chunk) > limit else None)
                requested_page = [execution["id"], field, offset, limit]
                prior_count = sum(row.get("output_page") == requested_page for row in state.get("history", []))
                result["repeat_count"] = prior_count
                if prior_count and len(page) > 900 and field != "output_blocks":
                    result["text"] = page[:900]
                    result["truncated"] = True
                    result["message"] = "This exact page was already returned. Preview only. Use a smaller limit for this position or follow next_offset for new content."
                if at_end:
                    result["message"] = "Offset is at or beyond the archive end. Follow next_offset from a real page or use the Skill query interface."
                elif not page.strip():
                    result["message"] = "This page contains progress or whitespace only. Use next_offset if present."
                if execution["status"] == "output_restricted":
                    result["capture_incomplete"] = True
                if rec.get("request", {}).get("intent") in DISCOVERY_INTENTS:
                    result["intent"] = rec["request"]["intent"]
                    result["observation_scope"] = "at_execution"
                if rec.get("partial_result"):
                    result["partial_result"] = True
            elif name == "read_artifact":
                if ("execution_id" in args) == ("evidence_id" in args):
                    raise ValueError("Supply exactly one execution_id or evidence_id.")
                keys = reference_state.get("reference_ids", {}).get("X", [])
                if "execution_id" in args:
                    key = args["execution_id"]
                    if key not in keys:
                        raise ValueError("Unknown archived execution.")
                    parent = memory.read_memory(key)
                    if parent["kind"] != "analysis":
                        raise ValueError("Expected an execution archive.")
                    item = archived_artifact([(short_reference(keys, key, "X"), parent["content"])], args["name"])
                else:
                    parent = verify_reference(state, args["evidence_id"])
                    sources = [(short_reference(keys, key, "X"), memory.read_memory(key)["content"])
                               for key in parent.get("execution_ids", [])]
                    item = archived_artifact(sources or [(None, parent)], args["name"])
                try:
                    page, picture = view_file(root, item, args.get("offset", 0),
                                              args.get("limit", min(25, settings["page_rows"])), args.get("columns", []),
                                              page_chars=page_size, image_bytes=image_bytes)
                except csv.Error as exc:
                    raise ValueError("The archived table exceeds the supported CSV field size or is malformed. "
                                     "Use R to export a smaller table.") from exc
                result = dict(execution_id=item["execution_id"], artifact_id=item["artifact_id"],
                              cell_id=item["cell_id"], facts=page)
                if "evidence_id" in args:
                    result["evidence_id"] = args["evidence_id"]
                if picture:
                    images.append((page["media_type"], picture))
            elif name in runtime.operations or name in {"execute_r", "read_r_documentation"}:
                invocation = args.get("skill_call")
                if name == "execute_r":
                    if ("code" in args) == (invocation is not None):
                        raise ValueError("Supply code to execute_r. Use run_skill for a catalog operation.")
                    if invocation and invocation["operation"] not in operations:
                        raise UnregisteredOperation(operation_hint(invocation["operation"], operations))
                    if invocation and "scripts" in args:
                        raise ValueError("Select an operation listed in skill_index or load_skill and omit scripts")
                    if invocation and args.get("intent") in DISCOVERY_INTENTS:
                        raise ValueError("Use analysis intent for structured Skill calls")
                    if (operations and not invocation and args.get("intent") not in DISCOVERY_INTENTS
                            and not args.get("capability_gap", "").strip()):
                        raise ValueError("Use run_skill for catalog methods. Custom analysis requires capability_gap.")
                    paths = args.pop("scripts", [])
                    validate_script_paths(paths, scripts)
                    if paths:
                        common = "single-cell-visualization/scripts/common.R"
                        paths = list(dict.fromkeys(([common] if common in scripts else []) + paths))
                        setup = [f'source(file.path(Sys.getenv("BDA_SKILL_ROOT"), {json.dumps(path)}))' for path in paths]
                        args["code"] = "\n".join([*setup, args["code"]])
                    if notes := args.pop("notes", []):
                        try:
                            note_feedback["saved_notes"] = save_notes(prepare_notes(reference_state, notes))
                        except (KeyError, ValueError) as error:
                            note_feedback["notes_error"] = f"Notes rejected: {error}. Retry only the notes with write_research_notes."
                documentation = name == "read_r_documentation"
                if documentation:
                    args["intent"] = "documentation"
                    args["purpose"] = f"Read local R help for {args['package']}::{args['topic']}"
                discovery = args.get("intent") in DISCOVERY_INTENTS
                if "result_object" in args and (discovery or not args["result_object"].strip()):
                    raise ValueError("Use a nonblank result_object name for custom R analysis.")
                tags = ["execution_started", f"X{len(references['X']) + 1:02d}"]
                if discovery:
                    tags.append(args["intent"])
                def resolve_object(ref):
                    key = resolve_reference(reference_state, ref, "X")
                    if key not in reference_state.get("reference_ids", {}).get("X", []):
                        raise ValueError("Unknown Skill result reference")
                    previous = memory.read_memory(key)
                    saved = previous["content"].get("request", {})
                    if previous["status"] != "completed" or not (saved.get("skill_call") or saved.get("result_object")):
                        raise ValueError("Reference must own a reusable object from a completed Skill or custom R result_object")
                    return key

                if args.get("inputs"):
                    if invocation:
                        raise ValueError("Use $ref in structured arguments. inputs is for custom code.")
                    bindings = {item["name"]: resolve_object(item["ref"]) for item in args["inputs"]}
                    if len(bindings) != len(args["inputs"]):
                        raise ValueError("Duplicate custom R input name")
                    assignments = [
                        f'skill_inputs[[{json.dumps(alias)}]] <- .bda_skill_results[[{json.dumps(key)}]]'
                        for alias, key in bindings.items()
                    ]
                    args["code"] = "\n".join(["skill_inputs <- list()", *assignments, args["code"]])
                if invocation:
                    validate_design(invocation["operation"], invocation["arguments"], manifest["design"])
                    compile_call(invocation["operation"], invocation["arguments"], operations, scripts,
                                 "preview", resolve_object, invocation.get("dependencies", ()))
                op = memory.save_memory("analysis", dict(operation=name, request=args), [], tags)
                references["X"].append(op)
                try:
                    check_dataset(manifest)
                    if name == "execute_r":
                        code = (compile_call(invocation["operation"], invocation["arguments"], operations,
                                             scripts, op, resolve_object, invocation.get("dependencies", ())) if invocation else args["code"])
                        if result_object := args.get("result_object"):
                            expression = json.dumps(result_object, ensure_ascii=False)
                            code += ('\nif (!exists(".bda_skill_results", inherits = FALSE)) '
                                     '.bda_skill_results <- new.env(parent = emptyenv())\n'
                                     f'assign("{op}", get({expression}, envir = globalenv(), inherits = FALSE), '
                                     'envir = .bda_skill_results)\n'
                                     'cat("Reusable R object archived.\\n")')
                        record = runtime.execute(code, args["purpose"], args.get("files", []),
                                                 execution_id=op, concise_errors=bool(invocation))
                    elif documentation:
                        record = runtime.read_documentation(args["package"], args["topic"], execution_id=op)
                    else:
                        record = runtime.observe(name, args["purpose"], execution_id=op)
                    check_dataset(manifest)
                except ApprovalRequired as exc:
                    memory.update_memory(op, dict(status="needs_approval"), str(exc))
                    return dict(status="HUMAN_REQUIRED", reason=str(exc), stop_phase="r_execution",
                                error_type=type(exc).__name__,
                                last=log_reply(call, dict(execution_id=op, reason=str(exc)), True))
                except (Exception, KeyboardInterrupt) as error:
                    fault = execution_status(error)
                    cell = runtime.notebook.executions.get(op)
                    content = dict(operation=name, request=args, execution_id=op)
                    if cell is not None:
                        content.update(**cell.metadata, cell_id=cell.id)
                    memory.update_memory(op, dict(status=fault, content=content), type(error).__name__)
                    detail = f" {str(error)[:400]}" if isinstance(error, ValueError) else ""
                    reason = f"R execution {fault} ({type(error).__name__}).{detail}"
                    return dict(status="HUMAN_REQUIRED" if isinstance(error, KeyboardInterrupt) else "FAILED", reason=reason,
                                stop_phase="r_execution", error_type=type(error).__name__,
                                last=log_reply(call, dict(execution_id=op, reason=reason), True))
                outcome = (re.search(r"^Skill result status: ([a-z_]+)\s*$",
                                     record["facts"].get("output", ""), re.M) if invocation else None)
                skill_status = outcome.group(1) if outcome else None
                if record["status"] == "output_restricted":
                    memory.update_memory(op, dict(status="output_restricted", content=dict(request=args, **record)),
                                         "R output exceeded the capture budget")
                    result = dict(status="output_restricted", execution_id=op,
                                  cell_id=record["cell_id"], capture_incomplete=True,
                                  reason=f"R output exceeded the {runtime.limits.capture_mb} MiB capture limit. "
                                         "Read the captured portion or query a smaller page in R.")
                    is_error = True
                elif record["status"] == "completed" and skill_status in {
                    "no_testable_features", "no_testable_sets", "no_mapped_sets", "no_mapped_features",
                    "no_candidate_ligands", "no_supported_regulators", "no_fitted_spots",
                    "no_cells_after_cleanup", "no_cells_after_qc", "insufficient_pairs", "constant_feature", "end_of_output",
                }:
                    memory.update_memory(op, dict(status="not_evaluable", content=dict(request=args, **record)),
                                         "Skill returned a diagnostic outcome without an evaluable result")
                    result = dict(status="not_evaluable", execution_id=op, facts=record["facts"])
                elif discovery:
                    status = record["status"]
                    memory.update_memory(op, dict(status=status, content=dict(request=args, **record)),
                                         "Recorded local capability query")
                    result = dict(status=status, intent=args["intent"], execution_id=op, cell_id=record["cell_id"],
                                  observation_scope="at_execution", facts=record["facts"])
                    is_error = status == "code_error"
                    if is_error and name == "execute_r":
                        result["note"] = "The R session may contain partial assignments."
                elif record["facts"].get("error") is not None and not record.get("partial_result"):
                    memory.update_memory(op, dict(status="code_error", content=dict(request=args, **record)),
                                         "R returned an ordinary error")
                    result = dict(status="code_error", execution_id=op, **record["facts"],
                                  note="The R session may contain partial assignments.")
                    is_error = True
                elif name == "execute_r" and not record["visible_output"]:
                    memory.update_memory(op, dict(status="no_visible_output", content=dict(request=args, **record)),
                                         "No visible output")
                    result = dict(status="no_visible_output", execution_id=op, facts=record["facts"],
                                  note="No visible output. Variables may have changed; inspect a compact summary in this session.")
                else:
                    partial = record.get("partial_result", False)
                    record["provenance"] = (
                        operation_provenance(invocation)
                        if invocation else {"path": "custom_r" if name == "execute_r" else "controller"}
                    )
                    status = "code_error" if partial else "completed"
                    memory.update_memory(op, dict(status=status, content=dict(request=args, **record)),
                                         "Archived R execution")
                    result = dict(status=status, execution_id=op, facts=deepcopy(record["facts"]))
                    if partial:
                        is_error = True
                        result.update(partial_result=True, note=(
                            "This output precedes an error and cannot be promoted to evidence."
                        ))
                cell = runtime.notebook.executions[op]
                runtime.notebook.record_result(cell)
                if skill_status:
                    result["skill_status"] = skill_status
                if (invocation or args.get("result_object")) and result.get("status") == "completed" and not is_error:
                    result["object_ref"] = short_reference(references["X"], op, "X")
                    result["skill_operation"] = invocation["operation"] if invocation else "custom_r"
                result["cell_id"] = cell.id
                if record.get("files"):
                    result["artifacts"] = artifact_refs(record["files"])
                    remaining = image_bytes
                    attached = []
                    for image in record.get("files", []):
                        if image["media_type"] not in {"image/png", "image/jpeg"} or image["bytes"] > remaining:
                            continue
                        page, picture = view_file(root, image, 0, 1, [], image_bytes=remaining)
                        images.append((page["media_type"], picture))
                        remaining -= image["bytes"]
                        attached.append(dict(artifact_id=image["artifact_id"], name=image["name"]))
                    if attached:
                        result["attached_images"] = attached
                if name in {"execute_r", "read_r_documentation"} and record["status"] != "output_restricted":
                    facts = result.get("facts", result)
                    output = facts["output"]
                    limit = page_size
                    if documentation and output.startswith("BDA_R_DOC ") and "\n" in output:
                        result["documentation"] = json.loads(output.split("\n", 1)[0][len("BDA_R_DOC "):])
                    truncated = facts["truncated"] or len(output) > limit
                    facts.update(output=output[:limit], truncated=truncated)
                    if truncated:
                        result["continuation"] = dict(tool="read_execution_output", execution_id=op,
                                                      offset=0 if facts.get("output_filtered") else len(facts["output"]))
                    result.setdefault("status", "completed")
            elif name == "finish":
                refs = args.setdefault("evidence", [])
                for key in refs:
                    verify_reference(state, key)
                if args["status"] == "COMPLETED" and (args["outcome"] == "UNRESOLVED" or not any(
                        "execution_ids" in memory.read_memory(key)["content"] for key in refs)):
                    raise ValueError("Completion requires selected Exx from record_evidence and a resolved outcome.")
                if args["status"] == "INSUFFICIENT_DATA" and args["outcome"] != "UNRESOLVED":
                    raise ValueError("Insufficient data requires an unresolved outcome")
                for label in re.findall(r"(?<![A-Za-z0-9])L[0-9]{2,9}(?![A-Za-z0-9])", json.dumps(args, ensure_ascii=False)):
                    resolve_reference(reference_state, label, "L")
                update.update(conclusion=args, status=args["status"], reason="Model ended the study")
                result = dict(status=args["status"])
            if (name == "execute_r" and is_error and isinstance(result, dict)
                    and "read_r_documentation" in offered and re.search(
                        r"unused argument|could not find function|no applicable method|no slot of name",
                        str(record["facts"].get("error") or ""), re.I)):
                result["documentation_hint"] = "If the installed interface is uncertain, query its package and topic with read_r_documentation."
            if isinstance(result, dict) and result.get("evidence_id") in update.get("evidence", state["evidence"]):
                result["evidence_ref"] = short_reference(update.get("evidence", state["evidence"]),
                                                         result["evidence_id"], "E")
        except ValidationError as error:
            is_error = True
            field = ".".join(map(str, error.absolute_path)) or "input"
            result = f"Invalid tool parameters at {field} ({error.validator}). Check the supplied tool schema."
        except (ValueError, KeyError) as error:
            is_error = True
            result = str(error).split("\n")[0][:4096 if isinstance(error, UnregisteredOperation) else 300]
            images = []
        if note_feedback and isinstance(result, dict):
            result.update(note_feedback)
        update["last"] = log_reply(call, result, is_error, images, http_audit=http_audit)
        entry = dict(action=call["name"], purpose=str(args.get("purpose", args.get("reason", args.get("query", "")))),
                     evidence=result.get("evidence_id") if isinstance(result, dict) else None,
                     error=is_error)
        if name == "read_execution_output" and isinstance(result, dict):
            entry["output_page"] = requested_page
        if audit_call_ids:
            entry["call_id"] = call["id"]
        if isinstance(result, dict):
            for field in ("execution_id", "status", "intent", "object_ref", "skill_operation", "skill_status"):
                if field in result:
                    entry[field] = result[field]
            if result.get("continuation"):
                entry["continuation"] = result["continuation"]
        if is_error:
            if isinstance(result, dict):
                message = result.get("error") or result.get("reason") or result.get("facts", {}).get("error")
                entry["message"] = str(message or result.get("status"))
            else:
                entry["message"] = result
            entry["failure_kind"] = result["status"] if isinstance(result, dict) else "tool_error"
        update["history"] = [*update.get("history", state.get("history", [])), entry]
        return update

    def execute_tool(state, call):
        if state.get("status"):
            return log_reply(call, "Study already finished.", True)
        state["reference_ids"] = reference_lists(state)
        state["evidence"] = state["reference_ids"]["E"]
        delta = apply_one(state, call, state)
        reply = delta.pop("last")
        state.update(delta)
        state["reference_ids"] = reference_lists(state)
        return reply

    return SimpleNamespace(
        tools=tools, operations=operations, execute=execute_tool, context=context_builder,
        project=public_references, resolve=resolve_reference, apply_one=apply_one,
        log_reply=log_reply, reference_lists=reference_lists, prepare_notes=prepare_notes, save_notes=save_notes,
    )


def compile_graph(manifest, root, model, runtime, skills, memory, saver):
    port = build_scientific_session(manifest, root, runtime, skills, memory,
                                    audit_call_ids=isinstance(model, ConfiguredModel))
    settings, model_settings = manifest["context_limits"], manifest["model_limits"]
    research_budget = manifest["budget"] - manifest.get("finalization_budget", 0)
    thinking_by_turn = {}
    wire_sync = {}
    tools, operations, context_builder = port.tools, port.operations, port.context
    public_references, resolve_reference = port.project, port.resolve
    apply_one, log_reply, reference_lists = port.apply_one, port.log_reply, port.reference_lists
    prepare_notes, save_notes = port.prepare_notes, port.save_notes

    progress_setting = os.getenv("BDA_CONSOLE_PROGRESS")
    progress_enabled = (progress_setting != "0" and
                        (progress_setting == "1" or "PYTEST_CURRENT_TEST" not in os.environ))
    soft_target = configured_research_soft_limit(model_settings["context_tokens"])

    def progress(text):
        if progress_enabled:
            print(text, file=sys.stderr, flush=True)

    def brief(text, limit):
        line = redact_credentials(str(text)).strip().splitlines()
        return "".join(char for char in (line[0] if line else "") if char.isprintable())[:limit]

    def budget_end(reason):
        return dict(status="BUDGET_EXHAUSTED", reason=reason)

    def decide(state):
        if state["calls"] >= research_budget:
            return budget_end("Model request budget exhausted; recorded notes and evidence retained")
        return request_decision(state)

    def request_decision(state):
        state = {**state, "reference_ids": reference_lists(state)}
        state["evidence"] = state["reference_ids"]["E"]
        check_dataset(manifest)
        configured = isinstance(model, ConfiguredModel)
        output_tokens = state.get("retry_output_tokens") or state.get("research_output_tokens") or model_settings["output_tokens"]
        soft_tokens = soft_target if configured else 0
        evidence_previews = {} if soft_tokens else None
        notebook_evidence = ()
        if soft_tokens:
            notebook_evidence = next((
                tuple(ref for key in reply["call"]["input"]["evidence_ids"]
                      if (ref := resolve_reference(state, key, "ELN")) in state["evidence"])
                for exchange in reversed(state.get("exchanges", [])) for reply in reversed(exchange["replies"])
                if reply["call"]["name"] == "write_markdown" and not reply["result"]["is_error"]
                and reply["call"]["input"].get("evidence_ids")
            ), ())
        context = context_builder.build(state, configured, tools, research_budget - state["calls"],
                                        evidence_previews=evidence_previews, notebook_evidence=notebook_evidence)
        if configured and "environment" in context["runtime"]:
            # Trusted mode can initialize R after the first model request.
            context["runtime_environment"] = context["runtime"].pop("environment")
        context["recording"] = (
            "Review archived X results as you explore. Use record_evidence for valuable findings and "
            "write_research_notes to connect selected E, external L and earlier N records."
        )
        pending_executions = set()
        for entry in reversed(state.get("history", [])):
            if entry["action"] == "record_evidence" and not entry.get("error"):
                break
            if (entry.get("status") == "completed" and entry.get("execution_id")
                    and entry.get("intent") not in DISCOVERY_INTENTS and entry["action"] in {"run_skill", "execute_r", *runtime.operations}):
                pending_executions.add(entry["execution_id"])
        if len(pending_executions) >= 4:
            context["evidence_review"] = "Review recent successful X results. Promote valuable findings with record_evidence before extending the branch."
        if operations:
            context["execution_contract"] = (
                "Use run_skill for catalog methods. Pass Seurat parameters (obj, object, seurat_obj) and prior results "
                'as reference objects such as {"$ref":"obj"} or {"$ref":"X01"}, never a bare string. '
                "For custom R, provide capability_gap, use inputs for prior objects and result_object to register a named result. "
                "Notebook source() examples are for manual replay."
            )
            context["local_resources"] = {
                name: {"operation": operation, "access": "run_skill"}
                for name, operation in LOCAL_RESOURCES.items() if operation in operations
            }
            inspection = "single-cell-visualization/scripts/common.R::inspect_skill_result"
            if inspection in operations:
                context["inspect_result"] = dict(operation=inspection, access="run_skill",
                    arguments="result reference (optionally a field), offset, limit (1–30), columns. "
                              "Use to page values by row instead of rereading a long transcript.")
            context["objects"] = {
                row["object_ref"]: dict(operation=row["skill_operation"],
                                        status=row.get("skill_status") or row.get("status"))
                for row in state.get("history", []) if row.get("object_ref")
            }
        # Rebuild the native response in the request view; the checkpoint contains public blocks.
        request_state = state
        if thinking_by_turn:
            exchanges = []
            for exchange in state.get("exchanges", []):
                native = thinking_by_turn.get(exchange.get("turn"))
                if native:
                    public = iter(exchange["blocks"])
                    blocks = [native[i] if i in native else next(public)
                              for i in range(len(exchange["blocks"]) + len(native))]
                    exchange = {**exchange, "blocks": blocks}
                exchanges.append(exchange)
            request_state = {**state, "exchanges": exchanges}
        diagnostics, next_sync = {}, {}
        context, exchanges, _ = prepare_context(
            context, request_state, tools, settings["context_chars"], model_settings["context_tokens"],
            output_tokens, configured=configured,
            project=lambda candidate, history: public_references(state, candidate, history),
            diagnostics=diagnostics, soft_tokens=soft_tokens, evidence_previews=evidence_previews,
            sync=wire_sync if configured else None, sync_update=next_sync,
        )
        attempt = state["calls"] + 1
        if context is None:
            append_model_trace(root, dict(turn=attempt, phase="research", kind="context_budget", payload=diagnostics))
            return dict(status="FAILED", stop_phase="model_context", error_type="ContextBudgetExceeded",
                        reason="Required model context exceeds configured input budget", context_budget=diagnostics)
        last = state.get("last")

        def audit(kind, payload):
            append_model_trace(root, dict(turn=attempt, phase="research", kind=kind, payload=payload,
                                          retry=bool(state.get("request_retries")),
                                          **({"context_budget": diagnostics} if kind in {"request", "driver_context"} else {})))

        usage = None
        previous = exchanges[-1] if exchanges else None
        if not configured:
            previous = last if exchanges else None
        response = None
        progress(f"[Turn {attempt}/{research_budget}] 请求模型决策 | 执行 X={len(state['reference_ids']['X'])}, "
                 f"证据 E={len(state['evidence'])}, "
                 f"文献 L={len(state['reference_ids']['L'])}")
        try:
            if configured:
                wire_context, wire_exchanges = public_references(state, context, exchanges)
                response = model.turn(wire_context, tools, wire_exchanges[-1] if wire_exchanges else None,
                                      older_exchanges=wire_exchanges[:-1],
                                      audit=audit, output_tokens=output_tokens)
            else:
                audit("driver_context", dict(context=context, tools=tools, previous=previous))
                value = model.turn(context, tools, previous)
                if isinstance(value, ModelResponse):
                    response = value
                else:
                    action, usage = value
                    response = ModelResponse(action if isinstance(action, list) else [action], usage, "tool_use")
                audit("driver_action", dict(content=response.blocks, usage=response.usage,
                                            stop_reason=response.stop_reason))
            wire_sync.update(next_sync)
            actions, usage = response.calls, response.usage
            allowed = {"text", "tool_use", *THINKING_BLOCK_TYPES} if configured else {"text", "tool_use"}
            if not response.blocks or any(not isinstance(block, dict) or block.get("type") not in allowed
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
                wire_sync.update(next_sync)
                public_text = [block for block in invalid.blocks
                               if isinstance(block, dict) and block.get("type") == "text" and block["text"].strip()]
                if public_text and configured:
                    incomplete_exchange = dict(turn=attempt, blocks=public_text, replies=[], stop_reason=invalid.stop_reason,
                                               incomplete=True)
                    update["exchanges"] = [*state.get("exchanges", []), incomplete_exchange]
            error_type = type(error).__name__
            if not retryable_request(error):
                reason = str(error) if isinstance(error, ThinkingReplayRejected) else f"Model request failed ({error_type})"
                return dict(update, status="FAILED", reason=reason,
                            stop_phase="model_request", error_type=error_type)
            if isinstance(error, ModelProtocolError) and error.truncated:
                output_tokens = min(output_tokens * 2, model_settings["max_output_tokens"])
                update["research_output_tokens"] = output_tokens
            retries = state.get("request_retries", 0)
            if attempt >= research_budget or retries >= model_settings["retries"]:
                reason = f"Model request recovery ended ({error_type})"
                stop = budget_end(reason) if attempt >= research_budget else dict(status="PARTIAL", reason=reason)
                return dict(update, **stop, stop_phase="model_request", error_type=error_type)
            feedback = str(error) if isinstance(error, ModelProtocolError) else f"Temporary model request failure ({error_type})."
            if isinstance(error, ModelProtocolError) and error.truncated:
                feedback += (" The previous response was incomplete and its tools were not executed. "
                             "Request complete tool calls with shorter code or fewer actions if needed.")
            return dict(update, request_retries=retries + 1, request_feedback=feedback,
                        retry_output_tokens=output_tokens)
        native = {i: block for i, block in enumerate(response.blocks) if block["type"] in THINKING_BLOCK_TYPES}
        if native:
            thinking_by_turn[attempt] = native
        update = dict(actions=actions, calls=attempt, usage=[*state["usage"], usage],
                      response_blocks=[block for i, block in enumerate(response.blocks) if i not in native],
                      stop_reason=response.stop_reason, response_ready=True,
                      request_retries=0, request_feedback="", retry_output_tokens=0,
                      research_output_tokens=output_tokens)
        return update

    def apply(state):
        state = {**state, "reference_ids": reference_lists(state)}
        state["evidence"] = state["reference_ids"]["E"]
        literature_calls = sum(call["name"] in {"search_literature", "read_literature"} for call in state["actions"])
        passage_budget = literature_passage_budget(settings["output_chars"]) // max(1, literature_calls)
        update = {}
        replies = []
        failed = False
        r_state_uncertain = False
        requires_stable_r = {"run_skill_sequence", "run_skill", "execute_r", "read_r_documentation", "finish", *runtime.operations}
        blocks = state["response_blocks"]
        if progress_enabled:
            assessment = next((block["text"] for block in blocks
                               if block["type"] == "text" and block["text"].strip()), "")
            if assessment:
                progress(f"  [判断] {brief(assessment, 120)}")
        try:
            runtime.notebook.record_model_text(blocks)
            # Only the model's explicit citations establish a link to previous results.
            if state.get("evidence") and not any(
                action["name"] in {"write_research_notes", "write_markdown"} or action["input"].get("notes")
                for action in state["actions"]
            ):
                for note in cited_interpretations(blocks, state["evidence"]):
                    save_notes(prepare_notes(state, [note]))
            for call in state["actions"]:
                if update.get("status"):
                    reply = log_reply(call, "Skipped after a terminal action.", True)
                elif failed and (call["input"].get("independent") is not True
                                 or r_state_uncertain and call["name"] in requires_stable_r):
                    reply = log_reply(call, "Skipped after an earlier error. Dependencies or R state are uncertain.", True)
                else:
                    if progress_enabled:
                        intent = next((call["input"][key] for key in ("operation", "query", "paper_id", "purpose")
                                       if call["input"].get(key)), "")
                        progress(f"  [工具] {brief(call['name'], 80)} {brief(intent, 80)}".rstrip())
                        before = reference_lists({**state, **update})
                        started = monotonic()
                    try:
                        action_update = apply_one({**state, **update}, call, state, passage_budget=passage_budget)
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
                        failure = update.get("history", [{}])[-1].get("failure_kind")
                        if reply["result"]["is_error"]:
                            failed = True
                            r_state_uncertain |= failure in {"code_error", "output_restricted"}
                    if progress_enabled:
                        elapsed = round((monotonic() - started) * 1000)
                        after = reference_lists({**state, **update})
                        refs = [f"{prefix}{index:02d}" for prefix in ("E", "X", "L", "N")
                                for index in range(len(before[prefix]) + 1, len(after[prefix]) + 1)]
                        status = "ERR" if reply["result"]["is_error"] else "OK"
                        progress(f"  [{status}] {brief(call['name'], 80)} {elapsed} ms"
                                 + (f" | {', '.join(refs)}" if refs else ""))
                replies.append(reply)
        except (Exception, KeyboardInterrupt) as error:
            status = "HUMAN_REQUIRED" if isinstance(error, KeyboardInterrupt) else "FAILED"
            update.update(status=status, reason=f"Could not record the response ({type(error).__name__})",
                          stop_phase="notebook_recording", error_type=type(error).__name__)
        update["last"] = replies[0] if len(replies) == 1 else replies
        update["reference_ids"] = {prefix: list(keys) for prefix, keys in reference_lists({**state, **update}).items()}
        if len(replies) == len(state["actions"]):
            exchange = redact_credentials(dict(blocks=blocks, replies=replies, stop_reason=state["stop_reason"],
                                                turn=state["calls"]))
            update["exchanges"] = [*state.get("exchanges", []), exchange]
        if state["calls"] >= research_budget and not update.get("status"):
            update.update(budget_end("Model request budget exhausted; recorded notes and evidence retained"))
        return update

    builder = StateGraph(State)
    builder.add_node("decide", decide)
    builder.add_node("apply", apply)
    builder.add_edge(START, "decide")
    builder.add_conditional_edges("decide", lambda s: END if s.get("status") else "apply" if s["response_ready"] else "decide", ["apply", "decide", END])
    builder.add_conditional_edges("apply", lambda s: END if s.get("status") else "decide", ["decide", END])
    return builder.compile(checkpointer=saver)
