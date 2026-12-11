"""Run-scoped bibliography archive shared by the workflow and the standalone probe."""
import json
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from ..literature import LiteratureSearch, PAGE_STATUSES, paper_keys
from .model import append_trace


class LiteratureLibrary:
    def __init__(self, root, memory):
        self.root, self.memory = Path(root), memory
        self.searcher = LiteratureSearch(lambda event: append_trace(self.root / "literature_requests.jsonl", event))
        self.cache = {}
        self.paper_index = {}
        self.pages = {}
        previous = []
        offset = 0
        while rows := memory.search_memory(kind="literature", tag="retrieval", limit=100, offset=offset):
            previous.extend(rows)
            offset += len(rows)
        for row in reversed(previous):
            self._index(row["id"], row["content"])

    def _index(self, retrieval_id, index):
        self.cache[index["cache_key"]] = retrieval_id
        for paper in index["papers"]:
            ids = [paper["paper_id"], *paper.get("paper_aliases", [])]
            for key in paper["keys"]:
                self.paper_index[key] = list(dict.fromkeys([*self.paper_index.get(key, []), *ids]))
            for paper_id in ids:
                self.pages.setdefault(paper_id, []).append(retrieval_id)

    def _page(self, retrieval_id):
        index = self.memory.read_memory(retrieval_id)["content"]
        raw = (self.root / index["artifact"]).read_bytes()
        if sha256(raw).hexdigest() != index["sha256"]:
            raise ValueError("Archived literature page failed integrity validation.")
        return json.loads(raw), index

    def _cached(self, cache_key):
        if (retrieval := self.cache.get(cache_key)) is None:
            return None
        page, index = self._page(retrieval)
        return {**page, "retrieval_id": retrieval, "retrieval": index["artifact"],
                "evidence_id": index["evidence_id"]}

    def _register(self, page, args):
        records, duplicates, index = [], [], []
        for paper in page["records"]:
            keys = paper_keys(paper)
            existing = list(dict.fromkeys(paper_id for key in keys for paper_id in self.paper_index.get(key, [])))
            if existing:
                paper = {**paper, "paper_id": existing[0], "paper_aliases": existing[1:]}
                refs = [self.memory.read_memory(rid)["content"]["evidence_id"]
                        for paper_id in existing for rid in self.pages[paper_id]]
                paper["evidence_ids"] = list(dict.fromkeys(ref for ref in refs if ref))
                duplicates.append(paper)
            else:
                source = next(key for key in keys if key.startswith("source:"))
                paper = {**paper, "paper_id": f"paper-{sha256(source.encode()).hexdigest()[:24]}"}
                records.append(paper)
            index.append(dict(paper_id=paper["paper_id"], paper_aliases=paper.get("paper_aliases", []), keys=keys))

        archived = {**page, "records": records, "duplicates": duplicates, "new_count": len(records),
                    "duplicate_count": page["duplicate_count"] + len(duplicates)}
        location = f"artifacts/{uuid4().hex}.json"
        path = self.root / location
        path.parent.mkdir(exist_ok=True)
        raw = (json.dumps(archived, ensure_ascii=False, indent=2) + "\n").encode()
        with path.open("xb") as stream:
            stream.write(raw)
        digest = sha256(raw).hexdigest()
        eid = None
        if records:
            code = Path(__file__).resolve().parents[1].joinpath("literature.py").read_bytes()
            code_digest = sha256(code).hexdigest()
            script = f"executions/literature-{code_digest}.py"
            script_path = self.root / script
            script_path.parent.mkdir(exist_ok=True)
            try:
                with script_path.open("xb") as stream:
                    stream.write(code)
            except FileExistsError:
                if script_path.read_bytes() != code:
                    raise ValueError("Archived literature adapter failed integrity validation.")
            record = dict(operation="search_literature", scope="retrieved bibliography",
                          purpose=args["query"], params=args, artifact=location, sha256=digest,
                          script=script, script_sha256=code_digest, inputs={}, facts=archived)
            eid = self.memory.save_memory("evidence", record, [], ["verified", "literature"])
        lookup = dict(artifact=location, sha256=digest, cache_key=archived["cache_key"], evidence_id=eid, papers=index)
        retrieval = self.memory.save_memory("literature", lookup, [eid] if eid else [], ["retrieval"])
        self._index(retrieval, lookup)
        return {**archived, "retrieval_id": retrieval, "retrieval": location, "evidence_id": eid}

    def search(self, query, limit=5, cursor=None, *, database=None):
        args = dict(query=query, limit=limit, cursor=cursor, database=database)
        page = self.searcher.search(**args, cached=self._cached)
        if page["status"] not in PAGE_STATUSES:
            return {key: value for key, value in page.items() if key != "requests"}
        if not page["cache_hit"]:
            page = self._register(page, args)
        append_trace(self.root / "literature_requests.jsonl", dict(
            event="retrieval", **{key: page[key] for key in (
                "lookup_id", "retrieval_id", "evidence_id", "cache_hit", "database_id", "request_count", "hit_count",
                "returned_count", "new_count", "duplicate_count",
            )},
        ))
        facts = {key: value for key, value in page.items() if key not in {"cache_key", "requests", "evidence_id"}}
        for group in ("records", "duplicates"):
            facts[group] = [{**paper, "abstract": (paper.get("abstract") or "")[:1000] or None,
                             "abstract_truncated": len(paper.get("abstract") or "") > 1000}
                            for paper in page[group]]
        if page["evidence_id"]:
            return dict(status=page["status"], evidence_id=page["evidence_id"], facts=facts)
        return facts

    def read_paper(self, paper_id, offset=0, limit=4000):
        if paper_id not in self.pages:
            raise ValueError("Unknown paper_id. Use an ID from a literature search in this run.")
        if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 16000:
            raise ValueError("Expected a nonnegative offset and a limit in 1..16000.")
        bibliography, sources, refs = {}, [], []
        abstract, abstract_source = "", None
        for retrieval in dict.fromkeys(self.pages[paper_id]):
            page, index = self._page(retrieval)
            for paper in (*page["records"], *page["duplicates"]):
                if paper_id != paper["paper_id"] and paper_id not in paper.get("paper_aliases", []):
                    continue
                for key, value in paper.items():
                    if key not in {"abstract", "evidence_ids", "paper_id", "paper_aliases", "provenance"} and value:
                        bibliography.setdefault(key, value)
                evidence = list(paper.get("evidence_ids", []))
                if index["evidence_id"] and paper in page["records"]:
                    evidence.append(index["evidence_id"])
                refs.extend(evidence)
                source = dict(retrieval_id=retrieval, database=page["database_id"], query=page["query"],
                              cursor=page["cursor"], retrieved=page["retrieved"], artifact=index["artifact"],
                              provenance=paper["provenance"], evidence_ids=evidence)
                if not abstract and paper.get("abstract"):
                    abstract, abstract_source = paper["abstract"], source
                sources.append(source)
        end = offset + limit
        return dict(paper_id=paper_id, bibliography=bibliography, abstract=abstract[offset:end] if abstract else None,
                    offset=offset, offset_unit="characters", next_offset=end if end < len(abstract) else None,
                    abstract_length=len(abstract), abstract_source=abstract_source,
                    evidence_ids=list(dict.fromkeys(refs)), sources=sources[:12], source_count=len(sources))
