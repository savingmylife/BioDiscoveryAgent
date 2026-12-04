"""A single checkpointed graph. Only controller-owned tools can produce facts."""
import hashlib
import os
import json
import re
from pathlib import Path
from uuid import uuid4
from urllib.error import URLError
from typing import TypedDict

from jsonschema import ValidationError, validate
from langgraph.graph import END, START, StateGraph

from .model import EXECUTE, FINISH, LITERATURE, OBSERVE, PLAN, READ, REVIEW, SKILL, SKILL_RESOURCE, OUTPUT, ConfiguredModel, ModelProtocolError, append_trace
from ..literature import search_literature
from .artifacts import view_file
from .runtime import ApprovalRequired, digest, execution_status, write_json


class State(TypedDict, total=False):
    stage: str
    calls: int
    usage: list
    history: list
    last: dict
    call: dict
    proposal: dict
    review: dict
    status: str
    reason: str
    questions: list
    evidence: list
    loaded: dict


class IntegrityError(Exception):
    pass


def verify(memory, root, key):
    record = memory.read_memory(key)
    if record["kind"] != "evidence" or record["tags"] != ["verified"]:
        raise ValueError("Expected a verified evidence ID")
    data = record["content"]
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


def context_limits():
    context_limit = int(os.getenv("BDA_CONTEXT_CHARS", "65536"))
    page_size = int(os.getenv("BDA_OUTPUT_CHARS", "6000"))
    skill_size = int(os.getenv("BDA_SKILL_CHARS", "8000"))
    if context_limit < 1 or not 1 <= page_size <= 6000 or not 1 <= skill_size <= 8000:
        raise ValueError("Invalid context or page size limit")
    return dict(context_chars=context_limit, output_chars=page_size, skill_chars=skill_size)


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
    page_size = settings["output_chars"]
    skill_size = settings["skill_chars"]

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
            if record.get("files"):
                brief["files"] = [f["name"] for f in record["files"]]
            result[key] = brief
        return result

    def available(state):
        if state["stage"] == "critic":
            return [REVIEW]
        if state["calls"] >= manifest["budget"] - 2:
            return [FINISH]
        skill_tools = [SKILL, SKILL_RESOURCE] if state["loaded"] else [SKILL]
        compute = OBSERVE if runtime.mode == "trusted" else [EXECUTE, READ, OUTPUT]
        return [PLAN, *skill_tools, *compute, *([LITERATURE] if manifest.get("literature") else []), FINISH]

    def build_context(state):
        questions = {key: memory.read_memory(key)["content"] for key in state["questions"]}
        active = {key for key, item in questions.items() if item["status"] == "investigating"}
        context = dict(goal=manifest["goal"], background=manifest.get("background",""),
                       constraints=manifest.get("constraints",""), history=state.get("history", [])[-10:], design=public_design, phase=state["stage"],
                       remaining_calls=manifest["budget"] - state["calls"], skill_index=skills.index,
                       guides=state["loaded"],
                       questions={key: item for key, item in questions.items() if item["status"] != "abandoned"},
                       evidence=public_facts(state, active), proposal=state.get("proposal"), review=state.get("review"),
                       literature_allowed=manifest.get("literature", False), limits=manifest["limits"],
                       runtime=dict(language="R", mode=runtime.mode, kernel=manifest["kernel"]))
        if runtime.mode != "trusted":
            context["r_session"] = {
                "obj": "The study's Seurat object is already loaded as the R variable obj. Analyze it directly.",
                "design": "The R list design holds the user's complete declared experimental design, including any role-to-column mappings.",
                "instructions": ("Use obj and design directly in this same live R session. Choose what to inspect. "
                                 "Do not locate the source file, reload the RDS, start another R process, or recursively "
                                 "scan the root or system directories looking for data. Standalone Skill examples "
                                 "do not change these bindings. For exploration you can call execute_r immediately "
                                 "without question_id. Link a relevant question when useful. "
                                 "Keep cell and donor records in R. Return group-level summaries without printing "
                                 "rows or columns labelled with individual donor IDs or cell barcodes."),
                "skill_resources": "Skill files are held by the controller. Use read_skill_resource for referenced text.",
            }
        recent = state.get("history", [])[-2:]
        if len(recent) == 2 and all(item.get("no_progress") or item["error"] for item in recent):
            context["feedback"] = ("Two consecutive actions returned errors or no new observable result. "
                                   "Recheck the existing objects and previous outputs. "
                                   "Change the request before repeating work.")
        return context

    def decide(state):
        context = build_context(state)
        tools = available(state)
        previous = state.get("last")
        # PNGs have a separate 768 KiB decoded limit. Count serialized text in characters.
        previous_text = previous
        if previous and isinstance(previous["result"]["content"], list):
            previous_text = {**previous, "result": {**previous["result"],
                             "content": previous["result"]["content"][:1]}}
        overhead = len(json.dumps([tools, previous_text], ensure_ascii=False))
        # First remove older history, then shorten excerpts while preserving every evidence ID.
        excerpts = iter(sorted(context["evidence"].values(),
                               key=lambda item: context["questions"].get(item.get("question_id"), {}).get("status") == "investigating"))
        while overhead + len(json.dumps(context, ensure_ascii=False)) > context_limit:
            if context["history"]:
                context["history"] = context["history"][1:]
            else:
                brief = next((item for item in excerpts if len(item.get("excerpt", "")) > 96), None)
                if brief is None:
                    return dict(status="HUMAN_REQUIRED", reason="Required model context exceeds BDA_CONTEXT_CHARS")
                brief.update(excerpt=brief["excerpt"][:96], truncated=True)
        def audit(kind, payload):
            append_trace(root / "model_turns.jsonl", dict(turn=state["calls"] + 1, kind=kind, payload=payload))
        try:
            if isinstance(model, ConfiguredModel):
                call, usage = model.turn(context, tools, state.get("last"), audit=audit)
            else:
                audit("driver_context", dict(context=context, tools=tools, previous=state.get("last")))
                call, usage = model.turn(context, tools, state.get("last"))
                audit("driver_action", dict(call=call, usage=usage))
        except ModelProtocolError as error:
            return dict(status="FAILED", reason=str(error), calls=state["calls"] + 1,
                        usage=[*state["usage"], error.usage])
        except Exception as error:
            return dict(status="FAILED", reason=f"Model request failed ({type(error).__name__})",
                        calls=state["calls"] + 1, usage=[*state["usage"], None])
        if (not isinstance(call, dict) or call.get("type") != "tool_use"
                or not isinstance(call.get("id"), str) or not call["id"].strip()
                or not isinstance(call.get("name"), str) or not isinstance(call.get("input"), dict)):
            return dict(status="FAILED", reason="Malformed model tool request", calls=state["calls"] + 1,
                        usage=[*state["usage"], usage])
        return dict(call=call, calls=state["calls"] + 1, usage=[*state["usage"], usage])

    def log_reply(call, result, is_error, png=None):
        content = json.dumps(result, ensure_ascii=False)
        if png:
            content = [dict(type="text", text=content),
                       dict(type="image", source=dict(type="base64", media_type="image/png", data=png))]
        reply = dict(call=call, result=dict(type="tool_result", tool_use_id=call["id"],
                                            is_error=is_error, content=content))
        append_trace(root / "tool_calls.jsonl", reply)
        return reply

    def apply(state):
        call = state["call"]
        name, args = call["name"], call["input"]
        # Reconstruct the offered tools at the time of the request.
        schemas = {t["name"]: t["input_schema"] for t in available(dict(state, calls=state["calls"] - 1))}
        update = {}
        is_error = False
        png = None
        no_progress = False
        signature = hashlib.sha256(json.dumps([name, args],
                                              sort_keys=True).encode()).hexdigest()
        previous = (state.get("history") or [{}])[-1]
        try:
            if name not in schemas:
                raise ValueError("Tool unavailable in this phase or budget")
            validate(args, schemas[name])
            same_request = previous.get("signature") == signature
            if same_request and not previous.get("error") and name in {
                    "load_skill", "read_skill_resource", "read_artifact", "read_execution_output"}:
                no_progress = True
                raise ValueError("This page was just returned. Use its contents or request a different page.")
            if same_request and previous.get("error"):
                no_progress = True
                raise ValueError("The same request just failed. Inspect the prior error and revise the request.")
            if name == "set_question":
                key = args.get("question_id")
                body = {k: v for k, v in args.items() if k != "question_id"}
                if key:
                    if key not in state["questions"]:
                        raise ValueError("Unknown question ID. Use an empty string to create a question; reuse a returned ID to revise it.")
                    memory.update_memory(key, dict(content=body), args["reason"])
                else:
                    key = memory.save_memory("hypothesis", body, [], ["question"])
                    update["questions"] = [*state["questions"], key]
                runtime.notebook.note(
                    f"**Model research question**  {body['question']}\n\n{body['status']} · {body['reason']}",
                    kind="model_question", question_id=key,
                )
                result = dict(question_id=key)
            elif name == "load_skill":
                page = skills.resource(args["name"], "SKILL.md", limit=skill_size)
                body = page["text"]
                result = dict(body=body, resources=skills.resources(args["name"]), next_offset=page["next_offset"])
                update["loaded"] = {**state["loaded"], args["name"]: {"path": "SKILL.md"}}
            elif name == "read_skill_resource":
                if args["name"] not in state["loaded"]:
                    raise ValueError("Load the skill before reading its resources")
                try:
                    result = skills.resource(args["name"], args["path"], args["offset"], limit=min(page_size, skill_size))
                except OSError as exc:
                    raise ValueError("Skill resource unavailable") from exc
            elif name == "read_execution_output":
                execution = memory.read_memory(args["execution_id"])
                if execution["kind"] != "analysis" or "transcript" not in execution["content"]:
                    raise ValueError("Expected a recorded R execution in this run")
                rec = execution["content"]
                field = "output_blocks" if args.get("format") == "notebook_json" else "transcript"
                path = root / rec[field]
                if digest(path) != rec[field + "_sha256"]:
                    raise IntegrityError("Execution output has changed")
                with path.open(encoding="utf-8") as stream:
                    stream.read(args["offset"])
                    chunk = stream.read(page_size + 1)
                result = dict(text=chunk[:page_size], offset=args["offset"], offset_unit="characters",
                              truncated=len(chunk) > page_size, execution_id=execution["id"],
                              next_offset=args["offset"]+page_size if len(chunk)>page_size else None)
            elif name in ("search_literature", "read_artifact"):
                if name == "search_literature":
                    try:
                        hits = search_literature(**args)
                    except (URLError, TimeoutError, OSError) as exc:
                        raise ValueError(f"Europe PMC lookup failed ({type(exc).__name__})") from exc
                    result = {**hits, "records": [{**p, "abstract": (p["abstract"] or "")[:1000]}
                                                  for p in hits["records"]]}
                    source = Path(__file__).resolve().parents[1] / "literature.py"
                    inputs = {}
                    refs = []
                else:
                    if args["evidence_id"] not in state["evidence"]:
                        raise ValueError("Unknown evidence ID")
                    parent = verify(memory, root, args["evidence_id"])
                    item = next((x for x in parent.get("files", []) if x["name"] == args["name"]), None)
                    if not item:
                        raise ValueError("Unknown registered file")
                    result, png = view_file(root, item, args["offset"], args["limit"], args["columns"])
                    source = Path(__file__).with_name("artifacts.py")
                    inputs = {item["path"]: item["sha256"]}
                    refs = [args["evidence_id"]]
                location = "artifacts/" + uuid4().hex + ".json"
                script = "executions/" + uuid4().hex + ".py"
                (root / script).write_bytes(source.read_bytes())
                write_json(root / location, result)
                record = dict(operation=name, scope="retrieved bibliography" if name=="search_literature" else "artifact selection",
                              purpose=args.get("query", args.get("name")), params=args, artifact=location,
                              sha256=digest(root / location), script=script, script_sha256=digest(root / script),
                              inputs=inputs, facts=result)
                eid = memory.save_memory("evidence", record, refs, ["verified"])
                update["evidence"] = [*state["evidence"], eid]
                result = dict(evidence_id=eid, facts=result)
            elif name in runtime.operations or name == "execute_r":
                key = args.get("question_id")
                if key and (key not in state["questions"] or memory.read_memory(key)["content"]["status"] != "investigating"):
                    raise ValueError("Unknown or inactive research question")

                question_refs = [key] if key else []
                if name == "execute_r":
                    code = args["code"]
                    recursive_listing = (re.search(r"\b(?:list\.(?:files|dirs)|dir)\s*\(", code)
                                         and re.search(r"recursive\s*=\s*(?:T|TRUE)\b", code))
                    if recursive_listing and re.search(r"""['"]/(?:home|root|tmp|usr|opt|mnt|srv)?/?['"]""", code):
                        raise ValueError("Recursive system-directory discovery is unnecessary. Use obj and design "
                                         "in the current kernel to inspect the data.")
                op = memory.save_memory("analysis", dict(operation=name, request=args),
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
                    return dict(status="HUMAN_REQUIRED", reason=str(exc),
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
                                last=log_reply(call, dict(execution_id=op, reason=reason), True))
                if record["facts"].get("error") is not None:
                    memory.update_memory(op, dict(status="code_error", content=dict(request=args, **record)),
                                         "R returned an ordinary error")
                    result = dict(status="code_error", execution_id=op, **record["facts"], note="State may include partial assignments; repair the code.")
                    is_error = True
                elif name == "execute_r" and not record["visible_output"]:
                    memory.update_memory(op, dict(status="completed", content=dict(request=args, **record)),
                                         "No visible output")
                    result = dict(status="no_visible_output", execution_id=op, facts=record["facts"],
                                  note="No visible output. Variables may have changed; inspect a compact summary in this session.")
                else:
                    eid = memory.save_memory("evidence", record, [op, *question_refs], ["verified"])
                    memory.update_memory(op, dict(status="completed", content=dict(request=args, **record)), "Recorded output " + eid)
                    runtime.notebook.executions[op].metadata["evidence_id"] = eid
                    runtime.notebook.save()
                    update["evidence"] = [*state["evidence"], eid]
                    result = dict(evidence_id=eid, execution_id=op, facts=verify(memory, root, eid)["facts"])
                    image = next((a for a in record.get("files", []) if a["name"].endswith(".png")
                                  and a["bytes"] <= 768 * 1024), None)
                    if image:
                        _, png = view_file(root, image, 0, 1, [])
                if name == "execute_r":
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
                if set(refs) - set(state["evidence"]):
                    raise ValueError("Evidence must belong to this run")
                for key in refs:
                    verify(memory, root, key)
                if args["status"] == "COMPLETED" and (not refs or args["outcome"] == "UNRESOLVED"):
                    raise ValueError("Completion requires a reviewed, evidence-backed result")
                if args["status"] == "INSUFFICIENT_DATA" and args["outcome"] != "UNRESOLVED":
                    raise ValueError("Insufficient data requires an unresolved outcome")
                runtime.notebook.note(
                    f"**Model interpretation submitted for review**\n\n{args['interpretation']}\n\n"
                    f"**Limitations**  {args['limitations']}\n\nEvidence  {', '.join(refs) if refs else 'none cited'}",
                    kind="model_proposal", evidence=refs,
                )
                update.update(proposal=args, stage="critic")
                result = "Submitted for final scientific review"
            else:
                memory.save_memory("critique", args, state["proposal"]["evidence"], ["scientific_review"])
                runtime.notebook.note(f"**Model review · {args['decision']}**\n\n{args['reason']}",
                                      kind="model_review", evidence=state["proposal"]["evidence"])
                update["review"] = args
                if args["decision"] == "accept":
                    update.update(status=state["proposal"]["status"], reason=args["reason"])
                else:
                    update.update(stage="research", proposal={})
                result = args
        except (ValueError, KeyError, ValidationError) as error:
            is_error = True
            result = str(error).split("\n")[0][:300]
        if no_progress and previous.get("no_progress"):
            update.update(status="PARTIAL", reason="Repeated identical failing tool request")
        if state["calls"] >= manifest["budget"] and "status" not in update:
            update.update(status="BUDGET_EXHAUSTED", reason="No approved final proposal within the call budget")
        update["last"] = log_reply(call, result, is_error, png)
        entry = dict(action=name, purpose=str(args.get("purpose", args.get("reason", args.get("query", ""))))[:240],
                     evidence=update.get("evidence", [None])[-1], error=is_error, signature=signature, no_progress=no_progress)
        if isinstance(result, dict):
            for field in ("execution_id", "status"):
                if field in result:
                    entry[field] = result[field]
            if result.get("continuation"):
                entry["continuation"] = result["continuation"]
        if is_error:
            entry["message"] = str(result)[:400]
        update["history"] = [*state.get("history", []), entry][-12:]
        return update

    builder = StateGraph(State)
    builder.add_node("decide", decide)
    builder.add_node("apply", apply)
    builder.add_edge(START, "decide")
    builder.add_conditional_edges("decide", lambda s: END if s.get("status") else "apply", ["apply", END])
    builder.add_conditional_edges("apply", lambda s: END if s.get("status") else "decide", ["decide", END])
    return builder.compile(checkpointer=saver)
