"""Replay recorded R outputs through evidence registration without running archived code."""
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import nbformat

from biodiscovery.agent import run_study
from biodiscovery.memory import Memory
from biodiscovery.v2.runtime import RRuntime, digest
from biodiscovery.v2.workflow import IntegrityError, verify
from v2_tests.test_workflow import Actions, action


class ExecutionEvidenceTest(unittest.TestCase):
    def test_covid19_free05_outputs_register_partial_evidence(self):
        archive = Path(__file__).resolve().parents[1] / "outputs/covid19-free05"
        if not (archive / "research.ipynb").is_file():
            self.skipTest("covid19-free05 local archive is unavailable")
        book = nbformat.read(archive / "research.ipynb", as_version=4)
        numbers = (11, 14, 15, 16)
        recorded = {c.metadata.execution_number: c for c in book.cells
                    if c.metadata.get("execution_number") in numbers}
        for number in numbers:
            cell = recorded[number]
            self.assertEqual(cell.source, (archive / cell.metadata.script).read_text())

        no_output = nbformat.v4.new_code_cell("invisible(NULL)", metadata=dict(status="completed"))
        error_only = nbformat.v4.new_code_cell(
            'stop("fixture error")', metadata=dict(status="code_error", error="fixture error"), outputs=[
                nbformat.v4.new_output("stream", name="stderr", text="fixture warning"),
                nbformat.v4.new_output("error", ename="ERROR", evalue="fixture error", traceback=[]),
            ],
        )
        cells = [*(recorded[number] for number in numbers), error_only, no_output]
        fixtures = {cell.source: cell for cell in cells}

        def initialize(runtime):
            runtime.inputs = {"workflow.json": digest(runtime.root / "workflow.json")}
            runtime.exchange = runtime.root

        def replay(runtime, source, label, *, origin, execution_id, question_id, allow_code_error):
            entry = fixtures[source]
            cell, _, script = runtime.notebook.begin_cell(source, label, origin, execution_id, question_id)
            cell.outputs = deepcopy(entry.outputs)
            cell.metadata["status"] = entry.metadata.status
            if "error" in entry.metadata:
                cell.metadata["error"] = entry.metadata.error
            return script, cell

        def read_transcript(ctx):
            partial = next(brief for brief in ctx["evidence"].values() if brief.get("partial_result"))
            return "read_execution_output", dict(execution_id=partial["execution_id"], offset=0, limit=32)

        def conclude(ctx):
            refs = [key for key, brief in ctx["evidence"].items() if brief.get("partial_result")]
            return "propose_finish", dict(
                status="PARTIAL", outcome="DESCRIPTIVE", interpretation="Two archived cells emitted output before failing.",
                evidence=refs, limitations="Only output before each error is cited.",
                notes=[dict(kind="finding", text="Pre-error output was recorded.", evidence_ids=refs)],
            )

        def execute(cell):
            def request(ctx):
                args = dict(code=cell.source, purpose=cell.metadata.get("purpose", "Exercise empty output"), files=[])
                if cell is recorded[16]:
                    failure = ctx["execution_recovery"]["failures"][0]
                    args["recovery"] = dict(action="resume", execution_id=failure["execution_id"])
                return "execute_r", args
            return request

        model = Actions([
            *(execute(cell) for cell in cells),
            read_transcript, action("read_memory", kind="evidence"), conclude,
        ])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "fixture.rds"
            data.touch()
            run = root / "run"
            with patch.object(RRuntime, "initialize_study", initialize), patch.object(RRuntime, "_cell", replay):
                report = run_study(data, run, "Verify recorded execution evidence", {}, model,
                                   mode="reviewed", approve=lambda *_: True)
            self.assertEqual(report["status"], "PARTIAL", report)
            self.assertEqual(len(report["evidence"]), 4)
            self.assertEqual([record["status"] for record in report["executions"]],
                             ["completed", "code_error", "code_error", "completed", "code_error", "no_visible_output"])
            manifest = json.loads((run / "workflow.json").read_text())
            memory = Memory(run / "memory.sqlite", manifest["sha256"], manifest["run_id"])
            self.addCleanup(memory.db.close)

            partial_ids = []
            for index, number in enumerate(numbers):
                reply = model.turns[index + 1][2]["result"]
                result = json.loads(reply["content"])
                eid = result["evidence_id"]
                is_partial = number in (14, 15)
                self.assertEqual(reply["is_error"], is_partial)
                evidence = verify(memory, run, eid)
                self.assertEqual(bool(evidence.get("partial_result")), is_partial)
                self.assertEqual(evidence["facts"]["output"], recorded[number].outputs[0].text)
                execution = memory.read_memory(result["execution_id"])
                self.assertEqual(execution["status"], recorded[number].metadata.status)
                if is_partial:
                    partial_ids.append(eid)
                    self.assertTrue(result["partial_result"])
                    self.assertEqual(result["status"], "code_error")
                    self.assertEqual(evidence["facts"]["error"], recorded[number].metadata.error)
                    transcript = (run / evidence["transcript"]).read_text()
                    self.assertIn(recorded[number].outputs[-1].evalue, transcript)
                    notebook = nbformat.read(run / "research.ipynb", as_version=4)
                    cell = next(cell for cell in notebook.cells if cell.id == evidence["cell_id"])
                    self.assertEqual(cell.metadata.evidence_id, eid)
                    self.assertTrue(cell.metadata.partial_result)
                    self.assertEqual(cell.outputs[-1].output_type, "error")

            self.assertIn("numeric(0)", next(iter(report["evidence"].values()))["facts"]["output"])
            for turn in (5, 6):
                result = json.loads(model.turns[turn][2]["result"]["content"])
                self.assertNotIn("evidence_id", result)
            page = json.loads(model.turns[7][2]["result"]["content"])
            self.assertEqual(page["evidence_id"], partial_ids[0])
            self.assertEqual(page["status"], "code_error")
            rows = json.loads(model.turns[8][2]["result"]["content"])["records"]
            self.assertEqual({row["record_id"] for row in rows if row.get("partial_result")}, set(partial_ids))
            self.assertEqual(report["unreviewed_proposal"]["evidence"], partial_ids)
            evidence = report["evidence"][partial_ids[0]]
            memory.update_memory(evidence["execution_id"], {"status": "completed"}, "Fixture mismatch")
            with self.assertRaises(IntegrityError):
                verify(memory, run, partial_ids[0])
