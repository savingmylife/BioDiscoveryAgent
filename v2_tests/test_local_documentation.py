import json
import os
from pathlib import Path
import tempfile
import unittest

from biodiscovery.agent import run_study
from v2_tests.test_cli_integration import create_seurat_fixture
from v2_tests.test_workflow import Actions, action


@unittest.skipUnless(os.getenv("BDA_TEST_R_KERNEL"), "select a local R kernel")
class LocalDocumentationTest(unittest.TestCase):
    def test_installed_help_status_paging_and_memory(self):
        query = lambda pkg, topic: action("read_r_documentation", package=pkg, topic=topic)
        model = Actions([
            query("stats", "lm"),
            action("read_execution_output", execution_id="X01", offset=1600, limit=16000),
            query("NoSuchFixturePackage", "lm"),
            query("stats", "noSuchFixtureTopic"),
            query("stats", ".approxfun"),
            action("read_memory", kind="documentation", limit=12),
            action("execute_r", code='identity(1, unknown=TRUE)', purpose="Check installed interface"),
            action("execute_r", code='stop("fixture arithmetic failure")', purpose="Check unrelated error"),
            action("propose_finish", status="INSUFFICIENT_DATA", outcome="UNRESOLVED",
                   interpretation="Documentation fixture.", limitations="No analysis."),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "data.rds"
            kernel = os.environ["BDA_TEST_R_KERNEL"]
            create_seurat_fixture(data, kernel)
            report = run_study(data, root / "run", "Check local help.", {}, model,
                               mode="reviewed", approve=lambda *_: True, kernel=kernel,
                               no_skills=True, budget=9)
        def result(turn):
            return json.loads(model.turns[turn][2]["result"]["content"])
        first = result(1)
        self.assertEqual(first["documentation"]["status"], "available")
        self.assertTrue(first["documentation"]["version"])
        self.assertIn("Usage:", first["facts"]["output"])
        self.assertEqual(first["continuation"]["offset"], 1600)
        self.assertIn("Examples:", result(2)["text"])
        for turn, status in ((3,"package_not_installed"), (4,"topic_not_found"),
                             (5,"documentation_unavailable")):
            self.assertEqual(result(turn)["documentation"]["status"], status)
        self.assertEqual(len(result(6)["records"]), 4)
        self.assertIn("documentation_hint", result(7))
        self.assertNotIn("documentation_hint", result(8))
        self.assertEqual(report["status"], "INSUFFICIENT_DATA")
        self.assertFalse(report["evidence"])
