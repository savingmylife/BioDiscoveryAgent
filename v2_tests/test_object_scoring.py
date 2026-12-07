from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
import unittest

score_run = run_path(str(Path(__file__).resolve().parents[1] /
                         "benchmarks/v2/object_inspection/score.py"))["score_run"]


class ObjectScoringTests(unittest.TestCase):
    def test_read_only_verification_and_numeric_format_are_separate(self):
        with TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "write.R").write_text('write("...", "answer.json")')
            (run / "read.R").write_text('jsonlite::fromJSON("answer.json")')
            answer = run / "answer.json"
            answer.write_text('{"total":[12]}')
            report = dict(status="COMPLETED", evidence={"E": dict(execution_id="X1", files=[
                dict(name="answer.json", path=answer.name, sha256=sha256(answer.read_bytes()).hexdigest())
            ])}, executions=[
                dict(origin="model", execution_id=e, script=s, status="completed")
                for e, s in (("X1", "write.R"), ("X2", "read.R"))
            ])
            (run / "report.json").write_text(json.dumps(report))
            (run / "usage.json").write_text('{"calls":2,"responses":[]}')
            result = score_run(run, {"total": 12})
            self.assertEqual(result["answer_attempts"], 1)
            self.assertEqual(result["final"], dict(execution_id="X1", numeric_correct=True, format_correct=False))
            answer.write_text('{"total":12}')
            self.assertFalse(score_run(run, {"total": 12})["final"]["numeric_correct"])
