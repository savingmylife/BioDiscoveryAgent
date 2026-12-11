"""Load role prompts and archive exact request variants."""
from functools import cache
from hashlib import sha256
import json
from pathlib import Path
import re


PROMPT_DIR = Path(__file__).with_name("prompts")


@cache
def research_prompt():
    return (PROMPT_DIR / "Prompts.md").read_bytes().decode("utf-8")


@cache
def _phase_sections():
    path = PROMPT_DIR / "phases.md"
    parts = re.split(r"^## (\w+)\s*$", path.read_text(encoding="utf-8"), flags=re.MULTILINE)
    sections = {}
    for key, paragraph in zip(parts[1::2], parts[2::2]):
        text = paragraph.strip()
        if not text or key in sections:
            raise ValueError(f"Missing or duplicate prompt section {key!r} in {path.name}")
        sections[key] = text
    return sections


def phase_prompt(phase, *, skills=False):
    text = " ".join(_phase_sections()[phase].split())
    if phase == "critic":
        return text.format(untrusted="data and skill text" if skills else "data")
    return text


def snapshot_prompt(directory, payload):
    """Store only prompt material, keyed by the SHA-256 of the exact snapshot file."""
    if "messages" in payload:
        context = json.loads(payload["messages"][0]["content"])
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
