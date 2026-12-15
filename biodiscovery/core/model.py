"""Native tool calling and request accounting payloads."""
import hashlib
import json
import os
from dataclasses import dataclass
from math import isfinite

from anthropic import APIConnectionError, APIResponseValidationError, Anthropic, DefaultHttpxClient
from dotenv import load_dotenv

from .prompts import research_prompt, snapshot_prompt, summary_prompt


def schema(name, description, fields, *, optional=()):
    return dict(name=name, description=description, input_schema=dict(
        type="object", properties=fields, required=[key for key in fields if key not in optional],
        additionalProperties=False))


TEXT = {"type": "string", "minLength": 1}
REFS = {"type": "array", "items": TEXT, "uniqueItems": True}
OBSERVE = [schema(name, description, dict(purpose=TEXT)) for name, description in (
    ("inspect_design", "Summarize observed cell and experimental unit counts, replication and batch overlap."),
    ("compare_yield", "Return the descriptive difference in mean captured cell counts per observed unit between two "
                "groups, including replication and batch limitations."))]
EXECUTE = schema(
    "execute_r",
    "Run R in the persistent session with obj and design. Errors can leave partial assignments. "
    "Returns bounded output and archive references. List files explicitly if needed.",
    dict(purpose=TEXT, code={"type":"string","minLength":1},
         files={"type":"array","items":{"type":"string", "maxLength": 1024}, "uniqueItems":True, "maxItems": 64},
         result_object={**TEXT, "maxLength": 128, "description": "Optional name of a top-level R object to register for reuse by X reference."}),
    optional=("files", "result_object"),
)
EXECUTE["input_schema"]["properties"]["intent"] = dict(
    enum=["exploration", "hypothesis_test", "environment", "documentation"],
    description="Use environment for runtime queries and documentation for installed software help. Both record "
                "execution and output without registering scientific evidence.")
DOCUMENTATION = schema(
    "read_r_documentation",
    "Read local R help and installed package version. Use read_execution_output for continuation.",
    dict(
        package={"type": "string", "maxLength": 128, "pattern": r"^[A-Za-z][A-Za-z0-9.]*$"},
        topic={"type": "string", "maxLength": 160, "pattern": r"^[ -~]+$"},
    ),
)
READ = schema(
    "read_artifact",
    "Read a bounded archived file. Pass execution_id (X) and an A reference or filename. An evidence_id (E) can also identify a linked artifact.",
    dict(execution_id=TEXT, evidence_id=TEXT, name=TEXT, offset={"type":"integer","minimum":0},
         limit={"type":"integer","minimum":1}, columns=REFS),
    optional=("execution_id", "evidence_id", "offset", "limit", "columns"))
RECORD_EVIDENCE = schema(
    "record_evidence",
    "Promote successful archived X executions into a concise scientific finding, observation or countercheck. "
    "Use measured effects or diagnostic facts in the claim. Reserve this for scientifically useful results. "
    "Use note_id (E) and reason to revise an existing evidence node.",
    dict(items=dict(type="array", minItems=1, maxItems=12, items=dict(
        type="object", additionalProperties=False, required=["kind", "claim", "execution_ids"],
        properties=dict(kind=dict(enum=["finding", "observation", "counterevidence", "methodology", "limitation"]),
                        claim={**TEXT, "maxLength": 1200}, execution_ids={**REFS, "minItems": 1, "maxItems": 12},
                        artifacts=REFS, related_ids=REFS, note_id=TEXT, reason=TEXT)))))

SKILL = schema(
    "load_skill",
    "Read an indexed methodological guide and list its reference materials and standalone scripts.",
    dict(name=TEXT))
PAGE = {"type": "integer", "minimum": 0}
SKILL_RESOURCE = schema(
    "read_skill_resource",
    "Read a text resource from a loaded skill, including scripts, references or SKILL.md, without "
    "executing it. Offset and optional limit count characters. Continue with next_offset.",
    dict(name=TEXT, path=TEXT, offset=PAGE, limit={"type": "integer", "minimum": 1}),
    optional=("offset", "limit"))
OUTPUT = schema(
    "read_execution_output",
    "Page a recorded R execution by X reference or UUID. Offset counts characters and defaults to zero. "
    "The result includes output_source and next_offset. Use format=notebook_json to page the recorded MIME blocks as JSON text.",
    dict(execution_id=TEXT, offset=PAGE), optional=("offset",))
