"""Bounded read-only views of research records and native model exchanges."""
import json
import os
import re

from .environment import ScientificEnvironment
from .model import NOTE_TYPES, exchange_messages, request_messages, research_system_prompt
from .prompts import prompt


def estimate_request_tokens(system, tools, messages, *, images=0):
    """Provider-independent estimate. Messages omit image data but keep their text."""
    text = json.dumps([system, tools, messages], ensure_ascii=False)
    non_ascii = sum(not ch.isascii() for ch in text)
    return (len(text) - non_ascii + 2) // 3 + non_ascii + 12 * len(messages) + 2048 * images + 64


def replay_feedback(exchange):
    return [
        (reply["call"], json.loads(content[0]["text"] if isinstance(content, list) else content),
         reply["result"]["is_error"])
        for reply in exchange["replies"] if (content := reply["result"]["content"])
    ]


def compact_replay(exchange, offered, *, aged=True, newer_r=False, pressure=False):
    """Replace recoverable bulk in the request while keeping native reply IDs."""
    replies = []
    for reply in exchange["replies"]:
        call, result = reply["call"], reply["result"]
        name, args = call["name"], call["input"]
        content = result["content"]
        if isinstance(content, list) and (not content or content[0]["type"] != "text"
                                         or any(block["type"] != "image" for block in content[1:])):
            replies.append(reply)
            continue
        raw = content[0].get("text") if isinstance(content, list) and content else content
        body = json.loads(raw) if isinstance(raw, str) and raw else None
        if not isinstance(body, dict) or result["is_error"]:
            replies.append(reply)
            continue
        preview = dict(body)
        sources = []
        historical_reference = False
        image_blocks = [block for block in content if block["type"] == "image"] if isinstance(content, list) else []
        image = body.get("attached_image", {})
        image_name = image.get("name") if name == "execute_r" else (args.get("name") if name == "read_artifact" else None)
        if ((aged or pressure) and len(image_blocks) == 1 and image_name and body.get("evidence_id")
                and "read_artifact" in offered):
            sources.append(dict(tool="read_artifact", evidence_id=body["evidence_id"], name=image_name))
            image_blocks = []
        if name in {"execute_r", "read_r_documentation", "read_execution_output"} and "read_execution_output" in offered:
            facts = dict(body.get("facts", {})) if name != "read_execution_output" else preview
            field = "text" if name == "read_execution_output" else "output"
            output = facts.get(field) or ""
            technical = body.get("intent") in {"environment", "documentation"}
            stale = technical and (aged or (newer_r and body["intent"] == "environment"))
            if (body.get("execution_id") and body.get("cell_id") and body.get("status") == "completed"
                    and not body.get("partial_result") and not facts.get("error") and not facts.get("file_errors")
                    and not re.search(r"warning|警告", output, re.I)
                    and (stale or (len(output) > (480 if pressure else 960) and (aged or pressure)))):
                if stale:
                    facts.pop(field, None)
                    preview.pop("next_offset" if name == "read_execution_output" else "continuation", None)
                    historical_reference = True
                else:
                    facts[field] = output[:480]
                    if name == "read_execution_output":
                        preview["next_offset"] = body["offset"] + len(facts[field])
                    elif "continuation" in body:
                        preview["continuation"] = {**body["continuation"], "offset": len(facts[field])}
                facts["truncated"] = True
                if name != "read_execution_output":
                    preview["facts"] = facts
                sources.append(dict(tool="read_execution_output", execution_id=body["execution_id"],
                                    offset=body.get("offset", 0)))
        if (aged or pressure) and name in {"load_skill", "read_skill_resource"} and "read_skill_resource" in offered:
            field = "body" if name == "load_skill" else "text"
            if len(body.get(field, "")) > 960 and args.get("name"):
                preview[field] = body[field][:480]
                sources.append(dict(tool="read_skill_resource", name=args["name"],
                                    path=args.get("path", "SKILL.md"), offset=body.get("offset", 0)))
        if not sources:
            replies.append(reply)
            continue
        previous_replay = body.get("replay", {})
        previous_sources = previous_replay.get("read_original", [])
        preview["replay"] = {
            "status": "historical_reference" if historical_reference or
            previous_replay.get("status") == "historical_reference" else "historical_preview",
            "read_original": [*previous_sources, *(source for source in sources if source not in previous_sources)],
        }
        text = json.dumps(preview, ensure_ascii=False)
        replies.append({**reply, "result": {**result, "content":
                        [dict(type="text", text=text), *image_blocks] if image_blocks else text}})
    return {**exchange, "replies": replies} if any(a is not b for a, b in zip(replies, exchange["replies"])) else exchange


