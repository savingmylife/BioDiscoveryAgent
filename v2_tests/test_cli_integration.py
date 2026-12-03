import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from biodiscovery.agent import main
from biodiscovery.v2.skills import Skills
from v2_tests.test_workflow import Actions, accept, action, incomplete, question


class CliIntegration(unittest.TestCase):
    def setUp(self):
        # CLI wiring tests use empty inputs. The separate isolated test below exercises real initialization.
        init = patch("biodiscovery.v2.runtime.RRuntime.initialize_study", return_value={"object_name":"obj"})
        self.initialize = init.start()
        self.addCleanup(init.stop)

    def test_research_config_is_replaceable_and_cli_defaults_to_isolated_tools(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data = root / "study.rds"
            data.touch()  # These paths stop at planning; no R execution.
            for i, goal in enumerate(("Study measurement variation", "Describe missing annotations")):
                req = root / "research.json"
                req.write_text(json.dumps(dict(goal=goal, background="Study context",
                                               constraints="Observed units only", design={})))
                model = Actions([question, incomplete, accept])
                run = root / f"run-{i}"
                with patch("biodiscovery.agent.ConfiguredModel", return_value=model):
                    status = main([str(data), str(run), "--research", str(req), "--use-configured-model",
                                   "--memory-mb", "3100", "--threads", "2", "--literature"])
                self.assertEqual(status, 0)
                context, tools, _ = model.turns[1]
                self.assertEqual(context["goal"], goal)
                self.assertEqual(context["background"], "Study context")
                self.assertEqual(context["constraints"], "Observed units only")
                offered = {tool["name"] for tool in tools}
                self.assertIn("execute_r", offered)
                self.assertIn("read_execution_output", offered)
                self.assertIn("search_literature", offered)
                self.assertNotIn("compare_yield", offered)
                manifest = json.loads((run / "workflow.json").read_text())
                self.assertEqual(manifest["limits"]["memory_mb"], 3100)
                self.assertEqual(manifest["limits"]["threads"], 2)
                self.assertEqual(manifest["execution"], "isolated")

    def test_reviewed_refusal_precedes_generated_cell(self):
        def request(ctx):
            return "execute_r", dict(question_id=next(iter(ctx["questions"])), purpose="Inspect", code="dim(obj)", files=[])
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data = root / "study.rds"
            data.touch()
            with patch("biodiscovery.agent.ConfiguredModel", return_value=Actions([question, request])), patch(
                "biodiscovery.agent.approve_cell", return_value=False
            ) as approve:
                self.assertEqual(main([str(data), str(root/"run"), "--research-goal", "Measure coverage",
                                       "--mode", "reviewed", "--use-configured-model"]), 1)
            approve.assert_called_once_with("dim(obj)", "Inspect", [])
            self.initialize.assert_called_once()
            self.assertEqual(json.loads((root/"run"/"report.json").read_text())["status"], "HUMAN_REQUIRED")

    def test_skill_body_persists_and_resources_are_bounded_to_the_loaded_skill(self):
        name = "dataset-profiling"
        skills = Skills()
        self.assertIn(name, skills.index)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data = root / "data.rds"
            data.touch()
            resource = "references/output-schema.md"
            model = Actions([action("load_skill", name=name),
                             action("read_skill_resource", name=name, path=resource, offset=0),
                             action("read_skill_resource", name=name, path="../other", offset=0),
                             incomplete, accept])
            with patch("biodiscovery.agent.ConfiguredModel", return_value=model):
                main([str(data), str(root/"run"), "--research-goal", "Assess design", "--use-configured-model"])
            self.assertIn(resource, json.loads(model.turns[1][2]["result"]["content"])["resources"])
            self.assertTrue(json.loads(model.turns[2][2]["result"]["content"])["text"])
            self.assertTrue(model.turns[3][2]["result"]["is_error"])
            self.assertIn("## Procedure", model.turns[3][0]["guides"][name])
            skill = root / "sample"
            skill.mkdir()
            (skill/"SKILL.md").write_text("---\nname: sample\ndescription: Test guide\n---\nContent")
            (skill/"external").symlink_to(data)
            with self.assertRaises(OSError):
                Skills(root).resource("sample", "external")


@unittest.skipUnless(os.getenv("BDA_TEST_SEURAT_RDS"), "select a local Seurat object for the isolated CLI test")
class IsolatedCliTest(unittest.TestCase):
    def test_repair_transcript_and_nonstandard_result_reach_critic(self):
        def cell(source):
            def request(ctx):
                return "execute_r", dict(question_id=next(iter(ctx["questions"])),
                                         purpose="Verify persistent expression axes", code=source, files=[])
            return request

        model = Actions([
            lambda ctx: ("execute_r", dict(purpose="Inspect the loaded binding", code='before <- ncol(obj); stop("repair this cell")', files=[])), question,
            cell('cat(strrep("a",6100)); cat("after-repair", before - ncol(obj)); plot(1:3)'),
            lambda ctx: ("read_execution_output", dict(execution_id=next(iter(ctx["evidence"].values()))["execution_id"],
                                                        offset=6000)),
            lambda ctx: ("read_execution_output", dict(execution_id=next(iter(ctx["evidence"].values()))["execution_id"],
                                                        offset=0, format="notebook_json")),
            lambda ctx: ("propose_finish", dict(status="COMPLETED", outcome="NO_OBSERVED_DIFFERENCE",
                                                interpretation="Cell count was stable in this session.",
                                                limitations="Engineering fixture.", evidence=list(ctx["evidence"]))),
            accept])
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)/"run"
            with patch("biodiscovery.agent.ConfiguredModel", return_value=model):
                main([os.environ["BDA_TEST_SEURAT_RDS"], str(run), "--research-goal", "Check object stability",
                      "--kernel", os.environ["BDA_TEST_R_KERNEL"], "--memory-mb", "3584", "--use-configured-model"])
            report = json.loads((run/"report.json").read_text())
            self.assertEqual(report["status"], "COMPLETED", report["reason"])
            self.assertTrue(model.turns[1][2]["result"]["is_error"])
            self.assertIn("repair this cell", model.turns[1][2]["result"]["content"])
            observed = json.loads((run/"initial-observation.json").read_text())
            self.assertEqual(observed, model.turns[0][0]["initial_observation"])
            self.assertEqual(observed["object_name"], "obj")
            self.assertGreater(observed["dimensions"]["cells"], 0)
            self.assertTrue(observed["assays"][0]["layers"])
            self.assertEqual(model.turns[3][2]["result"]["content"][1]["type"], "image")
            self.assertIn("after-repair 0", json.loads(model.turns[4][2]["result"]["content"])["text"])
            self.assertIn('"output_type"', json.loads(model.turns[5][2]["result"]["content"])["text"])
