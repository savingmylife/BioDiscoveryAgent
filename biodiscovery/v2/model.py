"""Native tool calling and request accounting payloads."""
import hashlib
import json
import os
from dataclasses import dataclass
from math import isfinite

from anthropic import APIConnectionError, APIResponseValidationError, Anthropic, DefaultHttpxClient
from dotenv import load_dotenv

from .prompts import prompt, snapshot_prompt
from ..literature import DATABASE_NAMES


def schema(name, description, fields, *, optional=()):
    return dict(name=name, description=description, input_schema=dict(
        type="object", properties=fields, required=[key for key in fields if key not in optional],
        additionalProperties=False))


TEXT = {"type": "string", "minLength": 1}
REFS = {"type": "array", "items": TEXT, "uniqueItems": True}
PLAN = schema("set_question", prompt("tools.set_question"),
              dict(operation={"enum": ["create", "update"]}, question_id=TEXT, question=TEXT, reason=TEXT,
                   status={"enum": ["investigating", "unresolved", "abandoned", "resolved"]}))
PLAN["input_schema"]["required"].remove("question_id")
OBSERVE = [schema(name, description, dict(question_id=TEXT, purpose=TEXT)) for name, description in (
    ("inspect_design", prompt("tools.inspect_design")),
    ("compare_yield", prompt("tools.compare_yield")))]
EXECUTE = schema("execute_r", prompt("tools.execute_r"),
                 dict(question_id=TEXT, purpose=TEXT, code={"type":"string","minLength":1},
                      files={"type":"array","items":{"type":"string", "maxLength": 1024},
                             "uniqueItems":True, "maxItems": 64}), optional=("files",))
for tool in (EXECUTE, *OBSERVE):
    tool["input_schema"]["required"].remove("question_id")
    tool["input_schema"]["properties"]["question_id"] = {"type": "string"}
EXECUTE["input_schema"]["properties"]["intent"] = dict(
    enum=["exploration", "hypothesis_test", "environment", "documentation"],
    description=prompt("tools.analysis_intent"))
EXECUTE["input_schema"]["properties"]["recovery"] = dict(
    type="object", additionalProperties=False, required=["action", "execution_id"],
    properties=dict(action={"enum": ["diagnose", "validate", "resume"]}, execution_id=TEXT),
    description=prompt("tools.recovery"))
DOCUMENTATION = schema("read_r_documentation", prompt("tools.read_r_documentation"), dict(
    package={"type": "string", "maxLength": 128, "pattern": r"^[A-Za-z][A-Za-z0-9.]*$"},
    topic={"type": "string", "maxLength": 160, "pattern": r"^[ -~]+$"},
))
ABANDON = schema("abandon_recovery", prompt("tools.abandon_recovery"), dict(execution_id=TEXT, reason=TEXT))
READ = schema("read_artifact", prompt("tools.read_artifact"),
              dict(evidence_id=TEXT, name=TEXT, offset={"type":"integer","minimum":0},
                   limit={"type":"integer","minimum":1}, columns=REFS), optional=("offset", "limit", "columns"))
LITERATURE = schema(
    "search_literature",
    prompt("tools.search_literature"),
    dict(query={"type": "string", "minLength": 2, "maxLength": 300},
         limit={"type": "integer", "minimum": 1, "maximum": 5},
         database={"enum": list(DATABASE_NAMES)},
         cursor={"type": "string", "minLength": 1, "maxLength": 2048}),
)
LITERATURE["input_schema"]["required"] = ["query"]
SKILL = schema("load_skill", prompt("tools.load_skill"), dict(name=TEXT))
PAGE = {"type": "integer", "minimum": 0}
SKILL_RESOURCE = schema("read_skill_resource", prompt("tools.read_skill_resource"),
                        dict(name=TEXT, path=TEXT, offset=PAGE))
OUTPUT = schema("read_execution_output", prompt("tools.read_execution_output"),
                dict(execution_id=TEXT, offset=PAGE), optional=("offset",))
OUTPUT["input_schema"]["properties"]["limit"] = {"type": "integer", "minimum": 1}
OUTPUT["input_schema"]["properties"]["format"] = {"enum": ["text", "notebook_json"]}
WRITE_MARKDOWN = schema("write_markdown", prompt("notebook.write_markdown"),
                        dict(markdown={**TEXT, "maxLength": 12000}, evidence_ids=REFS))
WRITE_MARKDOWN["input_schema"]["required"] = ["markdown"]
READ_NOTEBOOK = schema("read_notebook", prompt("notebook.read_notebook"),
                       dict(cell_id=TEXT, offset=PAGE, limit={"type": "integer", "minimum": 1}))
