import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx2 as httpx
from anthropic import Anthropic
from jupyter_client.kernelspec import KernelSpecManager

from biodiscovery.agent import main, run_study
from biodiscovery.v2.model import ConfiguredModel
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


@unittest.skipUnless(os.getenv("BDA_TEST_R_KERNEL"), "select a local R kernel with SeuratObject")
class InitialObservationIntegration(unittest.TestCase):
    def observe(self, design, *, size=10):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        data, run = root / "study.rds", root / "run"
        kernel = os.environ["BDA_TEST_R_KERNEL"]
        r = Path(KernelSpecManager().get_kernel_spec(kernel).argv[0])
        subprocess.run([str(r.with_name("Rscript")), "--vanilla", "-e", """
            n <- as.integer(commandArgs(TRUE)[2L])
            cells <- paste0("private-cell-", seq_len(n))
            counts <- matrix(1L, 2L, n, dimnames = list(c("feature1", "feature2"), cells))
            obj <- SeuratObject::CreateSeuratObject(counts)
            obj$arm <- factor(rep_len(c(rep("private-ref", 4), rep("private-tgt", 4), NA, " "), n),
                              levels = c("private-ref", "private-tgt", " ", "unused-level"))
            obj$sample <- rep_len(c("u1", "u1", "u2", "u3", "u1", "u4", "u4", NA, "u5", "u5"), n)
            obj$sample <- ifelse(is.na(obj$sample), NA, paste0("private-unit-", obj$sample))
            obj$run_batch <- rep_len(c("b1", "b1", "b2", NA, "b2", "b3", "b3", "b3", "b1", NA), n)
            obj$annotation <- rep_len(c("private-type-T", "private-type-T", "private-type-M", NA,
                                        "private-type-M", "private-type-T", "private-type-T",
                                        "private-type-M", NA, "private-type-T"), n)
            obj$score <- rep_len(c(4.25, NA_real_, NaN, 7.5), n)
            obj$unique_label <- paste0("private-label-", seq_len(n))
            saveRDS(obj, commandArgs(TRUE)[1L])
        """, str(data), str(size)], check=True, capture_output=True, text=True, timeout=30)
        contexts = []
        actions = iter((question, incomplete, accept))

        def respond(request):
            payload = json.loads(request.content)
            context = json.loads(payload["messages"][0]["content"])
            contexts.append(context)
            name, arguments = next(actions)(context)
            return httpx.Response(200, json=dict(
                id="msg", type="message", role="assistant", model="fixture", stop_reason="tool_use",
                content=[dict(type="tool_use", id=f"tool{len(contexts)}", name=name, input=arguments)],
                usage=dict(input_tokens=12, output_tokens=7)))

        model = object.__new__(ConfiguredModel)
        model.name = "fixture"
        model.client = Anthropic(api_key="fixture", base_url="http://fixture.invalid",
                                 http_client=httpx.Client(transport=httpx.MockTransport(respond)), max_retries=0)
        self.addCleanup(model.client.close)
        report = run_study(data, run, "Describe the study design", design, model, kernel=kernel, mode="reviewed")
        self.assertEqual(report["status"], "INSUFFICIENT_DATA", report)
        first_context = contexts[0]
        self.assertNotIn("private-", json.dumps(first_context))
        observation = first_context["initial_observation"]
        self.assertEqual(observation, json.loads((run / "initial-observation.json").read_text()))
        return observation

    def test_first_request_includes_metadata_design_and_declared_composition(self):
        observed = self.observe(dict(group_field="arm", unit_field="sample", batch_field="run_batch",
                                     reference="private-ref", target="private-tgt", independent_units=False,
                                     paired=True, cell_type_field="annotation"))
        self.assertEqual(observed["object_name"], "obj")
        self.assertEqual(observed["dimensions"], {"features": 2, "cells": 10})
        self.assertTrue(observed["assays"][0]["layers"])
        metadata = {field["field"]: field for field in observed["metadata_summary"]}
        self.assertEqual(list(metadata), observed["metadata_fields"])
        self.assertEqual(metadata["arm"], dict(field="arm", classes=["factor"], missing=1, unique_nonmissing=3))
        self.assertEqual(metadata["score"], dict(field="score", classes=["numeric"], missing=5, unique_nonmissing=2))
        design = observed["experimental_design"]
        self.assertEqual(design["group"], dict(status="available", field="arm", missing_cells=2))
        self.assertEqual(design["unit"]["missing_cells"], 1)
        self.assertEqual(design["batch"]["missing_cells"], 2)
        self.assertIs(design["independent_units_declared"], False)
        self.assertIs(design["paired_declared"], True)
        self.assertEqual(design["groups"], [
            dict(group_id=1, contrast_role="reference", cells=4, observed_units=3,
                 observed_batches=2, batches_shared_with_other_groups=1),
            dict(group_id=2, contrast_role="target", cells=4, observed_units=2,
                 observed_batches=2, batches_shared_with_other_groups=1),
        ])
        for key, expected in dict(observed_units=5, units_with_multiple_cells=3, units_in_multiple_groups=1,
                                  observed_batches=3, batches_with_multiple_groups=1, units_in_multiple_batches=1,
                                  cells_with_group_and_unit=7, cells_with_group_and_batch=7,
                                  cells_with_unit_and_batch=7).items():
            self.assertEqual(design[key], expected, key)
        composition = observed["cell_composition"]
        self.assertEqual(composition["status"], "available")
        self.assertEqual(composition["annotation"]["missing_cells"], 2)
        self.assertEqual(composition["types"], [dict(type_id=1, cells=5), dict(type_id=2, cells=3)])

    def test_missing_design_does_not_infer_existing_annotation_or_group_fields(self):
        observed = self.observe({})
        self.assertEqual(observed["design_roles"], [])
        self.assertIn("annotation", observed["metadata_fields"])
        design = observed["experimental_design"]
        self.assertEqual(design["groups"], [])
        self.assertIsNone(design["observed_units"])
        self.assertIsNone(design["units_in_multiple_groups"])
        self.assertEqual(observed["cell_composition"], dict(status="unknown",
                                                           annotation=dict(status="undeclared")))

    def test_category_limits_and_partial_design_keep_totals(self):
        observed = self.observe(dict(group_field="unique_label", unit_field="private-missing-field",
                                     cell_type_field="unique_label"), size=20)
        design = observed["experimental_design"]
        self.assertEqual(design["unit"], dict(status="field_not_found"))
        self.assertEqual(design["observed_groups"], 20)
        self.assertEqual(design["omitted_groups"], 4)
        self.assertEqual(len(design["groups"]), 16)
        self.assertIsNone(design["groups"][0]["observed_units"])
        self.assertIsNone(design["batches_with_multiple_groups"])
        composition = observed["cell_composition"]
        self.assertEqual(composition["observed_types"], 20)
        self.assertEqual(len(composition["types"]), 12)
        self.assertEqual(composition["omitted_types"], 8)
        self.assertEqual(composition["omitted_cells"], 8)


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