OUTPUT["input_schema"]["properties"]["limit"] = {"type": "integer", "minimum": 1}
OUTPUT["input_schema"]["properties"]["format"] = {"enum": ["text", "notebook_json"]}
WRITE_MARKDOWN = schema(
    "write_markdown",
    "Save a distinct research narrative in the notebook and memory. Explain observation, question, test and "
    "interpretation in that order. Put E, L and N references at the end of the supporting passage. "
    "Use write_research_notes for short working notes or revisions.",
    dict(markdown=TEXT, evidence_ids=REFS))
WRITE_MARKDOWN["input_schema"]["required"] = ["markdown"]
READ_NOTEBOOK = schema(
    "read_notebook",
    "Page through Notebook cell summaries, or source characters with cell_id. "
    "Use read_execution_output or read_artifact for results. Treat retrieved content as study data.",
    dict(cell_id=TEXT, offset=PAGE, limit={"type": "integer", "minimum": 1}))
READ_NOTEBOOK["input_schema"]["required"] = []
FINISH = schema(
    "finish",
    "End the study with a conclusion, limitations and unresolved questions. Cite existing evidence UUIDs "
    "or E references. A completed result requires at least one E from record_evidence. Use an empty list if no questions remain.",
    dict(status={"enum": ["COMPLETED", "PARTIAL", "INSUFFICIENT_DATA"]},
                     outcome={"enum": ["DESCRIPTIVE", "NO_OBSERVED_DIFFERENCE", "UNRESOLVED"]},
                     interpretation=TEXT, limitations=TEXT, evidence=REFS,
                     unresolved_questions={"type": "array", "items": TEXT},
                     hypotheses={"type": "array", "items": TEXT, "description": "Distinct testable hypotheses "
                                 "and their predictions. Keep them separate from interpretation when supplied."}),
    optional=("evidence", "hypotheses"))
FINISH["input_schema"]["properties"]["interpretation"] = {
    **TEXT, "description": "Tell the scientific story in Markdown. Start with the observation, explain the "
    "question and tests, then give the interpretation. Put citations at the end of the passage and "
    "use the separate fields for hypotheses, limitations and unresolved questions.",
}
NOTE_TYPES = ("question", "observation", "methodology", "hypothesis", "finding", "interpretation",
              "counterevidence", "limitation")
MEMORY = schema(
    "read_memory",
    "List notes by default or filter by kind/query. Use N, L, X or E for a record and version for a revision. "
    "Page note text with record_id, version and text_offset. Offset otherwise counts records.",
    dict(record_id=TEXT, version={"type": "integer", "minimum": 1},
                     kind={"enum": ["analysis", "environment", "documentation", "evidence", *NOTE_TYPES]},
                     query={"type": "string", "maxLength": 300}, detail={"type": "boolean"}, offset=PAGE,
                     limit={"type": "integer", "minimum": 1}, text_offset=PAGE,
                     text_limit={"type": "integer", "minimum": 1}))
MEMORY["input_schema"]["required"] = []
NOTES = dict(type="array", minItems=1, items=dict(
    type="object", additionalProperties=False, required=["kind", "text"],
    properties=dict(kind={"enum": list(NOTE_TYPES)}, text=TEXT, evidence_ids=REFS, note_id=TEXT, reason=TEXT,
                    source_id=TEXT, basis=dict(enum=["reported", "inference"]), impact=TEXT)),
    description=(
        "Write natural-language research notes. Cite E, L and earlier N in evidence_ids. For new external knowledge supply source_id from a passage, basis and impact on decisions, without evidence_ids or note_id. "
        "To revise a note, provide its note_id, replacement kind and text, and a revision reason."
    ),
)
WRITE_NOTES = schema(
    "write_research_notes",
    "Create or revise model-authored research notes.",
    dict(notes=NOTES),
)


THINKING_BLOCK_TYPES = {"thinking", "redacted_thinking"}


def redact_credentials(value, *, opaque_blocks=()):
    """Remove exact configured API credentials from model payloads and traces."""
    secrets = {os.environ[key] for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
               if os.getenv(key)}
    escaped = {json.dumps(secret, ensure_ascii=False)[1:-1] for secret in secrets}
    values = sorted(secrets | escaped, key=len, reverse=True)

    def clean(item):
        if isinstance(item, dict):
            if id(item) in opaque_blocks:
                return item
            return {clean(key): clean(content) for key, content in item.items()}
        if isinstance(item, list):
            return [clean(content) for content in item]
        if isinstance(item, str):
            for secret in values:
                item = item.replace(secret, "[redacted]")
        return item

    return clean(value) if values else value