READ_NOTEBOOK["input_schema"]["required"] = []
FINISH = schema("propose_finish", prompt("tools.propose_finish"),
                dict(status={"enum": ["COMPLETED", "PARTIAL", "INSUFFICIENT_DATA"]},
                     outcome={"enum": ["DESCRIPTIVE", "NO_OBSERVED_DIFFERENCE", "UNRESOLVED"]},
                     interpretation=TEXT, limitations=TEXT, evidence=REFS), optional=("evidence",))
FINISH["input_schema"]["properties"]["interpretation"] = {
    **TEXT, "description": prompt("tools.interpretation"),
}
FINISH["input_schema"]["properties"]["request_review"] = {
    "type": "boolean", "description": prompt("tools.request_review"),
}
REVIEW = schema("review", prompt("tools.review"), dict(
    decision={"enum": ["accept", "reanalyze"]}, reason=TEXT,
    claims=dict(type="array", maxItems=12, items=dict(
        type="object", additionalProperties=False, required=["claim", "evidence_ids", "assessment", "reason"],
        properties=dict(
            claim={**TEXT, "maxLength": 400},
            evidence_ids={**REFS, "maxItems": 8},
            assessment={"enum": ["supported", "uncertain", "unsupported"]},
            reason={**TEXT, "maxLength": 500},
        ),
    )),
))

NOTE_TYPES = ("methodology", "finding", "interpretation", "hypothesis", "counterevidence", "limitation")
MEMORY = schema("read_memory", prompt("tools.read_memory"),
                dict(record_id=TEXT, version={"type": "integer", "minimum": 1}, question_id=TEXT,
                     kind={"enum": ["question", "analysis", "environment", "documentation", "evidence",
                                    "literature", "critique", *NOTE_TYPES]},
                     query={"type": "string", "maxLength": 300}, detail={"type": "boolean"}, offset=PAGE,
                     limit={"type": "integer", "minimum": 1}))
MEMORY["input_schema"]["required"] = []
METHOD_TEXT = {**TEXT, "maxLength": 400}
METHOD_REFS = {**REFS, "maxItems": 4}
METHOD_SUPPORT = dict(observation_ids=METHOD_REFS, evidence_ids=METHOD_REFS)
METHODOLOGY = dict(type="object", additionalProperties=False,
                   required=["question_version", "estimand", "experimental_unit", "method", "rationale"],
                   properties=dict(
                       question_version={"type": "integer", "minimum": 1},
                       estimand=METHOD_TEXT, experimental_unit=METHOD_TEXT, method=METHOD_TEXT,
                       rationale=METHOD_TEXT, **METHOD_SUPPORT, documentation_ids=METHOD_REFS,
                       skill_resources=dict(type="array", maxItems=4, items=dict(
                           type="object", additionalProperties=False, required=["name", "path"],
                           properties=dict(name={**TEXT, "maxLength": 64}, path={**TEXT, "maxLength": 256}))),
                       assumptions=dict(type="array", maxItems=6, items=dict(
                           type="object", additionalProperties=False, required=["assumption", "status"],
                           properties=dict(assumption=METHOD_TEXT, **METHOD_SUPPORT,
                                           status={"enum": ["unresolved", "verified", "contradicted"]}))),
                       alternatives=dict(type="array", maxItems=4, items=METHOD_TEXT),
                   ))
HYPOTHESIS = dict(
    type="object", additionalProperties=False, required=["question_version"],
    properties=dict(
        question_version={"type": "integer", "minimum": 1}, observation_ids=METHOD_REFS,
        predictions=dict(type="array", maxItems=6, items=dict(
            type="object", additionalProperties=False, required=["prediction_id", "prediction"],
            properties=dict(
                prediction_id={"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_-]{0,31}$"},
                prediction=METHOD_TEXT,
                relations=dict(type="array", maxItems=6, items=dict(
                    type="object", additionalProperties=False, required=["evidence_id", "relation"],
                    properties=dict(evidence_id=TEXT, relation={"enum": ["supports", "contradicts", "inconclusive"]}))),
            ))),
    ),
)
DISCOVERY = dict(
    type="object", additionalProperties=False, required=["question_version"],
    properties=dict(
        question_version={"type": "integer", "minimum": 1},
        hypothesis_ids=METHOD_REFS,
        biological_significance=METHOD_TEXT,
        novelty_status={"enum": ["unknown", "possible_increment"]},
        possible_increment=METHOD_TEXT,
        literature_ids=METHOD_REFS,
        evidence_status={"enum": ["insufficient", "preliminary"]},
        uncertainty=METHOD_TEXT,
        validation_status={"enum": ["proposed", "not_verifiable_with_current_data"]},
        next_validation=METHOD_TEXT,
        expected_information_value=METHOD_TEXT,
    ),
)
NOTES = dict(type="array", items=dict(
    type="object", additionalProperties=False, required=["kind", "text"],
    properties=dict(kind={"enum": list(NOTE_TYPES)}, text=TEXT, question_id=TEXT, evidence_ids=REFS, note_id=TEXT,
                    methodology=METHODOLOGY, hypothesis=HYPOTHESIS, discovery=DISCOVERY,
                    status={"enum": ["active", "superseded", "abandoned"]}, reason=TEXT)),
    description="\n\n".join(prompt(f"tools.{section}") for section in
                            ("notes", "methodology_notes", "hypothesis_notes", "discovery_notes")))
