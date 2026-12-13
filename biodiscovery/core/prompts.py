"""Load prompts and archive exact request variants."""
from functools import cache
from hashlib import sha256
import json
from pathlib import Path


PROMPT_DIR = Path(__file__).with_name("prompts")


@cache
def research_prompt():
    return (PROMPT_DIR / "Prompts.md").read_bytes().decode("utf-8")


@cache
def summary_prompt():
    return " ".join((PROMPT_DIR / "summary.md").read_text(encoding="utf-8").split())


def snapshot_prompt(directory, payload):
    """Store only prompt material, keyed by the SHA-256 of the exact snapshot file."""
    if "messages" in payload:
        first = payload["messages"][0]["content"]
        try:
            context = json.loads(first) if isinstance(first, str) else {}
        except ValueError:
            context = {}
        if not isinstance(context, dict):
            context = {}
    else:
        context = payload["context"]
    snapshot = {key: payload[key] for key in ("system", "tools") if key in payload}
    snapshot["context_text"] = {key: context[key] for key in ("memory_access", "r_session", "data_contract")
                                if key in context}
    data = (json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    digest = sha256(data).hexdigest()
    directory.mkdir(exist_ok=True)
    try:
        with (directory / f"{digest}.json").open("xb") as stream:
            stream.write(data)
    except FileExistsError:
        pass
    return digest