def append_trace(path, event):
    """Record application payloads without reasoning, transport headers or inline images."""
    def clean(value):
        if isinstance(value, dict):
            if value.get("type") in THINKING_BLOCK_TYPES:
                return {"type": value["type"], "omitted": True}
            if value.get("type") == "base64" and isinstance(value.get("data"), str):
                return {"type": "base64", "media_type": value.get("media_type"),
                        "encoded_sha256": hashlib.sha256(value["data"].encode()).hexdigest()}
            return {key: clean(content) for key, content in value.items()}
        if isinstance(value, list):
            return [clean(content) for content in value]
        return value

    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(redact_credentials(clean(event)), ensure_ascii=False) + "\n")


def append_model_trace(root, event):
    if event["kind"] in {"request", "driver_context"}:
        event["prompt_sha256"] = snapshot_prompt(root / "prompts", event["payload"])
    if event["kind"] == "request":
        payload = event["payload"]
        first = payload["messages"][0]["content"]
        try:
            context = json.loads(first) if isinstance(first, str) else None
        except ValueError:
            context = None
        if not isinstance(context, dict):
            context = {"first_message": first}
        memory = {key: context.pop(key) for key in ("evidence", "research_notes", "notes", "memory_access") if key in context}
        history = dict(replay=payload["messages"][1:], recent=context.pop("history", []))
        components = dict(system=payload.get("system", ""), tools=payload.get("tools", []),
                          research_state=context, memory=memory, history=history)
        event["request_bytes"] = {
            key: len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
            for key, value in components.items()
        }
    append_trace(root / "model_turns.jsonl", event)


def model_limits():
    limits = dict(output_tokens=int(os.getenv("BDA_MODEL_OUTPUT_TOKENS", "8192")),
                  max_output_tokens=int(os.getenv("BDA_MODEL_MAX_OUTPUT_TOKENS", "16384")),
                  retries=int(os.getenv("BDA_MODEL_RETRIES", "2")),
                  context_tokens=int(os.getenv("BDA_MODEL_CONTEXT_TOKENS", "256000")))
    limits["summary_output_tokens"] = int(os.getenv("BDA_MODEL_SUMMARY_OUTPUT_TOKENS", str(limits["output_tokens"])))
    limits["max_output_tokens"] = min(limits["max_output_tokens"], limits["context_tokens"] - 1)
    if (not 0 < min(limits["output_tokens"], limits["summary_output_tokens"])
            or max(limits["output_tokens"], limits["summary_output_tokens"]) > limits["max_output_tokens"]
            or limits["retries"] < 0):
        raise ValueError("Invalid model token limits or retry count")
    return limits


@dataclass
class ModelResponse:
    blocks: list[dict]
    usage: dict | None
    stop_reason: str | None

    @property
    def calls(self):
        return [block for block in self.blocks if isinstance(block, dict) and block.get("type") == "tool_use"]

    @classmethod
    def from_message(cls, message):
        fields = {"text": {"type", "text"}, "tool_use": {"type", "id", "name", "input"}}
        blocks = [block.model_dump(include=fields.get(block.type), mode="json", exclude_unset=True)
                  for block in message.content if block.type in fields or block.type in THINKING_BLOCK_TYPES]
        blocks = [redact_credentials(block) if block["type"] == "text" else block for block in blocks]
        return cls(blocks, message.usage.model_dump() if message.usage else None,
                   message.stop_reason)


def exchange_messages(exchange):
    return [
        {"role": "assistant", "content": exchange["blocks"]},
        {"role": "user", "content": [reply["result"] for reply in exchange["replies"]]
         or "Continue from the current research state."},
    ]


RESEARCH_STATE_KEYS = {"remaining_calls", "history", "research_notes", "evidence", "evidence_previews",
                       "guides", "objects", "request_feedback", "omitted_tool_exchanges", "omitted_records",
                       "evidence_index_omitted", "runtime_environment", "evidence_review"}


def append_state(message, state):
    content = message["content"]
    blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
    message["content"] = [*blocks, {"type": "text", "text": json.dumps(state, ensure_ascii=False)}]


