import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from biodiscovery.agent import run_study
from v2_tests.test_workflow import Actions, action


class HypothesisRelationsTest(unittest.TestCase):
    def test_competing_hypotheses_and_versioned_predictions(self):
        def note(text, status=None, **kwargs):
            prediction = dict(prediction_id="direction", prediction="A directional result")
            if status:
                prediction["relations"] = [dict(evidence_id="E01", relation=status)]
            return dict(kind="hypothesis", text=text, question_id="Q01",
                        hypothesis=dict(question_version=1, predictions=[prediction]), **kwargs)

        def revise(ctx):
            notes = [n for n in ctx["research_notes"] if "hypothesis" in n]
            self.assertEqual(len(notes), 2)
            self.assertEqual({n["hypothesis"]["predictions"][0]["relations"][0]["relation"]
                              for n in notes}, {"supports", "contradicts"})
            self.assertTrue(all(len(n["evidence_ids"]) == 1 for n in notes))
            return "write_research_notes", {"notes": [
                note("Refined explanation", note_id="N01", reason="Changed scope")
            ]}

        def update_question(ctx):
            revised = next(n for n in ctx["research_notes"] if n["text"] == "Refined explanation")
            self.assertEqual(revised["hypothesis"]["predictions"][0]["prediction_id"], "direction")
            self.assertFalse(revised["hypothesis"]["predictions"][0]["relations"])
            return "set_question", dict(operation="update", question_id="Q01", question="Updated question",
                                        reason="Narrowed", status="investigating")

        def read_original(ctx):
            self.assertFalse(any("hypothesis" in n for n in ctx["research_notes"]))
            return "read_memory", dict(record_id="N01", version=1)

        invalid = note("Invalid", "inconclusive")
        invalid["hypothesis"]["predictions"][0]["relations"][0]["evidence_id"] = "E09"
        model = Actions([
            action("set_question", operation="create", question="What explains the observation?",
                   reason="Explore alternatives", status="investigating"),
            action("search_literature", query="synthetic source"),
            action("write_research_notes", notes=[invalid]),
            action("write_research_notes", notes=[note("First explanation", "supports"),
                                                   note("Competing explanation", "contradicts")]),
            revise, update_question, read_original,
            action("propose_finish", status="INSUFFICIENT_DATA", outcome="UNRESOLVED",
                   interpretation="Fixture.", limitations="No scientific inference."),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root/"data.rds"
            data.touch()
            with patch("biodiscovery.v2.workflow.search_literature", return_value={"records": [{"title": "Fixture"}]}):
                report = run_study(data, root/"run", "Check reasoning records", {}, model, literature=True, budget=8)
        self.assertEqual(report["status"], "INSUFFICIENT_DATA", report["reason"])
        self.assertIn("Unknown E reference", model.turns[3][2]["result"]["content"])
        record = json.loads(model.turns[7][2]["result"]["content"])["records"][0]
        self.assertEqual(record["hypothesis"]["predictions"][0]["relations"][0]["relation"], "supports")
