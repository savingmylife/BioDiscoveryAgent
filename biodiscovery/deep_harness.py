"""Experimental Deep Agents harness over the shared scientific tool port."""
import json
import os
from copy import deepcopy
from threading import RLock

from deepagents import create_deep_agent
from deepagents.backends import StateBackend
from deepagents.backends.utils import create_file_data
from deepagents.middleware.filesystem import FilesystemMiddleware
from deepagents.middleware.summarization import DEEPAGENTS_DEFAULT_SUMMARY_PROMPT, SummarizationMiddleware
from langchain.agents.middleware import TodoListMiddleware, wrap_model_call, wrap_tool_call
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langsmith import tracing_context
from pydantic import PrivateAttr

from .core.model import append_model_trace, redact_credentials
from .core.context import estimate_request_tokens
from .core.skill_calls import signatures
from .core.workflow import build_scientific_session


RESEARCH_PROMPT = """Work as a bioinformatics researcher. Use the declared biological unit and study design.
The dataset is already loaded in R as obj. Pass {"$ref":"obj"} as the value of the appropriate
Skill parameter. Skill guides under /skills/ list exact registered operations and arguments.
Use run_skill or run_skill_sequence for known methods and reuse X objects. Start a core
analysis as soon as its prerequisites are established. Inspect metadata when it changes a
method or interpretation. Use custom R for a specific unresolved capability, with existing
object references. For exploratory findings distinguish association from mechanism.
Link findings and limitations to E references. Consider alternative explanations and run
additional analyses when they can change the conclusion. Submit finish when evidence answers
the goal, or report a justified partial result with its unresolved questions."""
TODO_PROMPT = ("Use write_todos for multi-question studies when it helps retain open scientific decisions. "
               "Write hypotheses or questions and what evidence would resolve them. Update after a substantive "
               "result or change of direction. A brief study can proceed without a task list.")
COMPACTION_MARKER = "Preserve the study question, decision rationale, X object IDs, E evidence IDs and open hypotheses."


def tool_card(entry):
    """Reduce wire schemas while leaving validation to the shared scientific port."""
    schema = deepcopy(entry["input_schema"])
    def simplify(node):
        if isinstance(node, dict):
            options = node.get("enum")
            if options and len(options) > 20:
                node.pop("enum")
                node["description"] = "Use exact paths listed in the Skill guide."
            for item in node.values():
                simplify(item)
        elif isinstance(node, list):
            for item in node:
                simplify(item)
    simplify(schema)
    if entry["name"] == "execute_r":
        schema["properties"].pop("skill_call", None)
        schema["required"] = list(dict.fromkeys([*schema["required"], "code"]))
    return schema


class ResearchStopped(Exception):
    """The scientific run ended or used its allocated requests."""


class ResearchModel(ChatAnthropic):
    """Use the same provider transport and count every call, including compaction."""
    _send = PrivateAttr()
    _state = PrivateAttr()
    _root = PrivateAttr()
    _runtime = PrivateAttr()
    _budget = PrivateAttr()
    _ceiling = PrivateAttr()
    _token_budget = PrivateAttr(default=0)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        payload = self._get_request_payload(messages, stop=stop, **kwargs)
        if payload.get("tools"):
            choice = payload.get("tool_choice") or {"type": "auto"}
            payload["tool_choice"] = {**choice, "disable_parallel_tool_use": True}
        output_tokens = self._state.get("research_output_tokens", self.max_tokens)
        while True:
            if self._state.get("status") or self._state["calls"] >= self._budget:
                raise ResearchStopped
            payload["max_tokens"] = output_tokens
            if self._token_budget:
                used = sum((u or {}).get(key, 0) or 0 for u in self._state["usage"]
                           for key in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                       "cache_creation_input_tokens"))
                estimated = estimate_request_tokens(payload.get("system", ""), payload.get("tools", []),
                                                    payload["messages"])
                if used + estimated + output_tokens > self._token_budget:
                    self._state.update(status="BUDGET_EXHAUSTED", reason="Deep Agents token allowance reached")
                    raise ResearchStopped
            self._state["calls"] += 1
            turn = self._state["calls"]
            payload["max_tokens"] = output_tokens

            def audit(kind, content):
                source = "compaction" if not payload.get("tools") and COMPACTION_MARKER in json.dumps(payload) else "agent"
                append_model_trace(self._root, dict(turn=turn, phase="research", kind=kind,
                                                    payload=content, source=source))

            try:
                response = self._send(payload, audit)
            except Exception:
                self._state["usage"].append(None)
                raise
            usage = response.usage.model_dump() if response.usage else None
            self._state["usage"].append(usage)
            if response.stop_reason != "max_tokens":
                break
            output_tokens = min(output_tokens * 2, self._ceiling)
            self._state["research_output_tokens"] = output_tokens

        blocks = [dict(type="text", text=block.text) for block in response.content if block.type == "text"]
        self._runtime.notebook.record_model_text(redact_credentials(blocks))
        return self._format_output(response, **kwargs)