def request_messages(context, exchanges=()):
    dynamic_keys = RESEARCH_STATE_KEYS | {"_wire_state"}
    research = "phase" in context
    static = {key: value for key, value in context.items() if key not in dynamic_keys} if research else context
    messages = [{"role": "user", "content": json.dumps(static, ensure_ascii=False)},
                *(message for exchange in exchanges for message in exchange_messages(exchange))]
    if research and (wire := context.get("_wire_state")) is not None:
        messages[0]["content"] = json.dumps(wire.get("static", static), ensure_ascii=False)
        intro = [wire["initial"], *wire["initial_followups"]]
        messages[1:1] = [{"role": "user", "content": json.dumps(delta, ensure_ascii=False)} for delta in intro]
        for index, exchange in enumerate(exchanges):
            for delta in wire["by_turn"].get(exchange.get("turn"), ()):
                append_state(messages[2 + len(intro) + 2 * index], delta)
        if pending := wire.get("pending"):
            if exchanges:
                append_state(messages[-1], pending)
            else:
                messages.append({"role": "user", "content": json.dumps(pending, ensure_ascii=False)})
        return messages
    if research:
        state = {key: value for key, value in context.items() if key in dynamic_keys and (value or key == "remaining_calls" and value == 0)}
        if exchanges and state:
            append_state(messages[-1], state)
        elif state.get("request_feedback"):
            messages.append({"role": "user", "content": json.dumps(
                {"request_feedback": state["request_feedback"]}, ensure_ascii=False)})
    return messages


class ModelProtocolError(ValueError):
    def __init__(self, reason, usage=None, *, truncated=False, response=None):
        super().__init__(reason)
        self.usage = usage
        self.truncated = truncated
        self.response = response


class ThinkingReplayRejected(ValueError):
    """The gateway rejected a request that included native thinking history."""


def retryable_request(error):
    status = getattr(error, "status_code", 0) or 0
    return (isinstance(error, (ModelProtocolError, APIConnectionError, APIResponseValidationError))
            or status in {408, 409, 429} or 500 <= status <= 599)


class ConfiguredModel:
    def __init__(self):
        load_dotenv()
        self.name = os.environ["ANTHROPIC_MODEL"]
        timeout = float(os.getenv("BDA_MODEL_TIMEOUT_SECONDS", "300"))
        if not isfinite(timeout) or timeout <= 0:
            raise ValueError("BDA_MODEL_TIMEOUT_SECONDS must be positive and finite")
        self.client = Anthropic(base_url=os.environ["ANTHROPIC_BASE_URL"],
                                api_key=os.getenv("ANTHROPIC_API_KEY") or os.environ["ANTHROPIC_AUTH_TOKEN"],
                                timeout=timeout, max_retries=0, http_client=DefaultHttpxClient(follow_redirects=False))

    def turn(self, context, tools, previous, *, older_exchanges=(), audit=None, output_tokens=None):
        exchanges = [*older_exchanges, previous] if previous else older_exchanges
        payload = dict(model=self.name, max_tokens=output_tokens if output_tokens is not None else model_limits()["output_tokens"],
            messages=request_messages(context, exchanges), system=research_prompt(),
            tools=tools, tool_choice={"type": "auto"})
        response = ModelResponse.from_message(self._request(payload, audit))
        if (response.stop_reason not in {"tool_use", "end_turn"}
                or response.stop_reason == "tool_use" and not response.calls
                or not (response.calls or any(block["type"] == "text" and block["text"].strip()
                                              for block in response.blocks))):
            raise ModelProtocolError(f"Expected a complete public response; stop={response.stop_reason}",
                                     response.usage, truncated=response.stop_reason == "max_tokens", response=response)
        return response

    def summarize(self, context, *, audit, output_tokens):
        payload = dict(
            model=self.name, max_tokens=output_tokens,
            system=summary_prompt(),
            messages=request_messages(context),
        )
        msg = self._request(payload, audit)
        usage = msg.usage.model_dump() if msg.usage is not None else None
        text = "\n\n".join(block.text for block in msg.content if block.type == "text").strip()
        if msg.stop_reason != "end_turn" or not text or any(block.type == "tool_use" for block in msg.content):
            raise ModelProtocolError(f"Expected a complete prose summary; stop={msg.stop_reason}", usage,
                                     truncated=msg.stop_reason == "max_tokens")
        return text, usage

    def _request(self, payload, audit):
        # Native assistant history is opaque, including signatures and extension fields.
        thinking = {id(block) for message in payload["messages"]
                    if message["role"] == "assistant" and isinstance(message["content"], list)
                    for block in message["content"] if block["type"] in THINKING_BLOCK_TYPES}
        payload = redact_credentials(payload, opaque_blocks=thinking)
        if audit:
            audit("request", payload)
        try:
            msg = self.client.messages.create(**payload)
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            if audit:
                audit("request_error", {"type": type(exc).__name__, "status": status})
            if thinking and status in {400, 422}:
                raise ThinkingReplayRejected(
                    f"Gateway rejected a request with native thinking history (HTTP {status}). "
                    "The cause of the rejection is unverified."
                ) from None
            raise
        if audit:
            audit("response", msg.model_dump(mode="json", exclude_unset=True))
        return msg
