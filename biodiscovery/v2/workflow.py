"""A single checkpointed graph. Only controller-owned tools can produce facts."""
import json
from pathlib import Path
from uuid import uuid4
from urllib.error import URLError
from typing import TypedDict

from jsonschema import ValidationError, validate
from langgraph.graph import END, START, StateGraph
from nbclient.exceptions import CellTimeoutError, DeadKernelError

from .model import EXECUTE, FINISH, LITERATURE, OBSERVE, PLAN, READ, REVIEW, SKILL
from ..literature import search_literature
from .artifacts import view_file
from .runtime import ApprovalRequired, digest, write_json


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
    if (any(not (root / p).is_file() or digest(root / p) != h for p, h in sources.items())
            or json.loads(path.read_text()) != data["facts"]):
        raise IntegrityError("Registered computation or evidence has changed")
    return data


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
    def public_facts(state):
        result = {}
        cited = (state.get("proposal") or {}).get("evidence", [])
        for key in state["evidence"]:
            record = memory.read_memory(key)["content"]
            facts = record["facts"]
            brief = dict(operation=record["operation"], purpose=record["purpose"][:240],
                         limitations=facts.get("limitations", []))
            if record["operation"] in ("inspect_design", "compare_yield"):
                brief["facts"] = facts
            elif key in cited or key == state["evidence"][-1]:
                brief["excerpt"] = json.dumps(facts, ensure_ascii=False)[:1500]
            if record.get("files"):
                brief["files"] = [f["name"] for f in record["files"]]
            result[key] = brief
        return result

    def available(state):
        if state["stage"] == "critic":
            return [REVIEW]
        if state["calls"] >= manifest["budget"] - 2:
            return [FINISH]
        if not state["questions"]:
            return [PLAN, SKILL, FINISH]
        compute = OBSERVE if runtime.mode == "trusted" else [EXECUTE, READ]
        return [PLAN, SKILL, *compute, *([LITERATURE] if manifest.get("literature") else []), FINISH]

    def decide(state):
        tools = available(state)
        context = dict(goal=manifest["goal"], background=manifest.get("background",""),
                       constraints=manifest.get("constraints",""), history=state.get("history", [])[-10:], design=public_design, phase=state["stage"],
                       remaining_calls=manifest["budget"] - state["calls"], skill_index=skills.index,
                       guides={k: skills.index[k] for k in state["loaded"]},
                       questions={k: memory.read_memory(k)["content"] for k in state["questions"]},
                       evidence=public_facts(state), proposal=state.get("proposal"), review=state.get("review"))
        try:
            call, usage = model.turn(context, tools, state.get("last"))
        except Exception as error:
            return dict(status="FAILED", reason=f"Model request failed ({type(error).__name__})",
                        calls=state["calls"] + 1, usage=[*state["usage"], None])
        return dict(call=call, calls=state["calls"] + 1, usage=[*state["usage"], usage])

    def apply(state):
        call = state["call"]
        name, args = call["name"], call["input"]
        # Reconstruct the offered tools at the time of the request.
        schemas = {t["name"]: t["input_schema"] for t in available(dict(state, calls=state["calls"] - 1))}
        update = {}
        is_error = False
        png = None
        try:
            if name not in schemas:
                raise ValueError("Tool unavailable in this phase or budget")
            validate(args, schemas[name])
            if name == "set_question":
                key = args["question_id"]
                body = {k: v for k, v in args.items() if k != "question_id"}
                if key:
                    if key not in state["questions"]:
                        raise ValueError("Unknown question ID")
                    memory.update_memory(key, dict(content=body), args["reason"])
                else:
                    key = memory.save_memory("hypothesis", body, [], ["question"])
                    update["questions"] = [*state["questions"], key]
                result = dict(question_id=key)
            elif name == "load_skill":
                result = skills.load(args["name"])
                update["loaded"] = {**state["loaded"], args["name"]: True}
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
                key = args["question_id"]
                if key not in state["questions"] or memory.read_memory(key)["content"]["status"] != "investigating":
                    raise ValueError("An active research question is required")
                op = memory.save_memory("analysis", dict(operation=name, request=args),
                                        [key], ["execution_started"])
                try:
                    if name == "execute_r":
                        record = runtime.execute(args["code"], args["purpose"], args["files"])
                    else:
                        record = runtime.observe(name, args["purpose"])
                except ApprovalRequired as exc:
                    memory.update_memory(op, dict(status="needs_approval"), str(exc))
                    return dict(status="HUMAN_REQUIRED", reason=str(exc))
                except Exception as error:
                    fault = ("timed_out" if isinstance(error, CellTimeoutError) else
                             "kernel_died" if isinstance(error, DeadKernelError) else "failed")
                    memory.update_memory(op, dict(status=fault), type(error).__name__)
                    return dict(status="FAILED", reason=f"R execution {fault} ({type(error).__name__}). "
                                "Inspect the execution record before any new run.")
                if record["facts"].get("error") is not None:
                    memory.update_memory(op, dict(status="code_error", content=record), "R returned an ordinary error")
                    result = dict(execution_id=op, **record["facts"], note="State may include partial assignments; repair the code.")
                    is_error = True
                else:
                    eid = memory.save_memory("evidence", record, [op, key], ["verified"])
                    memory.update_memory(op, dict(status="completed"), "Recorded output " + eid)
                    update["evidence"] = [*state["evidence"], eid]
                    result = dict(evidence_id=eid, facts=verify(memory, root, eid)["facts"])
                    image = next((a for a in record.get("files", []) if a["name"].endswith(".png")
                                  and a["bytes"] <= 768 * 1024), None)
                    if image:
                        _, png = view_file(root, image, 0, 1, [])
            elif name == "propose_finish":
                refs = args["evidence"]
                if set(refs) - set(state["evidence"]):
                    raise ValueError("Evidence must belong to this run")
                facts = [verify(memory, root, key)["facts"] for key in refs]
                if args["status"] == "COMPLETED" and (not refs or args["outcome"] == "UNRESOLVED"):
                    raise ValueError("Completion requires a reviewed, evidence-backed result")
                if (args["status"] == "COMPLETED" and all("difference" in f and f["difference"] is None
                                                           for f in facts)):
                    raise ValueError("The cited contrast was withheld")
                if args["status"] == "INSUFFICIENT_DATA" and args["outcome"] != "UNRESOLVED":
                    raise ValueError("Insufficient data requires an unresolved outcome")
                if args["outcome"] == "NO_OBSERVED_DIFFERENCE" and not any(f.get("difference") == 0 for f in facts):
                    raise ValueError("An observed zero contrast must be cited")
                update.update(proposal=args, stage="critic")
                result = "Submitted for final scientific review"
            else:
                memory.save_memory("critique", args, state["proposal"]["evidence"], ["scientific_review"])
                update["review"] = args
                if args["decision"] == "accept":
                    update.update(status=state["proposal"]["status"], reason=args["reason"])
                else:
                    update.update(stage="research", proposal={})
                result = args
        except (ValueError, KeyError, ValidationError) as error:
            is_error = True
            result = str(error).split("\n")[0][:300]
        if state["calls"] >= manifest["budget"] and "status" not in update:
            update.update(status="BUDGET_EXHAUSTED", reason="No approved final proposal within the call budget")
        update["last"] = dict(call=call, result=dict(type="tool_result", tool_use_id=call["id"],
                              is_error=is_error, content=json.dumps(result, ensure_ascii=False)))
        if png:
            update["last"]["result"]["content"] = [
                dict(type="text", text=update["last"]["result"]["content"]),
                dict(type="image", source=dict(type="base64", media_type="image/png", data=png))]
        entry = dict(action=name, purpose=args.get("purpose", args.get("reason", args.get("query", "")))[:240],
                     evidence=update.get("evidence", [None])[-1], error=is_error)
        if is_error:
            entry["message"] = str(result)[:400]
        update["history"] = [*state.get("history", []), entry][-12:]
        with (root / "tool_calls.jsonl").open("a") as stream:
            stream.write(json.dumps(update["last"], ensure_ascii=False) + "\n")
        return update

    builder = StateGraph(State)
    builder.add_node("decide", decide)
    builder.add_node("apply", apply)
    builder.add_edge(START, "decide")
    builder.add_conditional_edges("decide", lambda s: END if s.get("status") else "apply", ["apply", END])
    builder.add_conditional_edges("apply", lambda s: END if s.get("status") else "decide", ["decide", END])
    return builder.compile(checkpointer=saver)