def run_deep_harness(manifest, root, provider, runtime, skills, memory, state):
    if not hasattr(provider, "_request"):
        raise ValueError("Deep Agents requires the configured Anthropic transport")
    port = build_scientific_session(manifest, root, runtime, skills, memory, audit_call_ids=True)
    tools = [tool for tool in port.tools if tool["name"] not in {"load_skill", "read_skill_resource"}]
    execute = port.execute
    limits = manifest["model_limits"]
    adapter = ResearchModel(model=provider.name, max_tokens=limits["output_tokens"], max_retries=0,
                            anthropic_api_key="configured-transport",
                            profile={"max_input_tokens": limits["context_tokens"], "tool_calling": True})
    adapter._send, adapter._state, adapter._root, adapter._runtime = provider._request, state, root, runtime
    adapter._budget = manifest["budget"] - manifest["finalization_budget"]
    adapter._ceiling = limits["max_output_tokens"]
    adapter._token_budget = int(os.environ.get("BDA_DEEP_TOKEN_BUDGET", "0"))
    by_name = {tool["name"]: tool for tool in tools}
    lock = RLock()

    @wrap_tool_call
    def dispatch(request, handler):
        call = request.tool_call
        if call["name"] not in by_name:
            return handler(request)
        with lock:
            reply = execute(state, dict(type="tool_use", name=call["name"], id=call["id"], input=call["args"]))
        raw = reply["result"]["content"]
        if isinstance(raw, list):
            raw = [item if item["type"] == "text" else
                   dict(type="image", source=item["source"]) for item in raw]
        return ToolMessage(content=raw, tool_call_id=call["id"], name=call["name"],
                           status="error" if reply["result"]["is_error"] else "success")

    @wrap_model_call
    def study_state(request, handler):
        scout = {
            "remaining_requests": max(0, adapter._budget - state["calls"]),
            "objects": {row["object_ref"]: row["skill_operation"]
                        for row in state.get("history", []) if row.get("object_ref")},
            "evidence": [f"E{i:02d}" for i in range(1, len(state["evidence"]) + 1)],
        }
        if memory is not None:
            recent = memory.search_memory(kind="research_note", status="active", limit=4)
            scout["recent_notes"] = [
                {"kind": note["content"]["kind"], "text": note["content"]["text"][:450]}
                for note in recent
            ]
            scout["latest_evidence"] = [
                {"ref": f"E{len(state['evidence']) - len(state['evidence'][-4:]) + i:02d}",
                 "purpose": memory.read_memory(key)["content"]["purpose"][:140]}
                for i, key in enumerate(state["evidence"][-4:], 1)
            ]
        system = request.system_message
        chunks = list(system.content) if isinstance(system.content, list) else [{"type": "text", "text": system.content}]
        chunks.append({"type": "text", "text": "Current study state: " + json.dumps(scout, ensure_ascii=False)})
        return handler(request.override(system_message=SystemMessage(content=chunks),
                                        tools=[tool for tool in request.tools
                                               if getattr(tool, "name", "") != "task"]))

    def intercepted(**kwargs):
        raise RuntimeError("Scientific calls must pass through the study tool port")

    registered = [
        StructuredTool.from_function(intercepted, name=entry["name"], description=entry["description"],
                                     args_schema=tool_card(entry))
        for entry in tools
    ]
    files = {}
    if skills is not None:
        for name, path in skills.paths.items():
            declarations = signatures(skills, port.operations, name)
            operations = "\n".join(f"- `{key}` arguments: `{value}`" for key, value in declarations.items())
            original = path.read_text(encoding="utf-8")
            frontmatter = original.split("---", 2)[1]
            files[f"/skills/{name}/SKILL.md"] = create_file_data(
                f"---{frontmatter}---\n\nRegistered operations\n{operations}\n\nMethods and examples: guide.md")
            files[f"/skills/{name}/guide.md"] = create_file_data(original)
            for resource in skills.resources(name):
                if resource.startswith("references/") and resource.endswith(".md"):
                    text = skills.resource(name, resource, limit=100_000)["text"]
                    files[f"/skills/{name}/{resource}"] = create_file_data(text)
    backend = StateBackend()
    filesystem = FilesystemMiddleware(
        backend=backend, tools=["read_file"], system_prompt=(
            "Use read_file only for Skill guides or offloaded history. R data is accessed through study tools."
        ),
        custom_tool_descriptions={"read_file": "Read a known /skills/<name>/SKILL.md, its guide.md, or an archived history path."},
    )
    middleware = [filesystem, TodoListMiddleware(
        system_prompt=TODO_PROMPT,
        tool_description="Track open scientific questions, evidence needed, and what has been resolved.",
    ), study_state, dispatch]
    trigger = int(os.environ.get("BDA_DEEP_COMPACT_TOKENS", "0"))
    if trigger:
        middleware.append(SummarizationMiddleware(
            model=adapter, backend=backend, trigger=("tokens", trigger), keep=("messages", 4),
            summary_prompt=DEEPAGENTS_DEFAULT_SUMMARY_PROMPT + "\n" + COMPACTION_MARKER,
        ))
    graph = create_deep_agent(model=adapter, tools=registered, system_prompt=RESEARCH_PROMPT,
                              subagents=[], backend=backend, skills=["/skills"] if files else None,
                              middleware=middleware)
    initial = {key: manifest[key] for key in ("goal", "design", "background", "constraints")}
    initial["research_request_budget"] = adapter._budget
    last_todos = None
    try:
        with tracing_context(enabled=False):
            for snapshot in graph.stream({"messages": [{"role": "user", "content": json.dumps(initial, ensure_ascii=False)}],
                                          "files": files},
                                         config={"recursion_limit": 8 * manifest["budget"] + 20,
                                                 "max_concurrency": 1}, stream_mode="values"):
                if "todos" in snapshot and snapshot["todos"] != last_todos:
                    last_todos = snapshot["todos"]
                    append_model_trace(root, dict(turn=state["calls"], phase="research", kind="todos",
                                                  payload=snapshot["todos"]))
                if state.get("status"):
                    break
    except ResearchStopped:
        pass
    if not state.get("status"):
        if state["calls"] >= adapter._budget:
            state.update(status="BUDGET_EXHAUSTED", reason="Deep Agents research request budget exhausted")
        else:
            state.update(status="PARTIAL", reason="Deep Agents ended without submitting a verified finish call")