def research_replay_priorities(exchanges, feedback, active_failures):
    """Rank whole batches by their most valuable reply, with chronological ties."""
    priorities = []
    latest_analysis = latest_success = None
    for index, (exchange, batch) in enumerate(zip(exchanges, feedback)):
        priority = 0
        for call, body, error in batch:
            record = body if isinstance(body, dict) else {}
            name = call["name"]
            technical = (exchange.get("discovery_only") or name == "read_r_documentation"
                         or record.get("intent") in {"environment", "documentation"})
            if not error:
                latest_success = index
            if error:
                rank = 2 if record.get("execution_id") in active_failures or record.get("partial_result") else 0
            elif technical:
                rank = 0
            elif name in {"read_execution_output", "read_artifact", "read_memory"}:
                rank = 3
            elif record.get("evidence_id"):
                if record.get("execution_id") and "facts" in record:
                    latest_analysis = index
                rank = 2
            else:
                rank = 1
            priority = max(priority, rank)
        priorities.append(priority)
    for index in (latest_analysis, latest_success, len(exchanges) - 1 if exchanges else None):
        if index is not None:
            priorities[index] = 4
    return priorities


def prepare_context(context, state, tools, char_limit, token_limit, output_tokens, *, configured, project=None):
    """Prune a request view while leaving persisted context and paired exchanges intact."""
    exchanges = list(state.get("exchanges", []))
    omitted = state.get("omitted_exchanges", 0)
    priorities = None
    offered = {tool["name"] for tool in tools}
    if configured:
        if context["phase"] == "research":
            feedback = [replay_feedback(exchange) for exchange in exchanges]
            active_failures = {failure["execution_id"]
                               for failure in context.get("execution_recovery", {}).get("failures", [])}
            priorities = research_replay_priorities(exchanges, feedback, active_failures)
            calls = state.get("calls", 0)
            # An intervening R call can mutate bindings even if it reports an error.
            latest_r = max((exchange["turn"] for exchange in exchanges if "turn" in exchange
                            and any(block.get("name") in {"execute_r", "read_r_documentation"}
                                    for block in exchange["blocks"])), default=0)
            exchanges = [compact_replay(exchange, offered, aged=priority < 3 and calls - exchange["turn"] >= 2,
                                        newer_r=latest_r > exchange.get("turn", calls))
                         if "turn" in exchange else exchange for exchange, priority in zip(exchanges, priorities)]
        else:
            recent = [exchange for exchange in exchanges if not exchange.get("discovery_only")
                      or state["calls"] - exchange["turn"] < 2]
            omitted += len(exchanges) - len(recent)
            exchanges = recent
    elif last := state.get("last"):
        replies = last if isinstance(last, list) else [last]
        exchanges = [dict(blocks=[reply["call"] for reply in replies], replies=replies)]

    text_exchanges, image_counts, wire_exchanges = [], {}, {}

    def register(exchange):
        replies, count = [], 0
        for reply in exchange["replies"]:
            result = reply["result"]
            if isinstance(result["content"], list):
                count += sum(block["type"] == "image" for block in result["content"])
                result = {**result, "content": [block for block in result["content"] if block["type"] != "image"]}
            replies.append({**reply, "result": result})
        text = {**exchange, "replies": replies}
        image_counts[id(text)] = count
        return text

    text_exchanges.extend(register(exchange) for exchange in exchanges)
    projected = project({}, text_exchanges)[1] if configured and project else text_exchanges
    wire_exchanges.update((id(raw), wire) for raw, wire in zip(text_exchanges, projected))

    def replace_replay(index, exchange):
        text = register(exchange)
        wire_exchanges[id(text)] = project({}, [text])[1][0] if project else text
        image_counts.pop(id(text_exchanges[index]))
        wire_exchanges.pop(id(text_exchanges[index]))
        exchanges[index], text_exchanges[index] = exchange, text

    system = research_system_prompt(context["phase"], tools) if configured else ""
    def fits(candidate):
        if not configured:
            previous = text_exchanges[0]["replies"] if text_exchanges else None
            return len(json.dumps([candidate, tools, previous], ensure_ascii=False)) <= char_limit
        wire = project(candidate, [])[0] if project else candidate
        history = [wire_exchanges[id(exchange)] for exchange in text_exchanges]
        feedback = [message for exchange in history for message in exchange_messages(exchange)]
        if len(json.dumps([wire, tools, feedback], ensure_ascii=False, separators=(",", ":"))) > char_limit:
            return False
        images = sum(image_counts[id(exchange)] for exchange in text_exchanges)
        return (estimate_request_tokens(system, tools, request_messages(wire, history), images=images)
                + output_tokens <= token_limit)

    if configured:
        context, omitted = compact_context(context, exchanges, text_exchanges, omitted, fits,
                                           priorities=priorities, offered=offered, replace_replay=replace_replay)

    if fits(context):
        return context, exchanges, omitted
    context = {**context, "research_notes": [dict(note) for note in context["research_notes"]],
               "evidence": dict(context["evidence"]), "questions": dict(context["questions"])}
    if "omitted_records" in context:
        context["omitted_records"] = dict(context["omitted_records"])

    def omit(category):
        counts = context.setdefault("omitted_records", {})
        counts[category] = counts.get(category, 0) + 1
        context[category + "_in_memory"] = True

    while not fits(context):
        notes = context["research_notes"]
        routine = next((i for i in reversed(range(len(notes)))
                        if notes[i]["kind"] not in {"limitation", "counterevidence", "methodology"}
                        and "hypothesis" not in notes[i] and "discovery" not in notes[i]), None)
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


