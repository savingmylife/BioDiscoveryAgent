"""Native tool calling and request accounting payloads."""
import hashlib
import json
import os
from math import isfinite

from anthropic import APIConnectionError, APIResponseValidationError, Anthropic
from dotenv import load_dotenv

from .prompts import prompt, snapshot_prompt


def schema(name, description, fields):
    return dict(name=name, description=description, input_schema=dict(
        type="object", properties=fields, required=list(fields), additionalProperties=False))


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
                      files={"type":"array","items":{"type":"string"},"uniqueItems":True}))
for tool in (EXECUTE, *OBSERVE):
    tool["input_schema"]["required"].remove("question_id")
    tool["input_schema"]["properties"]["question_id"] = {"type": "string"}
EXECUTE["input_schema"]["properties"]["intent"] = dict(
    enum=["exploration", "hypothesis_test"],
    description=prompt("tools.analysis_intent"))
READ = schema("read_artifact", prompt("tools.read_artifact"),
              dict(evidence_id=TEXT, name=TEXT, offset={"type":"integer","minimum":0},
                   limit={"type":"integer","minimum":1}, columns=REFS))
LITERATURE = schema(
    "search_literature",
    prompt("tools.search_literature"),
    dict(query={"type": "string", "minLength": 2, "maxLength": 300},
         limit={"type": "integer", "minimum": 1, "maximum": 5},
         database={"enum": ["europe_pmc", "pubmed", "semantic_scholar"]},
         cursor={"type": "string", "minLength": 1, "maxLength": 2048}),
)
LITERATURE["input_schema"]["required"] = ["query", "limit"]
SKILL = schema("load_skill", prompt("tools.load_skill"), dict(name=TEXT))
PAGE = {"type": "integer", "minimum": 0}
SKILL_RESOURCE = schema("read_skill_resource", prompt("tools.read_skill_resource"),
                        dict(name=TEXT, path=TEXT, offset=PAGE))
OUTPUT = schema("read_execution_output", prompt("tools.read_execution_output"),
                dict(execution_id=TEXT, offset=PAGE))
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
                     interpretation=TEXT, limitations=TEXT, evidence=REFS))
FINISH["input_schema"]["properties"]["interpretation"] = {
    **TEXT, "description": prompt("tools.interpretation"),
}
FINISH["input_schema"]["properties"]["request_review"] = {
    "type": "boolean", "description": prompt("tools.request_review"),
}
REVIEW = schema("review", prompt("tools.review"),
                dict(decision={"enum": ["accept", "reanalyze"]}, reason=TEXT))

NOTE_TYPES = ("finding", "interpretation", "hypothesis", "counterevidence", "limitation")
MEMORY = schema("read_memory", prompt("tools.read_memory"),
                dict(record_id=TEXT, version={"type": "integer", "minimum": 1}, question_id=TEXT,
                     kind={"enum": ["question", "analysis", "evidence", "literature", "critique", *NOTE_TYPES]},
                     query={"type": "string"}, offset=PAGE,
                     limit={"type": "integer", "minimum": 1}))
MEMORY["input_schema"]["required"] = []
NOTES = dict(type="array", items=dict(
    type="object", additionalProperties=False, required=["kind", "text"],
    properties=dict(kind={"enum": list(NOTE_TYPES)}, text=TEXT,
                    question_id=TEXT, evidence_ids=REFS, note_id=TEXT,
                    status={"enum": ["active", "superseded", "abandoned"]}, reason=TEXT)),
    description=prompt("tools.notes"))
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
    append_trace(root / "model_turns.jsonl", event)


def model_limits():
    limits = dict(output_tokens=int(os.getenv("BDA_MODEL_OUTPUT_TOKENS", "8192")),
                  max_output_tokens=int(os.getenv("BDA_MODEL_MAX_OUTPUT_TOKENS", "16384")),
                  retries=int(os.getenv("BDA_MODEL_RETRIES", "2")),
                  context_tokens=int(os.getenv("BDA_MODEL_CONTEXT_TOKENS", "65536")))
    if (not 0 < limits["output_tokens"] <= limits["max_output_tokens"] < limits["context_tokens"]
            or limits["retries"] < 0):
        raise ValueError("Invalid model token limits or retry count")
    return limits


class ModelProtocolError(ValueError):
    def __init__(self, reason, usage=None, *, truncated=False):
        super().__init__(reason)
        self.usage = usage
        self.truncated = truncated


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
                                timeout=timeout, max_retries=0)

    def turn(self, context, tools, previous, *, older_exchanges=(), audit=None, output_tokens=None):
        messages = [{"role": "user", "content": json.dumps(context, ensure_ascii=False)}]
        exchanges = [*older_exchanges, previous] if previous else older_exchanges
        for exchange in exchanges:
            replies = exchange if isinstance(exchange, list) else [exchange]
            messages.extend([{"role": "assistant", "content": [reply["call"] for reply in replies]},
                             {"role": "user", "content": [reply["result"] for reply in replies]}])
        effort = os.getenv("BDA_MODEL_EFFORT")
        options = {"extra_body": {"output_config": {"effort": effort}}} if effort else {}
        untrusted = prompt(
            "system.data_and_skills" if any(tool["name"] == SKILL["name"] for tool in tools) else "system.data"
        )
        system = (prompt("system.critic", untrusted=untrusted) if context.get("phase") == "critic"
                  else prompt("system.research", preserve_layout=True, untrusted=untrusted))
        if context.get("phase") != "critic":
            system += "\n\n# Research Notebook\n\n" + prompt("notebook.guidance", preserve_layout=True)
        payload = dict(model=self.name, max_tokens=output_tokens if output_tokens is not None else model_limits()["output_tokens"], messages=messages,
            system=system,
            tools=tools, **options, tool_choice={"type": "any"})
        msg = self._request(payload, audit)
        calls = [block for block in msg.content if block.type == "tool_use"]
        usage = msg.usage.model_dump() if msg.usage is not None else None
        if not calls or msg.stop_reason not in {"tool_use", "end_turn"}:
            raise ModelProtocolError(f"Expected complete tool calls; stop={msg.stop_reason}", usage,
                                     truncated=msg.stop_reason == "max_tokens")
        actions = [call.model_dump(include={"id", "name", "input", "type"}) for call in calls]
        return actions[0] if len(actions) == 1 else actions, usage

    def summarize(self, context, *, audit, output_tokens):
        payload = dict(
            model=self.name, max_tokens=output_tokens,
            system=prompt("system.summary"),
            messages=[{"role": "user", "content": json.dumps(context, ensure_ascii=False)}],
        )
        msg = self._request(payload, audit)
        usage = msg.usage.model_dump() if msg.usage is not None else None
        text = "\n\n".join(block.text for block in msg.content if block.type == "text").strip()
        if msg.stop_reason != "end_turn" or not text or any(block.type == "tool_use" for block in msg.content):
            raise ModelProtocolError(f"Expected a complete prose summary; stop={msg.stop_reason}", usage)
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
