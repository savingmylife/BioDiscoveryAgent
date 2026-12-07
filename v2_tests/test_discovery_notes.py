import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from biodiscovery.agent import run_study
from v2_tests.test_workflow import Actions, action


class DiscoveryNotesTest(unittest.TestCase):
    def test_candidate_revisions_and_literature_guard(self):
        def finding(status, **fields):
            return dict(kind="finding", text="Candidate observation", question_id="Q01",
                        discovery=dict(question_version=1, hypothesis_ids=["N01"],
                                       novelty_status=status, **fields))

        first = finding("unknown", evidence_status="insufficient",
                        validation_status="not_verifiable_with_current_data")
        revised = finding("possible_increment", possible_increment="Compare the settings",
                          literature_ids=["E01"], uncertainty="Could sampling explain the pattern?",
                          next_validation="Check an independent cohort",
                          expected_information_value="Distinguish pattern from sampling")
        revised.update(note_id="N02", reason="Retrieved comparison source")

        def update_question(ctx):
            candidate = next(note for note in ctx["research_notes"] if "discovery" in note)
            self.assertEqual(candidate["discovery"]["next_validation"], "Check an independent cohort")
            self.assertNotIn("possible_increment", candidate["discovery"])
            self.assertNotIn("hypothesis_ids", candidate["discovery"])
            return "set_question", dict(operation="update", question_id="Q01", question="Narrowed?",
                                        reason="Refined scope", status="investigating")

        def read_old(ctx):
            self.assertFalse(any("discovery" in note for note in ctx["research_notes"]))
            return "read_memory", dict(record_id="N02", version=1)

        model = Actions([
            action("set_question", operation="create", question="What is the pattern?", reason="Explore",
                   status="investigating"),
            action("write_research_notes", notes=[dict(kind="hypothesis", text="Sampling effect", question_id="Q01")]),
            action("search_literature", query="no fixture hits"),
            action("write_research_notes", notes=[finding("possible_increment", possible_increment="No hits")]),
            action("write_research_notes", notes=[first]),
            action("search_literature", query="fixture comparison"),
            action("write_research_notes", notes=[revised]),
            update_question, read_old,
            action("propose_finish", status="INSUFFICIENT_DATA", outcome="UNRESOLVED",
                   interpretation="Fixture.", limitations="No empirical inference."),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root/"data.rds"
            data.touch()
            with patch("biodiscovery.v2.workflow.search_literature", side_effect=[
                {"records": []}, {"records": [{"title": "Fixture comparison"}]}
            ]):
                report = run_study(data, root/"run", "Check candidate records", {}, model,
                                   literature=True, budget=10)
        self.assertEqual(report["status"], "INSUFFICIENT_DATA", report["reason"])
        self.assertIn("requires a comparison and retrieved literature", model.turns[4][2]["result"]["content"])
        old = json.loads(model.turns[9][2]["result"]["content"])["records"][0]["discovery"]
        self.assertEqual(old["novelty_status"], "unknown")
        self.assertEqual(list(old["hypothesis_versions"].values()), [1])