def read_span(call, body, error):
    if (error or not isinstance(body, dict) or body.get("status") != "completed"
            or not body.get("execution_id") or body.get("partial_result") or "replay" in body):
        return None
    if call["name"] == "read_execution_output":
        source, offset, text = body.get("output_source"), body.get("offset"), body.get("text")
        if (body.get("cell_id") and source and body.get("offset_unit") == "characters" and type(offset) is int
                and offset >= 0 and isinstance(text, str) and text):
            return (body["execution_id"], source), offset, text
    elif call["name"] == "execute_r":
        # A successful execute_r result is a prefix of the character transcript.
        if text := body.get("facts", {}).get("output"):
            return (body["execution_id"], "transcript"), 0, text
    return None


def covered_read(span, alternatives, index, retained):
    source, offset, text = span
    end = offset + len(text)
    covered = offset
    for other_index, other_offset, other_text in alternatives.get(source, []):
        if other_index == index or other_index not in retained:
            continue
        start = max(offset, other_offset)
        stop = min(end, other_offset + len(other_text))
        if start <= covered < stop and text[start - offset:stop - offset] == (
                other_text[start - other_offset:stop - other_offset]):
            covered = stop
            if covered == end:
                return True
    return False


def compact_context(context, exchanges, text_exchanges, omitted, fits, *, priorities, offered, replace_replay):
    """Keep native batches intact and render fallback context for what they omit."""
    history = context["history"]
    guide = context.get("recent_guide")
    capabilities = context.get("capabilities")
    evidence = context["evidence"]
    cited = set((context.get("proposal") or {}).get("evidence", []))
    cited.update(key for note in context["research_notes"] for key in note["evidence_ids"])
    active = {key for key, question in context["questions"].items()
              if question["status"] in {"investigating", "unresolved"}}
    evidence_order = sorted(evidence, key=lambda key: (
        key in cited, evidence[key].get("question_id") in active,
    ))
    hidden_details = set()
    feedback = [replay_feedback(exchange) for exchange in exchanges]
    protected = set()
    for exchange, batch in zip(exchanges, feedback):
        if priorities is not None:
            for reply, (call, body, error) in zip(
                    (reply for reply in exchange["replies"] if reply["result"]["content"]), batch):
                content = reply["result"]["content"]
                record = body if isinstance(body, dict) else {}
                archive = record.get("execution_id") and record.get("cell_id")
                image = isinstance(content, list) and any(block["type"] == "image" for block in content)
                observation = content[0]["text"] if image else content
                image_origin = record.get("evidence_id") and (
                    call["name"] == "read_artifact" or record.get("attached_image", {}).get("name"))
                unarchived_r = call["name"] in {"execute_r", "read_r_documentation"} and not archive and (
                    error or record.get("evidence_id") or record.get("facts") or record.get("output"))
                if ((image and not image_origin) or unarchived_r
                        or (not archive and re.search(r"warning|警告", str(observation), re.I))):
                    protected.add(id(exchange))
                    break

    def drop_exchange(index):
        nonlocal omitted
        exchanges.pop(index)
        text_exchanges.pop(index)
        feedback.pop(index)
        if priorities is not None:
            priorities.pop(index)
        omitted += 1

    if priorities is not None:
        # Only remove whole, pure read batches. Keep the newest effective exchange,
        # and compare against text that is actually present in the replay.
        spans_by_batch = [[read_span(*reply) for reply in batch] for batch in feedback]
        alternatives = {}
        for index, spans in enumerate(spans_by_batch):
            for source, offset, text in (span for span in spans if span is not None):
                alternatives.setdefault(source, []).append((index, offset, text))
        for spans in alternatives.values():
            spans.sort(key=lambda span: span[1])
        retained = set(range(len(exchanges)))
        for index in range(len(exchanges)):
            exchange, batch = exchanges[index], feedback[index]
            if (priorities[index] >= 4 or id(exchange) in protected or not batch
                    or len(batch) != len(exchange["blocks"])
                    or any(call["name"] != "read_execution_output" for call, _, _ in batch)):
                continue
            if all(span is not None and covered_read(span, alternatives, index, retained)
                   for span in spans_by_batch[index]):
                retained.remove(index)
        for index in reversed(range(len(exchanges))):
            if index not in retained:
                drop_exchange(index)

    def render():
        calls, outputs, archived_previews = set(), set(), set()
        guide_visible = False
        for batch in feedback:
            for call, body, error in batch:
                calls.add(call["id"])
                if not isinstance(body, dict) or (error and not body.get("partial_result")):
                    continue
                args = call["input"]
                if any(source["tool"] == "read_execution_output" and source["offset"] == 0
                       for source in body.get("replay", {}).get("read_original", [])):
                    archived_previews.add(body["execution_id"])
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
        if capabilities is not None:
            candidate["capabilities"] = capabilities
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
                elif short.get("execution_id") in archived_previews and len(detail) > 480:
                    short.update(excerpt=detail[:480], truncated=True)
            candidate["evidence"][key] = short
        if guide is None or guide_visible:
            candidate.pop("recent_guide", None)
        if omitted:
            candidate["omitted_tool_exchanges"] = omitted
        return candidate

    history_trimmed = False
    previewed = set()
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
        if candidate["history"] and not history_trimmed:
            history = [entry for entry in history if entry.get("error") and entry.get("execution_id")
                       and entry.get("message")][-1:] if priorities is not None else []
            history_trimmed = True
            continue
        if "recent_guide" in candidate:
            guide = None
            continue
        ranked_drop = None
        if priorities is not None:
            ranked_drop = min((i for i, exchange in enumerate(exchanges) if id(exchange) not in protected),
                              key=priorities.__getitem__, default=None)
            drop = ranked_drop if ranked_drop is not None and priorities[ranked_drop] < 2 else None
        else:
            drop = next((i for i, batch in enumerate(feedback[:-1]) if id(exchanges[i]) not in protected
                        and not any(
                (isinstance(body, dict) and body.get("evidence_id") and "facts" in body
                          and call["name"] != "read_artifact") for call, body, error in batch
            )), None)
        if drop is None:
            if context["phase"] == "research" and exchanges and capabilities:
                # Keep a fitting original reply ahead of optional catalog prose.
                if "suggested_resources" in capabilities:
                    capabilities = {key: value for key, value in capabilities.items()
                                    if key != "suggested_resources"}
                    continue
                if any("description" in capabilities.get(key, {}) for key in ("r_packages", "documentation")):
                    capabilities = {key: ({k: v for k, v in value.items() if k != "description"}
                                          if key in {"r_packages", "documentation"} else value)
                                    for key, value in capabilities.items()}
                    continue
            detail = next((key for key in evidence_order if "excerpt" in candidate["evidence"][key]), None)
            if detail is not None:
                hidden_details.add(detail)
                continue
            if priorities is None:
                drop = 0 if exchanges else None
            else:
                drop = ranked_drop
                if drop is not None:
                    # Try previews before losing either the latest analysis or recent feedback.
                    candidates = [drop]
                    if priorities[drop] >= 4:
                        candidates.extend(i for i in range(len(exchanges))
                                          if i != drop and id(exchanges[i]) not in protected)
                    for index in candidates:
                        exchange = exchanges[index]
                        key = id(exchange["blocks"])
                        if key in previewed:
                            continue
                        previewed.add(key)
                        compacted = compact_replay(exchange, offered, aged=False, pressure=True)
                        if compacted is not exchange:
                            replace_replay(index, compacted)
                            feedback[index] = replay_feedback(compacted)
                            break
                    else:
                        candidates = []
                    if candidates:
                        continue
            if drop is None:
                return candidate, omitted
        drop_exchange(drop)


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

    def related_notes(self, active_questions, *, methodology):
        candidates = []
        for kind in NOTE_TYPES:
            if kind == "methodology":
                continue
            matches = self.memory.search_memory(kind="research_note", tag=kind, status="active", limit=self.note_count)
            candidates.extend(item for item in matches if "hypothesis" not in item["content"]
                              and (not methodology or "discovery" not in item["content"]))
        if methodology:
            for question_id in active_questions:
                latest = self.memory.search_memory(
                    kind="research_note", tag="methodology", question_id=question_id, limit=1,
                    question_version=self.memory.read_memory(question_id)["version"])
                candidates.extend(item for item in latest if item["status"] == "active")
                candidates.extend(self.memory.search_memory(
                    kind="research_note", tag="hypothesis", question_id=question_id, status="active",
                    question_version=self.memory.read_memory(question_id)["version"], limit=self.note_count))
                candidates.extend(self.memory.search_memory(
                    kind="research_note", tag="finding", question_id=question_id, status="active",
                    question_version=self.memory.read_memory(question_id)["version"], limit=2))
        candidates.sort(key=lambda item: (
            item["content"]["kind"] in {"counterevidence", "limitation", "methodology"}
            or "hypothesis" in item["content"] or (methodology and "discovery" in item["content"]),
            item["content"].get("question_id") in active_questions,
            item["created"],
        ), reverse=True)
        summaries = [memory_summary(item, self.run_id, self.page_size) for item in candidates[:self.note_count]]
        for item, record in zip(summaries, candidates):
            if method := record["content"].get("methodology"):
                item["methodology"] = {
                    "question_version": method["question_version"],
                    "method": method["method"][:160],
                    "unresolved_assumptions": [a["assumption"][:160] for a in method.get("assumptions", [])
                                               if a["status"] != "verified"][:2],
                }
            if hypothesis := record["content"].get("hypothesis"):
                predictions = sorted(hypothesis.get("predictions", []), key=lambda prediction: (
                    not any(r["relation"] == "contradicts" for r in prediction.get("relations", [])),
                    any(r["relation"] == "supports" for r in prediction.get("relations", [])),
                ))
                previews = []
                for prediction in predictions[:2]:
                    relations = sorted(prediction.get("relations", []),
                                       key=lambda r: r["relation"] != "contradicts")[:3]
                    previews.append(dict(prediction_id=prediction["prediction_id"],
                                         prediction=prediction["prediction"][:160], relations=relations))
                item["hypothesis"] = dict(question_version=hypothesis["question_version"], predictions=previews)
                item["evidence_ids"] = list(dict.fromkeys(
                    item["evidence_ids"][:4] + [r["evidence_id"] for p in previews for r in p["relations"]]))
            if methodology and (discovery := record["content"].get("discovery")):
                item["discovery"] = {"question_version": discovery["question_version"], **{
                    field: discovery[field][:160]
                    for field in ("novelty_status", "evidence_status", "uncertainty", "validation_status",
                                  "next_validation", "expected_information_value") if field in discovery
                }}
                item["evidence_ids"] = item["evidence_ids"][:4]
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
        question_records = {key: self.memory.read_memory(key) for key in state["questions"]}
        questions = {key: item["content"] for key, item in question_records.items()}
        active = {key for key, item in questions.items() if item["status"] == "investigating"}
        open_questions = {key for key, item in questions.items() if item["status"] in {"investigating", "unresolved"}}
        context = dict(goal=manifest["goal"], background=manifest.get("background",""),
                       constraints=manifest.get("constraints",""), history=state.get("history", []), design=self.public_design, phase=state["stage"],
                       remaining_calls=remaining_calls,
                       questions={key: {**item, "version": question_records[key]["version"], "question_ref": self.short_reference(state["questions"], key, "Q"),
                                        "question": item["question"][:600], "reason": item["reason"][:240]}
                                  for key, item in questions.items() if item["status"] != "abandoned"},
                       research_notes=self.related_notes(open_questions, methodology=state["stage"] == "research"),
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

