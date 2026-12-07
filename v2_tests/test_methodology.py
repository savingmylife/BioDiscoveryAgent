import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import nbformat

from biodiscovery.agent import run_study
from v2_tests.test_workflow import Actions, action


class MethodologyTest(unittest.TestCase):
    def test_support_current_method_and_question_revision(self):
        def initialize(runtime):
            runtime.exchange = runtime.root
            runtime.inputs = {}

        def cell(runtime, source, purpose, *, origin, execution_id, question_id, allow_code_error):
            entry, _, script = runtime.notebook.begin_cell(source, purpose, origin, execution_id, question_id)
            entry.outputs = [nbformat.v4.new_output("stream", name="stdout", text="Observed paired records.\n")]
            entry.metadata["status"] = "completed"
            return script, entry

        def note(method, assumptions, **kwargs):
            return dict(kind="methodology", text="Design rationale", question_id="Q01", **kwargs,
                        methodology=dict(question_version=1, estimand="Mean response difference",
                                         experimental_unit="Independent study unit", method=method, rationale="Scope",
                                         assumptions=assumptions))
        def review_current(ctx):
            current = [n["methodology"]["method"] for n in ctx["research_notes"] if n["kind"] == "methodology"]
            self.assertEqual(current, ["Revised method"])
            return "set_question", dict(operation="update", question_id="Q01",
                question="What is the paired response difference?", reason="Narrowed", status="investigating")

        def review_history(ctx):
            self.assertFalse(any(n["kind"] == "methodology" for n in ctx["research_notes"]))
            return "read_memory", dict(record_id="N01", version=1)

        model = Actions([
            action("set_question", operation="create", question="What is the difference?", reason="Design",
                   status="investigating"),
            action("execute_r", code='cat("Observed paired records.")', purpose="Inspect design",
                   intent="environment", question_id="Q01"),
            action("write_research_notes", notes=[note("Original", [
                dict(assumption="Matching checked", status="verified")])]),
            action("write_research_notes", notes=[note("Original", [
                dict(assumption="Matching checked", status="verified", observation_ids=["X01"])])]),
            action("write_research_notes", notes=[note("Revised method", [
                dict(assumption="Missingness", status="unresolved")], note_id="N01", reason="Reconsidered")]),
            review_current, review_history,
            action("propose_finish", status="INSUFFICIENT_DATA", outcome="UNRESOLVED",
                   interpretation="Fixture.", limitations="No research inference."),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root/"data.rds"
            data.touch()
            with patch("biodiscovery.v2.runtime.RRuntime.initialize_study", initialize), patch(
                "biodiscovery.v2.runtime.RRuntime._cell", cell
            ):
                report = run_study(data, root/"run", "Check method history", {}, model, mode="reviewed",
                                   approve=lambda *_: True, budget=8)
        self.assertEqual(report["status"], "INSUFFICIENT_DATA", report["reason"])
        self.assertIn("requires observation_ids", model.turns[3][2]["result"]["content"])
        old = json.loads(model.turns[7][2]["result"]["content"])["records"][0]
        self.assertEqual(old["methodology"]["method"], "Original")
        self.assertTrue(old["methodology"]["assumptions"][0]["observation_ids"])