WRITE_NOTES = schema(
    "write_research_notes",
    prompt("tools.write_research_notes"),
    dict(notes={**NOTES, "minItems": 1}),
)
for tool in (PLAN, EXECUTE, *OBSERVE, LITERATURE, FINISH):
    tool["input_schema"]["properties"]["notes"] = NOTES


def redact_credentials(value):
    """Remove exact configured API credentials from model payloads and traces."""
    secrets = {os.environ[key] for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
               if os.getenv(key)}
    escaped = {json.dumps(secret, ensure_ascii=False)[1:-1] for secret in secrets}
    values = sorted(secrets | escaped, key=len, reverse=True)

    def clean(item):
        if isinstance(item, dict):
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
            if value.get("type") in {"thinking", "redacted_thinking"}:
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
        context = json.loads(payload["messages"][0]["content"])
        memory = {key: context.pop(key) for key in ("evidence", "research_notes", "notes", "memory_access") if key in context}
        history = dict(replay=payload["messages"][1:], recent=context.pop("history", []))
        components = dict(system=payload["system"], tools=payload.get("tools", []),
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
                  context_tokens=int(os.getenv("BDA_MODEL_CONTEXT_TOKENS", "65536")))
    for phase in ("critic", "summary"):
        limits[f"{phase}_output_tokens"] = int(os.getenv(f"BDA_MODEL_{phase.upper()}_OUTPUT_TOKENS",
                                                        str(limits["output_tokens"])))
    if (not 0 < min(limits[key] for key in ("output_tokens", "critic_output_tokens", "summary_output_tokens"))
            or max(limits[key] for key in ("output_tokens", "critic_output_tokens", "summary_output_tokens"))
            > limits["max_output_tokens"] or limits["max_output_tokens"] >= limits["context_tokens"]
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
        blocks = [block.model_dump(include=fields[block.type], mode="json")
                  for block in message.content if block.type in fields]
        blocks = [redact_credentials(block) if block["type"] == "text" else block for block in blocks]
        return cls(blocks, message.usage.model_dump() if message.usage else None,
                   message.stop_reason)


def exchange_messages(exchange):
    return [
        {"role": "assistant", "content": exchange["blocks"]},
        {"role": "user", "content": [reply["result"] for reply in exchange["replies"]]
         or "Continue from the current research state."},
    ]


def request_messages(context, exchanges=()):
    return [{"role": "user", "content": json.dumps(context, ensure_ascii=False)},
            *(message for exchange in exchanges for message in exchange_messages(exchange))]


def research_system_prompt(phase, tools):
    untrusted = prompt(
        "system.data_and_skills" if any(tool["name"] == SKILL["name"] for tool in tools) else "system.data"
    )
    if phase == "critic":
        return prompt("system.critic", untrusted=untrusted)
    return (prompt("system.research", preserve_layout=True, untrusted=untrusted)
            + "\n\n# Research Notebook\n\n" + prompt("notebook.guidance", preserve_layout=True))


class ModelProtocolError(ValueError):
    def __init__(self, reason, usage=None, *, truncated=False, response=None):
        super().__init__(reason)
        self.usage = usage
        self.truncated = truncated
        self.response = response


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
            messages=request_messages(context, exchanges), system=research_system_prompt(context.get("phase"), tools),
            tools=tools, tool_choice={"type": "auto"})
        response = ModelResponse.from_message(self._request(payload, audit))
        if (response.stop_reason not in {"tool_use", "end_turn"}
                or response.stop_reason == "tool_use" and not response.calls
                or not (response.calls or any(block.get("text", "").strip() for block in response.blocks))):
            raise ModelProtocolError(f"Expected a complete public response; stop={response.stop_reason}",
                                     response.usage, truncated=response.stop_reason == "max_tokens", response=response)
        return response

    def summarize(self, context, *, audit, output_tokens):
        payload = dict(
            model=self.name, max_tokens=output_tokens,
            system=prompt("system.summary"),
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
        payload = redact_credentials(payload)
        if audit:
            audit("request", payload)
        try:
            msg = self.client.messages.create(**payload)
        except Exception as exc:
            if audit:
                audit("request_error", {"type": type(exc).__name__, "status": getattr(exc, "status_code", None)})
            raise
        if audit:
            audit("response", msg.model_dump(mode="json", exclude_unset=True))
        return msg
