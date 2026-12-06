"""Model-facing catalog over the existing R, Skill, and literature interfaces."""
import json
import re
from collections import Counter
from pathlib import Path
from unicodedata import normalize

from ..literature import DATABASE_NAMES
from .prompts import prompt


COMMON_TERMS = frozenset("""
    group groups data dataset datasets analysis analyses model models use using used
    based results result function functions tools package packages software method methods
    available installed study studies compare comparison summary summaries
    assess assessing check checking choose consider determine evaluate inspect
    from into with for the and that this which what how can are does have current
    an as at be by in is it of on or per so to was were when where while will
    分组 数据 数据集 分析 模型 方法 结果 软件 软件包 工具 研究 比较
""".split())


def terms(text):
    return set(re.findall(r"[^\W_]{2,}", text)) - COMMON_TERMS


def name_matches(text, name, *, require_reference=False):
    if name not in text:
        return False
    # A trailing full stop is punctuation, while a dot inside an R name is significant.
    token = rf"(?<![a-z0-9_.]){re.escape(name)}(?![a-z0-9_]|\.[a-z0-9_])"
    if not require_reference:
        return bool(re.search(token, text))
    return text.strip(" .?!。？！") == name or bool(re.search(
        rf"`{token}`|{token}\s*::|\b(?:r\s+)?package\s+{token}|"
        rf"{token}\s*(?:软件包|包)|(?:软件包|包)\s*{token}|"
        rf"\b(?:library|require(?:namespace)?|packageversion)\s*\(\s*[\"']?{token}", text
    ))


def phrase_matches(text, phrase):
    # Match Chinese phrases inside continuous text and English terms at word boundaries.
    pattern = r"[\s-]+".join(map(re.escape, re.split(r"[\s-]+", phrase)))
    left = r"(?<![a-z0-9])" if phrase[0].isascii() else ""
    right = r"(?![a-z0-9])" if phrase[-1].isascii() else ""
    return bool(re.search(left + pattern + right, text))


def select_resources(resources, goal, questions):
    """Rank descriptions locally. These suggestions never determine tool availability."""
    resources = tuple(resources)
    goal = normalize("NFKC", goal).casefold()
    questions = tuple(normalize("NFKC", question).casefold() for question in questions)
    query = terms(goal)
    focused = terms(" ".join(questions))
    frequencies = Counter((category, term) for category, _, keywords in resources for term in keywords)
    ranked = []
    for category, resource, keywords in resources:
        name = resource["name"].casefold()
        software = category == "software_libraries"
        require_reference = software and (not keywords or name in {"matrix", "stats"})
        named_in_question = any(name_matches(text, name, require_reference=require_reference) for text in questions)
        exact = named_in_question or name_matches(goal, name, require_reference=require_reference)
        if exact:
            reason = f"Explicit name: {resource['name']}"
            score = 2 if named_in_question else 1
        else:
            if software or category == "skills":
                # Skill descriptions use words for English and unspaced phrases for Chinese.
                phrases = keywords if software else {term for term in keywords if not term.isascii()}
                in_question = {term for term in phrases if any(phrase_matches(text, term) for text in questions)}
                matches = in_question | {term for term in phrases if phrase_matches(goal, term)}
                if not software:
                    matches |= keywords & (query | focused)
                    in_question |= keywords & focused
            else:
                matches = keywords & (query | focused)
                in_question = matches & focused
            if not matches:
                continue
            weights = {term: (2 if term in in_question else 1) / frequencies[category, term] for term in matches}
            strongest = sorted(matches, key=lambda term: (-weights[term], -len(term), term))[:2]
            score = sum(weights[term] for term in strongest)
            reason = "Matched terms: " + ", ".join(strongest)
        ranked.append((exact, score, category, {**resource, "match_reason": reason}))
    selection = {}
    for _, _, category, resource in sorted(ranked, key=lambda item: (-item[0], -item[1], item[3]["name"])):
        group = selection.setdefault(category, [])
        if len(group) < (3 if category == "software_libraries" else 2):
            group.append(resource)
    return selection


class ScientificEnvironment:
    def __init__(self, runtime, skills):
        self.runtime, self.skills = runtime, skills
        self.cached_query = None
        self.suggestions = {}

    def catalog(self, tools, goal, questions):
        by_name = {tool["name"]: tool for tool in tools}
        scientific_tools = [name for name in ("inspect_design", "compare_yield") if name in by_name]
        catalog = {"agent_tools": list(by_name), "scientific_tools": scientific_tools}
        if "execute_r" in by_name:
            permission = ("Per-cell local approval required." if self.runtime.mode == "reviewed"
                          else "Available in the isolated R session.")
            catalog["r_packages"] = dict(access="execute_r", status="available", permission=permission,
                                         description=prompt("runtime.r_discovery"))
            catalog["documentation"] = dict(access="execute_r", status="available", permission=permission,
                                            description=prompt("runtime.r_documentation"))
            catalog["know_how"] = ["r_packages", "documentation"]
            catalog["data_resources"] = {"study": {"bindings": ["obj", "design"], "access": "execute_r"}}
        elif scientific_tools:
            catalog["data_resources"] = {"study": {"scope": "trusted metadata", "access": scientific_tools}}
        if "load_skill" in by_name and self.skills is not None and self.skills.index:
            catalog["skills"] = dict(index="skill_index", access=["load_skill", "read_skill_resource"],
                                     status="available", permission="Local indexed text only.")
            catalog.setdefault("know_how", []).append("skill_index")
        if "search_literature" in by_name:
            databases = by_name["search_literature"]["input_schema"]["properties"]["database"]["enum"]
            catalog["external_services"] = [
                dict(name=DATABASE_NAMES[key], access="search_literature", database=key, status="enabled",
                     description="Published bibliographic records and abstracts.",
                     permission="Public search terms only. Service reachability is checked on use.")
                for key in databases]
            catalog.setdefault("data_resources", {})["literature"] = "external_services"

        active = tuple(item["question"] for item in questions.values()
                       if item["status"] in {"investigating", "unresolved"})[-4:]
        key = (goal, active, "execute_r" in by_name, "skills" in catalog)
        if key != self.cached_query:
            self.cached_query = key
            self.suggestions = {}
            try:
                self.suggestions = select_resources(self.candidates(catalog), goal, active)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                # Discovery and every existing access path remain available.
                pass
        if self.suggestions:
            catalog["suggested_resources"] = self.suggestions
        return catalog

    def candidates(self, catalog):
        if "r_packages" in catalog:
            registry = {item["package"]: item for item in json.loads(
                Path(__file__).with_name("software_registry.json").read_text(encoding="utf-8"))}
            for package in getattr(self.runtime, "software_libraries", ()):
                resource = {**package, "access": "execute_r", "status": "installed"}
                keywords = set()
                if entry := registry.get(package["name"]):
                    resource.update(title=package["description"], description=entry["description"],
                                    source=entry["source"])
                    keywords = {normalize("NFKC", term).casefold().strip()
                                for term in entry["capabilities"] + entry["aliases"]}
                    keywords.difference_update(COMMON_TERMS, {""})
                yield "software_libraries", resource, keywords
            for name in ("r_packages", "documentation"):
                yield "know_how", {"name": name, "access": "execute_r"}, terms(catalog[name]["description"].casefold())
        if "skills" in catalog:
            for name, description in self.skills.index.items():
                yield "skills", {"name": name, "access": "load_skill", "description": description[:360]}, terms(
                    normalize("NFKC", description).casefold())
