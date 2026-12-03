"""A single checkpointed graph. Only controller-owned tools can produce facts."""
import json
from typing import TypedDict

from jsonschema import ValidationError, validate
from langgraph.graph import END, START, StateGraph
from nbclient.exceptions import CellTimeoutError, DeadKernelError

from .model import FINISH, OBSERVE, PLAN, REVIEW, SKILL
from .runtime import digest


class State(TypedDict, total=False):
    stage: str
    calls: int
    usage: list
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
        for key in state["evidence"]:
            record = verify(memory, root, key)
            result[key] = {k: record[k] for k in ("scope", "operation", "facts")}
        return result

    def available(state):
        if state["stage"] == "critic":
            return [REVIEW]
        if state["calls"] >= manifest["budget"] - 2:
            return [FINISH]
        if not state["questions"]:
            return [PLAN, SKILL, FINISH]
        return [PLAN, SKILL, *OBSERVE, FINISH]

    def decide(state):
        tools = available(state)
        context = dict(goal=manifest["goal"], design=public_design, phase=state["stage"],
                       remaining_calls=manifest["budget"] - state["calls"], skill_index=skills.index,
                       guides=state["loaded"],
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
                update["loaded"] = {**state["loaded"], args["name"]: result}
            elif name in runtime.operations:
                key = args["question_id"]
                if key not in state["questions"] or memory.read_memory(key)["content"]["status"] != "investigating":
                    raise ValueError("An active research question is required")
                # A journal entry precedes the side effect. This release never replays an interrupted run.
                op = memory.save_memory("analysis", dict(operation=name, purpose=args["purpose"]),
                                        [key], ["execution_started"])
                try:
                    record = runtime.observe(name, args["purpose"])
                except Exception as error:
                    fault = ("timed_out" if isinstance(error, CellTimeoutError) else
                             "kernel_died" if isinstance(error, DeadKernelError) else "failed")
                    memory.update_memory(op, dict(status=fault), type(error).__name__)
                    return dict(status="FAILED", reason=f"R execution {fault} ({type(error).__name__}). "
                                "Inspect the execution record before any new run.")
                eid = memory.save_memory("evidence", record, [op, key], ["verified"])
                memory.update_memory(op, dict(status="completed"), "Recorded output " + eid)
                update["evidence"] = [*state["evidence"], eid]
                result = dict(evidence_id=eid, facts=verify(memory, root, eid)["facts"])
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
