"""Integration tests for an explicitly selected local R kernelspec."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import anndata
import nbformat
import numpy as np
import pandas as pd
from nbclient.exceptions import CellExecutionError, CellTimeoutError

from benchmarks.v2.run import DESIGN
from biodiscovery.agent import run_study
from biodiscovery.v2.isolation import Limits
from biodiscovery.v2.runtime import MetadataRuntime, digest, write_json
from v2_tests.test_workflow import Actions, accept, incomplete, inspect, question, reanalyze


@unittest.skipUnless(os.getenv("BDA_TEST_R_KERNEL"), "set BDA_TEST_R_KERNEL to use a local R kernel")
class RIntegration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.kernel = os.environ["BDA_TEST_R_KERNEL"]
        self.path = self.root / "study.h5ad"
        meta = pd.DataFrame(dict(unit=["private-id-1", "private-id-2", "private-id-3", "private-id-4"],
                                 group=["A", "A", "B", "B"], batch="1", unused_sensitive="private-info"),
                            index=list("abcd"))
        anndata.AnnData(X=np.ones((4, 1)), obs=meta).write_h5ad(self.path)
        self.original = digest(self.path)
        self.out = self.root / "run"

    def test_reanalysis_uses_new_r_facts_and_cites_final_artifact(self):
        def contrast(ctx):
            return "compare_yield", dict(question_id=next(iter(ctx["questions"])), purpose="Quantify the contrast.")
        def finish(ctx):
            eid = next(k for k, r in ctx["evidence"].items() if r["operation"] == "compare_yield")
            return "propose_finish", dict(request_review=True, status="COMPLETED", outcome="NO_OBSERVED_DIFFERENCE",
                                           interpretation="Equal observed capture.", limitations="Observed units only.",
                                           evidence=[eid])
        def revise(ctx):
            return "set_question", dict(operation="update", question_id=next(iter(ctx["questions"])), question="How large is the difference?",
                                         reason=ctx["review"]["reason"], status="investigating")
        model = Actions([question, inspect, incomplete, reanalyze, revise, contrast, finish, accept])
        report = run_study(self.path, self.out, "Assess cell capture", DESIGN, model, kernel=self.kernel)
        self.assertEqual(report["status"], "COMPLETED", report)
        self.assertEqual(len(report["evidence"]), 2)
        eid, = report["accepted_proposal"]["evidence"]
        self.assertEqual(report["evidence"][eid]["facts"]["difference"], 0)
        self.assertNotIn("private-", json.dumps(model.turns))
        self.assertNotIn("private-info", (self.out / "metadata.csv").read_text())
        self.assertEqual(digest(self.path), self.original)
        book = nbformat.read(self.out / "research.ipynb", as_version=4)
        nbformat.validate(book)
        code_cells = [cell for cell in book.cells if cell.cell_type == "code"]
        self.assertEqual(len(code_cells), 4)
        for record in report["evidence"].values():
            cell = next(cell for cell in code_cells if cell.id == record["cell_id"])
            self.assertEqual(cell.metadata.execution_id, record["execution_id"])
            self.assertEqual((self.out / record["script"]).read_text(), cell.source)

    def test_changed_artifact_cannot_become_reviewed_fact(self):
        def tamper(ctx):
            next((self.out / "artifacts").glob("*.json")).write_text("{}")
            return "propose_finish", dict(request_review=True, status="COMPLETED", outcome="DESCRIPTIVE",
                interpretation="A claim.", limitations="Unknown.", evidence=list(ctx["evidence"]))
        model = Actions([question, inspect, tamper, accept])
        report = run_study(self.path, self.out, "Assess study design", DESIGN, model, kernel=self.kernel)
        self.assertEqual(report["status"], "FAILED")
        self.assertEqual(report["reason"], "Evidence integrity check failed")
        self.assertIsNone(report["accepted_proposal"])
        self.assertEqual(report["evidence"], {})

    def test_artifact_changed_after_proposal_is_rejected_at_review(self):
        def finish(ctx):
            return "propose_finish", dict(request_review=True, status="COMPLETED", outcome="DESCRIPTIVE",
                interpretation="Observed group sizes.", limitations="Descriptive.", evidence=list(ctx["evidence"]))

        def tamper(ctx):
            self.assertEqual(ctx["phase"], "critic")
            next((self.out / "artifacts").glob("*.outputs.json")).write_text('[{"changed": true}]')
            return accept(ctx)

        model = Actions([question, inspect, finish, tamper])
        report = run_study(self.path, self.out, "Assess study design", DESIGN, model, kernel=self.kernel)
        self.assertEqual(report["status"], "FAILED")
        self.assertEqual(report["reason"], "Evidence integrity check failed")
        self.assertIsNone(report["accepted_proposal"])
        self.assertEqual(report["pending_proposal"]["limitations"], "Descriptive.")
        self.assertIsNone(report["last_review"])

    def test_session_persistence_real_image_error_timeout_limits_and_clean_environment(self):
        self.out.mkdir()
        (self.out / "executions").mkdir()
        (self.out / "artifacts").mkdir()
        write_json(self.out / "workflow.json", dict(dataset=str(self.path), sha256=self.original,
                                                    format="h5ad", design=DESIGN))
        with patch.dict(os.environ, {"BDA_TEST_SECRET": "fake-secret"}):
            limits = Limits(memory_mb=3072, cpu_seconds=120)
            runtime = MetadataRuntime(self.out, self.kernel, limits=limits)
            self.addCleanup(runtime.close)
            runtime.observe("inspect_design", "test")
            runtime._cell('x <- 21L; stopifnot(Sys.getenv("BDA_TEST_SECRET") == "")', "fixture")
            runtime._cell('print(x * 2L); plot(1:3); cat(readLines("/proc/self/limits"), sep="\\n")', "fixture")
            outputs = runtime.book.cells[-1].outputs
            self.assertTrue(any("image/png" in o.get("data", {}) for o in outputs))
            actual = "".join(o.get("text", "") for o in outputs)
            self.assertIn("42", actual)
            self.assertRegex(actual, rf"Max address space\s+{limits.memory_mb << 20}")
            self.assertRegex(actual, rf"Max cpu time\s+{limits.cpu_seconds}")
            with self.assertRaises(CellExecutionError):
                runtime._cell('stop("fixture failure")', "fixture")
            self.assertIn("fixture failure", runtime.book.cells[-1].outputs[-1].evalue)
            # Leave the timed-out kernel immediately. Never retry a possibly executed cell.
            runtime.client.timeout = 1
            with self.assertRaises(CellTimeoutError):
                runtime._cell("Sys.sleep(5)", "fixture")
            manager = runtime.client.km
            pid = manager.provisioner.pid
            runtime.close()
            self.assertFalse(Path(f"/proc/{pid}").exists())
            self.assertEqual(digest(self.path), self.original)
