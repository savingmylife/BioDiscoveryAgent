"""Append-only research records scoped to one dataset and run."""
import json
import sqlite3
from uuid import uuid4


class Memory:
    kinds = {"dataset", "analysis", "evidence", "research_note"}

    def __init__(self, path, dataset_id, run_id, *, threaded=False):
        self.db = sqlite3.connect(path, check_same_thread=not threaded)
        self.db.row_factory = sqlite3.Row
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS scope (singleton INTEGER PRIMARY KEY CHECK(singleton=1), dataset TEXT, run TEXT)")
            self.db.execute("INSERT OR IGNORE INTO scope VALUES (1, ?, ?)", (dataset_id, run_id))
            if tuple(self.db.execute("SELECT dataset, run FROM scope").fetchone()) != (dataset_id, run_id):
                raise ValueError("Memory belongs to another dataset or run")
            self.db.execute("""CREATE TABLE IF NOT EXISTS records (
                id TEXT, version INTEGER, kind TEXT, body TEXT, reason TEXT,
                created TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(id,version))""")

    def save_memory(self, kind, content, refs, tags=()):
        if kind not in self.kinds or not isinstance(content, dict):
            raise ValueError("Invalid memory type or content")
        key = uuid4().hex
        body = dict(content=content, refs=list(refs), tags=list(tags), status="active")
        with self.db:
            self.db.execute("INSERT INTO records(id,version,kind,body) VALUES (?,1,?,?)",
                            (key, kind, json.dumps(body, allow_nan=False)))
        return key

    def read_memory(self, key, version=None):
        row = self.db.execute("""SELECT * FROM records WHERE id=? AND (? IS NULL OR version=?)
                                 ORDER BY version DESC LIMIT 1""", (key, version, version)).fetchone()
        if not row:
            raise KeyError(key)
        record = dict(row)
        record.update(json.loads(record.pop("body")))
        return record

    def update_memory(self, key, patch, reason):
        if not patch or set(patch) - {"status", "tags", "content", "refs"} or not reason.strip():
            raise ValueError("Invalid revision")
        old = self.read_memory(key)
        body = {k: old[k] for k in ("content", "tags", "status", "refs")}
        body.update(patch)
        with self.db:
            self.db.execute("INSERT INTO records(id,version,kind,body,reason) VALUES (?,?,?,?,?)",
                            (key, old["version"] + 1, old["kind"], json.dumps(body, allow_nan=False), reason))
        return self.read_memory(key)

    def search_memory(self, query="", kind=None, limit=20, *, key=None, version=None,
                      tag=None, status=None, offset=0, creation_order=False):
        """Latest records by default. An ID selects its revision history."""
        if not 1 <= limit <= 100 or offset < 0 or (version is not None and key is None):
            raise ValueError("Invalid memory page or version")
        rows = self.db.execute("""SELECT id, version FROM records r
            WHERE (:key IS NULL OR id=:key)
            AND (:version IS NULL OR version=:version)
            AND (:key IS NOT NULL OR version=(SELECT MAX(version) FROM records WHERE id=r.id))
            AND (:kind IS NULL OR kind=:kind)
            AND (:status IS NULL OR json_extract(body, '$.status')=:status)
            AND (:tag IS NULL OR :tag IN (SELECT value FROM json_each(body, '$.tags')))
            AND (instr(lower(id || body || coalesce(json_extract(body, '$.content.text'), '')
                            || coalesce(reason, '')), lower(:query))>0
                 OR (r.kind='analysis' AND json_type(r.body, '$.content.facts') IS NULL AND EXISTS (
                     SELECT 1 FROM records e
                     WHERE e.id=json_extract(r.body, '$.content.evidence_id')
                       AND e.kind='evidence' AND e.version=1
                       AND json_extract(e.body, '$.content.execution_id')=r.id
                       AND instr(lower(json_extract(e.body, '$.content.facts')), lower(:query))>0
                 )))
            ORDER BY CASE WHEN :creation_order THEN
                (SELECT original.rowid FROM records original WHERE original.id=r.id AND original.version=1)
                ELSE -r.rowid END
            LIMIT :limit OFFSET :offset""",
            dict(creation_order=creation_order, key=key, version=version, kind=kind, status=status, tag=tag,
                 query=query, limit=limit, offset=offset))
        return [self.read_memory(row["id"], row["version"]) for row in rows]

    def record_evidence(self, content, *, key=None, reason=""):
        refs = [*content["execution_ids"], *content.get("related_ids", [])]
        tags = ["verified", "selected", content["evidence_ref"]]
        if key is None:
            return self.save_memory("evidence", content, refs, tags), 1
        row = self.update_memory(key, dict(content=content, refs=refs, tags=tags), reason)
        return key, row["version"]

    def numbered_records(self):
        """Recover reference labels committed to SQLite before a graph checkpoint."""
        rows = self.db.execute("""
            SELECT r.id, tags.value AS label FROM records r, json_each(r.body, '$.tags') tags
            WHERE r.version=(SELECT MAX(version) FROM records WHERE id=r.id)
              AND ((r.kind='analysis' AND tags.value GLOB 'X[0-9]*')
                OR (r.kind='evidence' AND tags.value GLOB 'E[0-9]*')
                OR (r.kind='research_note' AND (tags.value GLOB 'N[0-9]*' OR tags.value GLOB 'L[0-9]*')))
        """)
        return [(row["label"], row["id"]) for row in rows]

    def identical_active_note(self, content):
        row = self.db.execute("""SELECT id, version FROM records r
            WHERE kind='research_note' AND json_extract(body, '$.status')='active'
            AND json_extract(body, '$.content')=json(?)
            AND version=(SELECT MAX(version) FROM records WHERE id=r.id)
            ORDER BY rowid DESC LIMIT 1""", (json.dumps(content, allow_nan=False),)).fetchone()
        return dict(row) if row else None
