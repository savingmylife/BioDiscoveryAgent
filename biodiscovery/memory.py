"""Append-only research records scoped to one dataset and run."""
import json
import sqlite3
from uuid import uuid4


class Memory:
    kinds = {"dataset", "analysis", "evidence", "hypothesis", "literature", "critique", "research_note"}

    def __init__(self, path, dataset_id, run_id):
        self.db = sqlite3.connect(path)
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
                      question_id=None, tag=None, status=None, offset=0, research_only=False, question_version=None):
        """Latest records by default. An ID selects its revision history."""
        if not 1 <= limit <= 100 or offset < 0 or (version is not None and key is None):
            raise ValueError("Invalid memory page or version")
        rows = self.db.execute("""SELECT id, version FROM records r
            WHERE (:key IS NULL OR id=:key)
            AND (:version IS NULL OR version=:version)
            AND (:key IS NOT NULL OR version=(SELECT MAX(version) FROM records WHERE id=r.id))
            AND (:kind IS NULL OR kind=:kind)
            AND (:research_only=0 OR kind IN ('hypothesis', 'research_note'))
            AND (:status IS NULL OR json_extract(body, '$.status')=:status)
            AND (:tag IS NULL OR :tag IN (SELECT value FROM json_each(body, '$.tags')))
            AND (:question IS NULL OR (kind='hypothesis' AND id=:question)
                 OR :question IN (SELECT value FROM json_each(body, '$.refs')))
            AND (:question_version IS NULL OR coalesce(json_extract(body, '$.content.methodology.question_version'),
                 json_extract(body, '$.content.hypothesis.question_version'),
                 json_extract(body, '$.content.discovery.question_version'))=:question_version)
            AND instr(lower(id || body || coalesce(reason, '')),lower(:query))>0
            ORDER BY rowid DESC LIMIT :limit OFFSET :offset""",
            dict(key=key, version=version, kind=kind, status=status, tag=tag, question=question_id,
                 query=query, limit=limit, offset=offset, research_only=research_only,
                 question_version=question_version))
        return [self.read_memory(row["id"], row["version"]) for row in rows]

    def identical_active_note(self, content):
        row = self.db.execute("""SELECT id, version FROM records r
            WHERE kind='research_note' AND json_extract(body, '$.status')='active'
            AND json_extract(body, '$.content')=json(?)
            AND version=(SELECT MAX(version) FROM records WHERE id=r.id)
            ORDER BY rowid DESC LIMIT 1""", (json.dumps(content, allow_nan=False),)).fetchone()
        return dict(row) if row else None

    def list_memory(self, kind=None, limit=20):
        return self.search_memory(kind=kind, limit=limit)
