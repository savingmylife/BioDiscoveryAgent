import base64
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr
from pathlib import Path
from unittest.mock import PropertyMock, patch

import httpx2 as httpx
import nbformat
from anthropic import Anthropic
from langgraph.checkpoint.sqlite import SqliteSaver
from jupyter_client.kernelspec import KernelSpec, KernelSpecManager
from nbclient import NotebookClient

from biodiscovery.agent import main, run_study
from biodiscovery.memory import Memory
from biodiscovery.v2.isolation import Limits
from biodiscovery.v2.model import ConfiguredModel
from biodiscovery.v2.prompts import prompt
from biodiscovery.v2.runtime import RRuntime, digest, write_json
from biodiscovery.v2.skills import Skills
from v2_tests.test_workflow import Actions, accept, action, incomplete, question, reanalyze


class CliIntegration(unittest.TestCase):
    def setUp(self):
        # CLI wiring tests use empty inputs. The separate isolated test below exercises real initialization.
        init = patch("biodiscovery.v2.runtime.RRuntime.initialize_study", return_value=None)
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

    def test_cli_notifies_user_of_authorized_transfers_at_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dataset = root / "study.rds"
            dataset.touch()
            stderr = io.StringIO()
            driver = Actions([incomplete, accept])

            def configured_model():
                self.assertIn("may be sent to the configured model service", stderr.getvalue())
                self.assertIn("Confirm that the selected data may be sent", stderr.getvalue())
                return driver

            with patch("biodiscovery.agent.ConfiguredModel") as model, redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as error:
                    main([str(dataset), str(root / "unauthorized"), "--research-goal", "Inspect metadata"])
                self.assertEqual(error.exception.code, 2)
                model.assert_not_called()
            self.assertFalse((root / "unauthorized").exists())

            with patch("biodiscovery.agent.ConfiguredModel", side_effect=configured_model), redirect_stderr(stderr):
                status = main([str(dataset), str(root / "run"), "--mode", "trusted",
                               "--research-goal", "Inspect obj@meta.data", "--use-configured-model"])
        self.assertEqual(status, 0)
        self.assertEqual(driver.turns[0][0]["goal"], "Inspect obj@meta.data")

    def test_no_skills_skips_indexing_and_rejects_unoffered_skill_calls(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data = root / "study.rds"
            data.touch()
            base = ["--research-goal", "Assess design", "--use-configured-model", "--literature"]
            enabled = Actions([incomplete, accept])
            disabled = Actions([action("load_skill", name="dataset-profiling"),
                                action("read_skill_resource", name="dataset-profiling", path="SKILL.md", offset=0),
                                incomplete, accept])
            with patch("biodiscovery.agent.ConfiguredModel", return_value=enabled):
                self.assertEqual(main([str(data), str(root / "enabled"), *base]), 0)
            with patch("biodiscovery.agent.ConfiguredModel", return_value=disabled), patch(
                "biodiscovery.agent.Skills"
            ) as skills:
                self.assertEqual(main([str(data), str(root / "disabled"), *base, "--no-skills"]), 0)
                skills.assert_not_called()

            skill_tools = {"load_skill", "read_skill_resource"}
            for context, tools, _ in disabled.turns:
                baseline = enabled.turns[-1 if context["phase"] == "critic" else 0][1]
                expected = json.loads(json.dumps([tool for tool in baseline if tool["name"] not in skill_tools]))
                write_notes, = [tool for tool in expected if tool["name"] == "write_research_notes"]
                notes = write_notes["input_schema"]["properties"]["notes"]
                method = notes["items"]["properties"]["methodology"]["properties"]
                self.assertIn("skill_resources", method)
                del method["skill_resources"]
                self.assertTrue(notes["description"].endswith(" " + prompt("tools.methodology_skill_sources")))
                notes["description"] = notes["description"].removesuffix(" " + prompt("tools.methodology_skill_sources"))
                self.assertEqual(tools, expected)
                self.assertNotIn("skill", json.dumps(tools).lower())
                self.assertFalse({"skill_index", "guides", "recent_guide"} & context.keys())
                self.assertNotIn("skill_resources", context["r_session"])
                self.assertNotIn("skills", context["capabilities"])
                self.assertEqual(context["capabilities"]["agent_tools"], [tool["name"] for tool in tools])
            enabled_index = enabled.turns[0][0]["capabilities"]
            self.assertEqual(enabled_index["skills"]["index"], "skill_index")
            advertised = {service["database"] for service in enabled_index["external_services"]}
            offered = next(tool for tool in enabled.turns[0][1] if tool["name"] == "search_literature")
            self.assertEqual(advertised, set(offered["input_schema"]["properties"]["database"]["enum"]))
            for name in ("enabled", "disabled"):
                run = root / name
                trace = [json.loads(line) for line in (run / "model_turns.jsonl").read_text().splitlines()]
                sent = [event for event in trace if event["kind"] == "driver_context"]
                snapshot_ids = {event["prompt_sha256"] for event in sent}
                self.assertEqual(len(snapshot_ids), 2)  # Research and critic expose different tools.
                self.assertEqual(len(list((run / "prompts").glob("*.json"))), len(snapshot_ids))
                for event in sent:
                    snapshot = json.loads((run / "prompts" / f"{event['prompt_sha256']}.json").read_text())
                    self.assertEqual(snapshot["tools"], event["payload"]["tools"])
                    context_text = snapshot["context_text"]
                    self.assertEqual(context_text["memory_access"], prompt("runtime.memory_access"))
                    self.assertEqual(context_text["r_session"], event["payload"]["context"]["r_session"])
                    self.assertEqual("skill_resources" in context_text["r_session"], name == "enabled")
            for _, _, previous in disabled.turns[1:3]:
                self.assertTrue(previous["result"]["is_error"])
                self.assertIn("Tool was not offered", previous["result"]["content"])
            self.assertFalse(json.loads((root / "disabled" / "workflow.json").read_text())["skills_enabled"])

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
            book = nbformat.read(root / "run" / "research.ipynb", as_version=4)
            nbformat.validate(book)
            self.assertEqual(book.metadata.status, "HUMAN_REQUIRED")
            self.assertIn("This R cell needs human approval", book.metadata.reason)
            self.assertFalse(book.cells)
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
            loaded = json.loads(model.turns[1][2]["result"]["content"])
            self.assertIn(resource, loaded["resources"])
            self.assertEqual(loaded["body"], skills.resource(name, "SKILL.md", limit=8000)["text"])
            self.assertTrue(json.loads(model.turns[2][2]["result"]["content"])["text"])
            self.assertTrue(model.turns[3][2]["result"]["is_error"])
            self.assertEqual(model.turns[3][0]["guides"][name], {"path": "SKILL.md"})
            skill = root / "sample"
            skill.mkdir()
            (skill/"SKILL.md").write_text("---\nname: sample\ndescription: Test guide\n---\nContent")
            (skill/"external").symlink_to(data)
            with self.assertRaises(OSError):
                Skills(root).resource("sample", "external")


class LaunchFailureIntegration(unittest.TestCase):
    def test_failed_start_and_unavailable_isolation_keep_a_valid_notebook(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data = root / "study.rds"
            data.touch()
            model = Actions([])
            for mode, message, expected in (
                ("reviewed", OSError("fixture launch failed"), "FAILED"),
                ("isolated", RuntimeError("fixture isolation unavailable"), "FAILED"),
            ):
                with self.subTest(mode=mode):
                    run = root / mode

                    def fail(*args, **kwargs):
                        book = nbformat.read(run / "research.ipynb", as_version=4)
                        nbformat.validate(book)
                        self.assertEqual(book.metadata.status, "INITIALIZING")
                        self.assertEqual(book.cells, [])
                        raise message

                    with ExitStack() as stack:
                        if mode == "isolated":
                            stack.enter_context(patch(
                                "jupyter_client.manager.KernelManager.kernel_spec", new_callable=PropertyMock,
                                return_value=KernelSpec(argv=["/usr/bin/R"], language="R"),
                            ))
                            stack.enter_context(patch("biodiscovery.v2.runtime.isolated_command", side_effect=fail))
                            launch = stack.enter_context(patch("biodiscovery.v2.runtime.BoundedClient.setup_kernel"))
                        else:
                            stack.enter_context(patch(
                                "biodiscovery.v2.runtime.BoundedClient.create_kernel_manager", side_effect=fail))
                        if mode == "isolated":
                            stack.enter_context(patch("biodiscovery.agent.ConfiguredModel", return_value=model))
                            stderr = io.StringIO()
                            with redirect_stderr(stderr):
                                self.assertEqual(main([str(data), str(run), "--research-goal", "Check startup",
                                                       "--use-configured-model"]), 1)
                            self.assertIn("fixture isolation unavailable", stderr.getvalue())
                            self.assertIn("error_type=StartupError", stderr.getvalue())
                            launch.assert_not_called()
                            report = json.loads((run / "report.json").read_text())
                        else:
                            report = run_study(data, run, "Check startup", {}, model, mode=mode)
                    self.assertEqual(report["status"], expected)
                    book = nbformat.read(run / "research.ipynb", as_version=4)
                    self.assertEqual(book.metadata.status, expected)
                    self.assertEqual(report["executions"], [])
            self.assertEqual(model.turns, [])


def create_seurat_fixture(data, kernel, size=10):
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


class CovidRun08Integration(unittest.TestCase):
    @unittest.skipUnless(os.getenv("BDA_TEST_COVID_RUN08_KERNEL"), "select the local run08-compatible R kernel")
    def test_recorded_first_observation_reaches_next_model_turn(self):
        repo = Path(__file__).resolve().parents[1]
        original = repo / "outputs/covid19_run08"
        code = (original / "executions/003.R").read_text()
        workflow = json.loads((original / "workflow.json").read_text())
        model = Actions([action("execute_r", code=code, purpose="Inspect Seurat metadata schema", files=[]),
                         incomplete, accept])
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"BDA_OUTPUT_CHARS": "6000"}):
            report = run_study(repo / "example/covid19.rds", Path(tmp) / "replay", workflow["goal"],
                               workflow["design"], model, kernel=os.environ["BDA_TEST_COVID_RUN08_KERNEL"],
                               budget=3, mode="isolated",
                               limits=Limits(**workflow["limits"]))
        self.assertEqual(report["status"], "INSUFFICIENT_DATA", report)
        reply = model.turns[1][2]["result"]
        self.assertFalse(reply["is_error"])
        observed = json.loads(reply["content"])["facts"]["output"]
        self.assertIn("[1] 24505 44721", observed)
        self.assertIn('chr "donor_id"', observed)
        self.assertIn("observation_joinid", observed)


    @unittest.skipUnless(os.getenv("BDA_TEST_COVID_RUN08_KERNEL"), "select a local isolated R kernel")
    def test_run09_truncation_recovers_with_run08_data_and_preserves_partial_research(self):
        repo = Path(__file__).resolve().parents[1]
        archived = repo / "outputs"
        run08 = archived / "covid19_run08"
        run09 = archived / "covid19_run09"
        design = json.loads((run08 / "design.json").read_text())
        code = (run08 / "executions/003.R").read_text()
        recorded = [json.loads(line) for line in (run09 / "model_turns.jsonl").read_text().splitlines()]
        truncated = next(e["payload"] for e in recorded if e["kind"] == "response"
                         and e["payload"].get("stop_reason") == "max_tokens")
        load_skill = next(b for e in recorded if e["kind"] == "response" for b in e["payload"]["content"]
                          if b["type"] == "tool_use" and b["name"] == "load_skill")
        requests = []

        def tool(id, name, **args):
            return dict(type="tool_use", id=id, name=name, input=args)

        def r(id, source):
            return tool(id, "execute_r", code=source, purpose="Check session behavior", files=[])

        recovered = "print(saved_cells)"
        steps = [
            [load_skill],
            [r("observe-schema", code)],
            None,
            None,
            [r("ordinary-error", 'saved_cells <- ncol(obj); stop("repair this query")'),
             r("dependent-action", 'stop("dependent action ran")')],
            [tool("invalid-parameter", "execute_r", purpose="Missing code", files=[])],
            [tool("reframe", "set_question", operation="create", question="Can this design support inference?",
                  reason="Check experimental units after observing the metadata schema.", status="investigating",
                  notes=[dict(kind="limitation", text="A schema alone does not establish independent replication.")])],
            [tool("ask-critic", "propose_finish", status="INSUFFICIENT_DATA", outcome="UNRESOLVED",
                  interpretation="The research question remains open.", limitations="Replication is unverified.",
                  evidence=[], request_review=True)],
            [r("recovery", recovered), r("use-state", "print(saved_cells == ncol(obj))")],
        ]

        def serve(request):
            requests.append(json.loads(request.content))
            turn = len(requests)
            if turn == 3:
                response = {**truncated, "content": [b for b in truncated["content"] if b["type"] != "thinking"]}
            elif turn == 4:
                return httpx.Response(503, json={"error": {"type": "overloaded_error", "message": "offline"}})
            else:
                response = dict(id=f"response-{turn}", type="message", role="assistant", model="fixture",
                                stop_reason="tool_use", content=steps[turn - 1],
                                usage=dict(input_tokens=100, output_tokens=50))
            return httpx.Response(200, json=response)

        model = object.__new__(ConfiguredModel)
        model.name = "fixture"
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "BDA_MODEL_OUTPUT_TOKENS": "2400", "BDA_MODEL_MAX_OUTPUT_TOKENS": "6000", "BDA_MODEL_RETRIES": "2",
        }):
            run = Path(tmp) / "run"
            with Anthropic(api_key="fixture", base_url="http://fixture.invalid", max_retries=0,
                           http_client=httpx.Client(transport=httpx.MockTransport(serve))) as model.client:
                report = run_study(repo / "example/covid19.rds", run, "Exercise autonomous exploration", design, model,
                                   mode="isolated", kernel=os.environ["BDA_TEST_COVID_RUN08_KERNEL"],
                                   budget=len(steps), finalization_budget=0, limits=Limits(memory_mb=4096))
            usage = json.loads((run / "usage.json").read_text())
            book = nbformat.read(run / "research.ipynb", as_version=4)
            nbformat.validate(book)
            self.assertEqual(book.metadata.status, "BUDGET_EXHAUSTED")
            scripts = [cell.source for cell in book.cells if cell.cell_type == "code" and cell.metadata.get("origin") == "model"]
            self.assertEqual(scripts, [code, steps[4][0]["input"]["code"], recovered, steps[8][1]["input"]["code"]])
            trace = [json.loads(line) for line in (run / "tool_calls.jsonl").read_text().splitlines()]
        self.assertEqual(report["status"], "BUDGET_EXHAUSTED")
        self.assertEqual(usage["calls"], len(steps))
        self.assertEqual(usage["responses"][2]["output_tokens"], 2400)
        self.assertIsNone(usage["responses"][3])
        self.assertEqual([req["max_tokens"] for req in requests[:5]], [2400, 2400, 2400, 4800, 4800])
        self.assertEqual(len(report["open_questions"]), 1)
        self.assertEqual(len(report["research_notes"]), 1)
        self.assertEqual(len(report["evidence"]), 3)
        self.assertIsNone(report["accepted_proposal"])
        self.assertTrue(report["pending_proposal"]["request_review"])
        self.assertIn("execute_r", [tool["name"] for tool in requests[-1]["tools"]])
        self.assertIn("review", [tool["name"] for tool in requests[-1]["tools"]])
        replies = requests[5]["messages"][-1]["content"]
        self.assertEqual([r["tool_use_id"] for r in replies], ["ordinary-error", "dependent-action"])
        self.assertIn("repair this query", replies[0]["content"])
        self.assertIn("Skipped", replies[1]["content"])
        self.assertIn("Invalid tool parameters", requests[6]["messages"][-1]["content"][0]["content"])
        self.assertIn("44721", trace[-2]["result"]["content"])
        self.assertIn("TRUE", trace[-1]["result"]["content"])


    @unittest.skipUnless(os.getenv("BDA_TEST_COVID_RUN08_KERNEL"), "select a local isolated R kernel")
    def test_run10_slot_access_and_authorized_expression_and_metadata_reach_model(self):
        repo = Path(__file__).resolve().parents[1]
        original = repo / "outputs/covid19_run10"
        manifest = json.loads((original / "workflow.json").read_text())

        class Replay(Actions):
            def turn(self, ctx, tools, last):
                if not self.turns:
                    self.turns.append((ctx, tools, last))
                    return batch, None
                return super().turn(ctx, tools, last)

        follow = (
            'print(obj@meta.data[1:2, "donor_id", drop=FALSE]); '
            'piece <- as.matrix(SeuratObject::LayerData(obj, assay="RNA", layer="counts")[1:2, 1:2]); '
            'print(piece); cat("matrix dimensions:", dim(piece))'
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            checkpoint = tmp / "graph.sqlite"
            shutil.copyfile(original / "graph.sqlite", checkpoint)
            with SqliteSaver.from_conn_string(str(checkpoint)) as saver:
                state = saver.get({"configurable": {"thread_id": manifest["run_id"]}})["channel_values"]
            batch = state["actions"]
            source = next(call["input"]["code"] for call in batch if call["name"] == "execute_r")
            self.assertIn("obj@meta.data", source)
            model = Replay([action("execute_r", code=follow, purpose="Inspect authorised cell and donor data", files=[]),
                            incomplete, accept])
            design = {name: value for name, value in manifest["design"].items() if name != "public_labels"}
            report = run_study(repo / "example/covid19.rds", tmp / "run", "Inspect authorised Seurat data", design, model,
                               mode="isolated", kernel=os.environ["BDA_TEST_COVID_RUN08_KERNEL"], budget=4)
            book = nbformat.read(tmp / "run/research.ipynb", as_version=4)
            nbformat.validate(book)
            sources = [cell.source for cell in book.cells if cell.metadata.get("origin") == "model"]
            self.assertEqual(sources, [source, follow])
        self.assertEqual(report["status"], "INSUFFICIENT_DATA", report)
        reply = model.turns[2][2]["result"]
        self.assertFalse(reply["is_error"])
        text = json.loads(reply["content"])["facts"]["output"]
        self.assertIn("donor_id", text)
        self.assertIn("matrix dimensions: 2 2", text)


@unittest.skipUnless(os.getenv("BDA_TEST_R_KERNEL"), "select a local R kernel with SeuratObject")
class ReviewedLifecycleIntegration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "study.rds"
        self.run = self.root / "run"
        self.kernel = os.environ["BDA_TEST_R_KERNEL"]
        create_seurat_fixture(self.data, self.kernel)
        self.original = digest(self.data)

    def test_observed_value_selects_next_action_and_table_page(self):
        for size, goal in [(6, "Assess coverage"), (10, "Describe observed yield")]:
            data = self.root / f"cells-{size}.rds"
            create_seurat_fixture(data, self.kernel, size)
            def choose(ctx):
                value = int(next(iter(ctx["evidence"].values()))["excerpt"])
                if value < 8:
                    return question(ctx)
                return "read_artifact", dict(evidence_id=next(iter(ctx["evidence"])), name="counts.csv",
                                             offset=0, limit=1, columns=["cells"])
            model = Actions([action("execute_r", purpose=goal, intent="hypothesis_test",
                                    code='write.csv(data.frame(cells=ncol(obj)), "counts.csv", row.names=FALSE); cat(ncol(obj))',
                                    files=["counts.csv"]), choose, incomplete, accept])
            report = run_study(data, self.root / f"run-{size}", goal, {}, model, kernel=self.kernel,
                               mode="reviewed", approve=lambda *args: True)
            self.assertEqual(report["status"], "INSUFFICIENT_DATA")
            previous = model.turns[2][2]
            self.assertEqual(previous["call"]["name"], "set_question" if size < 8 else "read_artifact")
            if size >= 8:
                page = json.loads(previous["result"]["content"])
                self.assertEqual(page["facts"]["rows"], [{"cells": str(size)}])

    def test_artifacts_require_new_or_changed_content_in_the_same_cell(self):
        model = Actions([
            action("execute_r", purpose="Write an aggregate table",
                   code='writeLines(c("value", "10"), "aggregate.csv")', files=["aggregate.csv"]),
            action("execute_r", purpose="Read the prior table",
                   code='stopifnot(length(readLines("aggregate.csv")) == 2L)', files=["aggregate.csv"]),
            action("execute_r", purpose="Rewrite the same bytes",
                   code='writeLines(c("value", "10"), "aggregate.csv")', files=["aggregate.csv"]),
            action("execute_r", purpose="Update the aggregate table",
                   code='writeLines(c("value", "11"), "aggregate.csv")', files=["aggregate.csv"]),
            action("execute_r", purpose="Try a new table",
                   code='writeLines(c("value", "12"), "partial.csv"); png("partial.png"); plot(1:3); '
                        'invisible(dev.off()); stop("fixture error")', files=["partial.csv"]),
            action("execute_r", purpose="Check whether a partial file remains",
                   code='stopifnot(file.exists("partial.csv"))', files=["partial.csv"]),
            incomplete,
            accept,
        ])
        report = run_study(self.data, self.run, "Check file provenance", {}, model, mode="reviewed",
                           approve=lambda *args: True, kernel=self.kernel)
        self.assertEqual(report["status"], "INSUFFICIENT_DATA", report)
        self.assertEqual(len(report["evidence"]), 2)
        for turn in (2, 3, 6):
            result = json.loads(model.turns[turn][2]["result"]["content"])
            self.assertEqual(result["status"], "no_visible_output")
            self.assertIn("unchanged", result["facts"]["file_errors"][0])
            self.assertNotIn("evidence_id", result)
        cells = [cell for cell in report["executions"] if cell["origin"] == "model"]
        for evidence, index, value in zip(report["evidence"].values(), (0, 3), ("10", "11")):
            item, = evidence["files"]
            self.assertEqual((self.run / item["path"]).read_text(), f"value\n{value}\n")
            self.assertEqual(item["execution_id"], cells[index]["execution_id"])
            self.assertEqual(item["cell_id"], cells[index]["cell_id"])
            self.assertEqual(item["sha256"], digest(self.run / item["path"]))
        self.assertFalse(cells[4]["files"])
        partial = {item["name"]: item for item in cells[4]["partial_files"]}
        self.assertTrue(all(item["partial"] for item in partial.values()))
        self.assertEqual((self.run / partial["partial.csv"]["path"]).read_text(), "value\n12\n")
        book = nbformat.read(self.run / "research.ipynb", as_version=4)
        error_cell = next(cell for cell in book.cells if cell.id == cells[4]["cell_id"])
        self.assertTrue(any(out.output_type == "error" for out in error_cell.outputs))
        image, = [out for out in error_cell.outputs
                  if out.get("metadata", {}).get("artifact_id") == partial["partial.png"]["artifact_id"]]
        self.assertTrue(image.metadata.partial)
        self.assertEqual(base64.b64decode(image.data["image/png"]), (self.run / partial["partial.png"]["path"]).read_bytes())

    def test_ggsave_discovers_nested_artifact_without_declaration(self):
        model = Actions([
            action("execute_r", purpose="Plot synthetic values.", code=(
                'dir.create("figures"); p <- ggplot2::ggplot(data.frame(x=1:3, y=1:3), ggplot2::aes(x, y)) + '
                'ggplot2::geom_point(); ggplot2::ggsave("figures/fixture.png", p, width=3, height=3, dpi=72)')),
            action("read_artifact", evidence_id="E01", name="A01"),
            action("execute_r", purpose="Preserve unchanged bytes.", code=(
                'path <- "figures/fixture.png"; same <- readBin(path, "raw", n=file.size(path)); '
                'writeBin(same, path); invisible(NULL)')),
            action("read_memory"),
            incomplete, accept,
        ])
        report = run_study(self.data, self.run, "Check automatic artifact discovery", {}, model, mode="reviewed",
                           approve=lambda *_: True, kernel=self.kernel, no_skills=True)
        self.assertEqual(report["status"], "INSUFFICIENT_DATA", report["reason"])
        evidence, = report["evidence"].values()
        artifact, = evidence["files"]
        self.assertEqual(artifact["name"], "figures/fixture.png")
        self.assertEqual(artifact["execution_id"], evidence["execution_id"])
        self.assertEqual(digest(self.run / artifact["path"]), artifact["sha256"])
        page = model.turns[2][2]["result"]["content"]
        self.assertEqual(page[1]["type"], "image")
        self.assertEqual(json.loads(model.turns[4][2]["result"]["content"])["records"], [])
        book = nbformat.read(self.run / "research.ipynb", as_version=4)
        image_cell = next(cell for cell in book.cells if cell.id == artifact["cell_id"])
        image, = [out for out in image_cell.outputs if out.get("metadata", {}).get("artifact_id") == artifact["artifact_id"]]
        self.assertEqual(base64.b64decode(image.data["image/png"]), (self.run / artifact["path"]).read_bytes())
        self.assertFalse(any(cell.cell_type == "markdown" for cell in book.cells))

    def test_critic_recovers_earlier_results_and_versioned_notes_then_reanalyzes(self):
        refs = {}

        def record_notes(ctx):
            refs["question"] = next(iter(ctx["questions"]))
            refs["first"] = next(iter(ctx["evidence"]))
            return "set_question", dict(
                operation="update", question_id=refs["question"], question="How does the fixture count change?",
                reason="The first count is available.", status="investigating",
                notes=[dict(kind="hypothesis", text="Counts may stay equal.", question_id=refs["question"]),
                       dict(kind="finding", text="The initial cell count was ten.",
                            question_id=refs["question"], evidence_ids=[refs["first"]])])

        def revise_notes(ctx):
            refs["hypothesis"] = next(item["record_id"] for item in ctx["research_notes"]
                                      if item["kind"] == "hypothesis")
            refs["second"] = next(key for key, item in ctx["evidence"].items()
                                  if key != refs["first"] and not item.get("partial_result"))
            return "set_question", dict(
                operation="update", question_id=refs["question"], question="Which value should the report cite?",
                reason="The comparison needs review.", status="unresolved",
                notes=[dict(kind="hypothesis", note_id=refs["hypothesis"], status="abandoned",
                            text="The equality hypothesis was withdrawn.", reason="The fixture incremented.",
                            question_id=refs["question"], evidence_ids=[refs["first"], refs["second"]]),
                       dict(kind="counterevidence", text="The derived count was one higher.",
                            question_id=refs["question"], evidence_ids=[refs["first"], refs["second"]])])

        def proposal(ctx):
            return "propose_finish", dict(request_review=True, status="COMPLETED", outcome="DESCRIPTIVE",
                                          interpretation="The fixture counts differed.", limitations="Synthetic count only.",
                                          evidence=[key for key, item in ctx["evidence"].items()
                                                    if not item.get("partial_result")])

        class Reader(Actions):
            def turn(self, ctx, tools, last):
                if len(self.turns) == 11:
                    overview = json.loads(last["result"]["content"])["records"][0]
                    refs["artifact"] = overview["artifacts"][0]["artifact_id"]
                return super().turn(ctx, tools, last)

        model = Reader([
            question,
            lambda ctx: ("execute_r", dict(
                purpose="Observe the initial count", question_id=next(iter(ctx["questions"])),
                code='initial <- ncol(obj); write.csv(data.frame(cells=initial), "initial.csv", row.names=FALSE); cat(initial)',
                files=["initial.csv"])),
            record_notes,
            action("execute_r", purpose="Update the fixture count",
                   code='derived <- initial + 1L; cat("partial update"); stop("fixture error")', files=[]),
            lambda ctx: ("read_execution_output", dict(execution_id=ctx["history"][-1]["execution_id"], offset=0)),
            action("execute_r", purpose="Check the retained variable",
                   code='write.csv(data.frame(cells=derived), "derived.csv", row.names=FALSE); cat(derived)',
                   files=["derived.csv"]),
            revise_notes,
            proposal,
            lambda ctx: ("read_memory", dict(record_id=refs["hypothesis"], limit=1)),
            lambda ctx: ("read_memory", dict(record_id=refs["hypothesis"], limit=1, offset=1)),
            lambda ctx: ("read_memory", dict(record_id=refs["first"], question_id=refs["question"],
                                             kind="evidence", query="initial count")),
            lambda ctx: ("read_artifact", dict(evidence_id=refs["first"], name=refs["artifact"], offset=0,
                                               limit=1, columns=["cells"])),
            reanalyze,
            action("execute_r", purpose="Check the increment with another calculation", code="cat(derived - initial)", files=[]),
            proposal,
            accept,
        ])
        report = run_study(self.data, self.run, "Track fixture counts", {}, model, mode="reviewed",
                           approve=lambda *args: True, kernel=self.kernel, budget=16)
        self.assertEqual(report["status"], "COMPLETED", report)
        self.assertEqual(len(report["evidence"]), 4)
        self.assertEqual(set(report["accepted_proposal"]["evidence"]),
                         {key for key, item in report["evidence"].items() if not item.get("partial_result")})
        self.assertEqual(model.turns[13][0]["phase"], "research")
        self.assertIn("review", [tool["name"] for tool in model.turns[-1][1]])
        self.assertIn("execute_r", [tool["name"] for tool in model.turns[-1][1]])

        def reply(turn):
            return json.loads(model.turns[turn][2]["result"]["content"])

        self.assertIn("fixture error", reply(5)["text"])
        self.assertEqual(reply(5)["status"], "code_error")
        self.assertTrue(reply(5)["partial_result"])
        latest, = reply(9)["records"]
        original, = reply(10)["records"]
        self.assertEqual(reply(9)["next_offset"], 1)
        self.assertIsNone(reply(10)["next_offset"])
        self.assertEqual((latest["version"], latest["status"]), (2, "abandoned"))
        self.assertEqual((original["version"], original["support"]), (1, "uncited"))
        self.assertEqual(reply(12)["facts"]["rows"], [{"cells": "10"}])
        self.assertEqual(reply(12)["artifact_id"], refs["artifact"])
        self.assertEqual(reply(11)["records"][0]["excerpt"], "10")
        self.assertEqual(report["evidence"][refs["second"]]["facts"]["output"], "11")
        notes = model.turns[13][0]["research_notes"]
        self.assertIn("counterevidence", {item["kind"] for item in notes})
        self.assertNotIn("hypothesis", {item["kind"] for item in notes})

        manifest = json.loads((self.run / "workflow.json").read_text())
        memory = Memory(self.run / "memory.sqlite", manifest["sha256"], manifest["run_id"])
        self.addCleanup(memory.db.close)
        cells = {cell.id: cell for cell in nbformat.read(self.run / "research.ipynb", as_version=4).cells}
        for key, evidence in report["evidence"].items():
            execution_id = evidence["execution_id"]
            self.assertEqual(memory.read_memory(execution_id)["content"]["evidence_id"], key)
            self.assertEqual(cells[evidence["cell_id"]].metadata.evidence_id, key)
            self.assertEqual((self.run / evidence["script"]).read_text(), cells[evidence["cell_id"]].source)
        self.assertEqual(original["source"]["database"], "memory.sqlite")
        self.assertEqual(latest["source"]["database"], "memory.sqlite")
        self.assertFalse(any(cell.metadata.get("kind") == "model_research_note" for cell in cells.values()))
        failed = memory.read_memory(reply(5)["execution_id"])
        self.assertEqual(failed["status"], "code_error")
        self.assertEqual(failed["content"]["evidence_id"], reply(5)["evidence_id"])
        self.assertEqual(cells[failed["content"]["cell_id"]].metadata.status, "code_error")

    def test_r_load_error_finalizes_before_contacting_the_model(self):
        invalid = self.root / "invalid.rds"
        invalid.write_text("not an RDS")
        model = Actions([])
        report = run_study(invalid, self.run, "Check initialization", {}, model,
                           kernel=self.kernel, mode="reviewed")
        self.assertEqual(model.turns, [])
        self.assertEqual(report["status"], "FAILED")
        self.assertIn("CellExecutionError", report["reason"])
        notebook = nbformat.read(self.run / "research.ipynb", as_version=4)
        nbformat.validate(notebook)
        cells = [cell for cell in notebook.cells if cell.cell_type == "code"]
        self.assertEqual([cell.metadata.status for cell in cells], ["completed", "code_error"])
        self.assertEqual(cells[-1].outputs[-1].output_type, "error")
        self.assertEqual(notebook.metadata.status, "FAILED")

    def test_notebook_narrative_is_written_as_research_happens(self):
        def read_book():
            return nbformat.read(self.run / "research.ipynb", as_version=4)

        opening = "# Sample assignments in a synthetic study\n\n## Is a sample-level comparison feasible?\n\n" \
                  "Check which cells have sample assignments before attempting a group comparison."
        change = ("## Coverage among assigned cells\n\n"
                  "One cell was unassigned and the complete-case check failed. Describe the assigned subset.")
        conclusion = ("## What the coverage check establishes\n\n"
                      "Five samples are represented in the assigned subset. Group comparability remains open "
                      "because sample coverage and replication by group still need to be checked.")
        inspection = 'sample_ids <- obj[[design$unit_field]][, 1]; cat("Missing sample IDs:", sum(is.na(sample_ids)))'
        check = 'cat("Assigned cells:", sum(!is.na(sample_ids))); stopifnot(!anyNA(sample_ids))'
        repair = (
            'assigned <- sample_ids[!is.na(sample_ids)]; cat("Observed samples:", length(unique(assigned))); '
            'write.csv(as.data.frame(table(assigned)), "sample-coverage.csv", row.names=FALSE); '
            'barplot(table(assigned), ylab="Assigned cells")'
        )

        def first_batch(ctx):
            self.assertEqual([cell.cell_type for cell in read_book().cells], ["code", "code"])
            return [
                ("write_markdown", dict(markdown=opening)),
                ("execute_r", dict(purpose="Inspect sample coverage.", code=inspection, files=[])),
                ("execute_r", dict(purpose="Check the complete-case requirement.", code=check, files=[])),
            ]

        def inspect_notebook(ctx):
            self.assertEqual(len(ctx["evidence"]), 2)
            return "read_notebook", dict(offset=2, limit=2)

        def read_title(ctx):
            cells = model.reply()["cells"]
            self.assertEqual(cells[0]["kind"], "model_markdown")
            self.assertEqual(cells[1]["status"], "completed")
            self.assertNotIn("outputs", cells[1])
            self.assertEqual(model.reply()["next_offset"], 4)
            return "read_notebook", dict(cell_id=cells[0]["cell_id"], offset=2, limit=24)

        def change_direction(ctx):
            result = model.reply()
            self.assertEqual(result["cell"]["source"], opening[2:26])
            self.assertEqual(result["next_offset"], 26)
            book = read_book()
            self.assertEqual(book.cells[2].source, opening)
            error = [c for c in book.cells if c.cell_type == "code"][-1]
            self.assertEqual(error.metadata.status, "code_error")
            self.assertTrue(any(output.output_type == "error" for output in error.outputs))
            partial, = [key for key, item in ctx["evidence"].items() if item.get("partial_result")]
            coverage, = [key for key, item in ctx["evidence"].items() if not item.get("partial_result")]
            self.assertIn("Missing sample IDs: 1", ctx["evidence"][coverage]["excerpt"])
            self.assertIn("Assigned cells: 9", ctx["evidence"][partial]["excerpt"])
            self.assertTrue(error.metadata.partial_result)
            self.assertEqual(error.metadata.evidence_id, partial)
            return [
                ("write_research_notes", dict(notes=[dict(kind="limitation", evidence_ids=[coverage],
                                                         text="Sample assignment is incomplete.")])),
                ("write_markdown", dict(markdown=change, evidence_ids=[coverage, partial])),
                ("execute_r", dict(purpose="Describe observed samples in the assigned subset.",
                                   code=repair, files=["sample-coverage.csv"])),
            ]

        def conclude(ctx):
            self.assertNotIn("Invalid evidence citation", "\n".join(
                cell.source for cell in read_book().cells if cell.cell_type == "markdown"
            ))
            subset, = [key for key, item in ctx["evidence"].items() if "Observed samples:" in item["excerpt"]]
            self.assertIn("Observed samples: 5", ctx["evidence"][subset]["excerpt"])
            return [
                ("write_markdown", dict(markdown=conclusion, evidence_ids=[subset])),
                ("propose_finish", dict(status="PARTIAL", outcome="DESCRIPTIVE", evidence=[subset],
                    interpretation="Describe the five observed samples in the assigned subset.",
                    limitations="Assignment and replication by group require separate checks.")),
            ]

        class NotebookActions(Actions):
            def turn(self, ctx, tools, last):
                self.turns.append((ctx, tools, last))
                actions = next(self.actions)(ctx)
                if isinstance(actions, tuple):
                    actions = [actions]
                return [dict(type="tool_use", id=f"call-{len(self.turns)}-{i}", name=name, input=args)
                        for i, (name, args) in enumerate(actions)], None

            def reply(self):
                last = self.turns[-1][2]
                if isinstance(last, list):
                    last, = last
                return json.loads(last["result"]["content"])

        model = NotebookActions([
            first_batch, inspect_notebook, read_title, change_direction,
            action("write_markdown", markdown="Invalid evidence citation", evidence_ids=["foreign"]),
            conclude,
        ])
        live = []

        def approve(code, purpose, files):
            live.append(read_book())
            return True

        report = run_study(self.data, self.run, "Assess readiness for a sample-level comparison", {"unit_field": "sample"},
                           model, kernel=self.kernel, mode="reviewed", no_skills=True, approve=approve,
                           background="Synthetic Seurat fixture with sample assignments and missing metadata.")
        self.assertEqual(report["status"], "PARTIAL", report["reason"])
        self.assertEqual(len(model.turns), 6)
        self.assertEqual(live[0].cells[-1].source, opening)
        self.assertEqual(live[2].cells[-1].metadata.kind, "model_markdown")
        self.assertIn("complete-case check failed", live[2].cells[-1].source)
        book = read_book()
        nbformat.validate(book)
        analyses = [cell for cell in book.cells if cell.metadata.get("origin") == "model"]
        self.assertEqual([cell.source for cell in analyses], [inspection, check, repair])
        self.assertEqual([cell.metadata.execution_number for cell in analyses], [3, 4, 5])
        for cell in analyses:
            self.assertEqual((self.run / cell.metadata.script).read_text(), cell.source)
        author_cells = [cell for cell in book.cells if cell.cell_type == "markdown"]
        self.assertEqual(len(author_cells), 3)
        self.assertTrue(all(cell.metadata.kind == "model_markdown" for cell in author_cells))
        self.assertEqual([cell.source for cell in author_cells], [opening, change, conclusion])
        self.assertLess(book.cells.index(analyses[1]), book.cells.index(author_cells[1]))
        self.assertLess(book.cells.index(author_cells[1]), book.cells.index(analyses[2]))
        self.assertLess(book.cells.index(analyses[2]), book.cells.index(author_cells[2]))
        self.assertEqual(author_cells[1].metadata.evidence_ids,
                         [analyses[0].metadata.evidence_id, analyses[1].metadata.evidence_id])
        self.assertIn("## What the coverage check establishes", author_cells[-1].source)
        self.assertEqual(book.metadata.scientific_review, "unreviewed")
        self.assertTrue(any(item["name"] == "sample-coverage.csv" for item in analyses[-1].metadata.files))
        self.assertTrue(any("image/png" in out.get("data", {}) for out in analyses[-1].outputs))
        self.assertNotIn("Sample assignment is incomplete.", "\n".join(cell.source for cell in book.cells))
        self.assertEqual(len(report["research_notes"]), 1)
        self.assertEqual(digest(self.data), self.original)

        replay = self.root / "narrative-replay"
        replay.mkdir()
        replay_book = read_book()
        env = dict(PATH="/usr/bin:/bin", HOME=str(replay), LANG="C.UTF-8",
                   BDA_DATASET=str(self.data), BDA_DESIGN=str(self.run / "design.json"))
        original = digest(self.run / "research.ipynb")
        NotebookClient(replay_book, kernel_name=self.kernel, timeout=30, allow_errors=True).execute(
            cwd=str(replay), env=env,
        )
        replay_cells = {cell.id: cell for cell in replay_book.cells}
        self.assertTrue(any(out.output_type == "error" for out in replay_cells[analyses[1].id].outputs))
        self.assertIn("Observed samples: 5", replay_cells[analyses[2].id].outputs[0].text)
        self.assertEqual(digest(self.run / "research.ipynb"), original)
        nbformat.write(replay_book, replay / "replay.ipynb")

    def test_offline_sdk_first_action_and_notebook_replay_in_a_new_directory(self):
        design = dict(unit_field="sample", group_field="arm", reference="private-ref",
                      target="private-tgt", paired=True,
                      sampling=dict(days=[0, 14], records=[dict(id="private-unit-z", tissue="lung")]))
        requests = []
        codes = [
            'baseline <- ncol(obj); stopifnot(design$sampling$days[[2]] == 14, '
            'nzchar(design$sampling$records[[1]]$id))',
            'cat("cell count change:", ncol(obj) - baseline); '
            'png("comparison.PNG"); barplot(c(2, 5)); invisible(dev.off()); plot(1:3)',
        ]
        steps = iter([
            action("execute_r", purpose="Get the object size", code=codes[0], files=[]),
            action("execute_r", purpose="Recheck the object size", code=codes[1], files=["comparison.PNG"]),
            lambda ctx: ("read_artifact", dict(evidence_id=next(iter(ctx["evidence"])),
                                               name="comparison.PNG", offset=0, limit=1, columns=[])),
            lambda ctx: ("read_execution_output", dict(
                execution_id=next(iter(ctx["evidence"].values()))["execution_id"], offset=0, format="notebook_json")),
            lambda ctx: ("propose_finish", dict(request_review=True, status="COMPLETED", outcome="DESCRIPTIVE",
                                               interpretation="The cell count stayed stable.",
                                               limitations="Synthetic fixture.", evidence=list(ctx["evidence"]))),
            accept,
        ])

        def respond(request):
            payload = json.loads(request.content)
            requests.append(payload)
            if len(requests) == 1:
                pending = nbformat.read(self.run / "research.ipynb", as_version=4)
                code = [cell for cell in pending.cells if cell.cell_type == "code"]
                self.assertEqual([cell.metadata.origin for cell in code], ["initialization", "initialization"])
                self.assertTrue(all(cell.metadata.status == "completed" for cell in code))
            context = json.loads(payload["messages"][0]["content"])
            name, arguments = next(steps)(context)
            blocks = [dict(type="tool_use", id=f"tool{len(requests)}", name=name, input=arguments)]
            if len(requests) == 1:
                blocks = [dict(type="text", text="Use the observed object size as a baseline."),
                          *blocks, dict(type="text", text="This describes the fixture only.")]
            return httpx.Response(200, json=dict(
                id="msg", type="message", role="assistant", model="fixture", stop_reason="tool_use",
                content=blocks,
                usage=dict(input_tokens=12, output_tokens=7)))

        model = object.__new__(ConfiguredModel)
        model.name = "fixture"
        model.client = Anthropic(api_key="fixture", base_url="http://fixture.invalid",
                                 http_client=httpx.Client(transport=httpx.MockTransport(respond)), max_retries=0)
        self.addCleanup(model.client.close)
        with patch("biodiscovery.agent.approve_cell", return_value=True) as approve:
            config = self.root / "research.json"
            write_json(config, dict(goal="Check object stability", background="Synthetic cells",
                                    constraints="Use aggregate values", design=design))
            with patch("biodiscovery.agent.ConfiguredModel", return_value=model):
                exit_code = main([str(self.data), str(self.run), "--research", str(config), "--kernel", self.kernel,
                                  "--mode", "reviewed", "--use-configured-model", "--no-skills"])
        self.assertEqual(exit_code, 0, (self.run / "report.json").read_text())
        self.assertEqual([call.args[0] for call in approve.call_args_list], codes)
        second_context = json.loads(requests[1]["messages"][0]["content"])
        assignment_reply = requests[1]["messages"][-1]["content"][0]
        assignment = json.loads(assignment_reply["content"])
        self.assertEqual(assignment["status"], "no_visible_output")
        self.assertFalse(assignment_reply["is_error"])
        self.assertEqual(second_context["history"], [])
        self.assertEqual(second_context["evidence"], {})
        first = requests[0]
        first_context = json.loads(first["messages"][0]["content"])
        self.assertNotIn("initial_observation", first_context)
        self.assertNotIn("private-", json.dumps(first_context))
        self.assertNotIn("private-", json.dumps(requests))
        self.assertEqual(first_context["goal"], "Check object stability")
        self.assertEqual(first_context["background"], "Synthetic cells")
        self.assertEqual(first_context["constraints"], "Use aggregate values")
        self.assertEqual(first_context["questions"], {})
        self.assertTrue(first["system"].startswith("# Identity and Objective\n\nYou are BioDiscoveryAgent"))
        self.assertIn("\n- Investigate the actual data before drawing conclusions.", first["system"])
        self.assertIn("# Autonomy and Completion", first["system"])
        core = prompt("system.research", preserve_layout=True, untrusted="data")
        self.assertEqual(first["system"], core + "\n\n# Research Notebook\n\n"
                         + prompt("notebook.guidance", preserve_layout=True))
        for payload in requests[:-1]:
            self.assertEqual(payload["system"], first["system"])
        self.assertEqual(requests[-1]["system"], prompt("system.critic", untrusted="data"))
        self.assertIn("During review inspect supporting records", requests[-1]["system"])
        for payload in requests:
            context = json.loads(payload["messages"][0]["content"])
            self.assertNotIn("skill", payload["system"].lower())
            self.assertNotIn("skill", json.dumps(payload["tools"]).lower())
            self.assertFalse({"skill_index", "guides", "recent_guide"} & context.keys())
            self.assertNotIn("skill", json.dumps(context["r_session"]).lower())
        self.assertEqual(first_context["runtime"]["mode"], "reviewed")
        self.assertIn("obj", first_context["r_session"])
        self.assertIn("design", first_context["r_session"])
        self.assertIn("execute_r", [tool["name"] for tool in first["tools"]])
        self.assertEqual(json.loads((self.run / "design.json").read_text()), design)
        self.assertEqual(digest(self.data), self.original)

        path = self.run / "research.ipynb"
        original_notebook = digest(path)
        notebook = nbformat.read(path, as_version=4)
        nbformat.validate(notebook)
        cells = [cell for cell in notebook.cells if cell.cell_type == "code"]
        self.assertEqual([cell.metadata.origin for cell in cells], ["initialization"] * 2 + ["model"] * 2)
        self.assertEqual([cell.source for cell in cells[2:]], codes)
        self.assertEqual([cell.metadata.execution_number for cell in cells], [1, 2, 3, 4])
        for prior, cell in zip(cells, cells[1:]):
            self.assertEqual(cell.metadata.previous_execution_id, prior.metadata.execution_id)
        for cell in cells:
            script = self.run / cell.metadata.script
            self.assertEqual(script.read_text(), cell.source)
            self.assertEqual(digest(script), cell.metadata.script_sha256)
        self.assertEqual(notebook.metadata.status, "COMPLETED")
        self.assertEqual(notebook.metadata.scientific_review, "accepted")
        self.assertEqual(notebook.cells, cells)
        response_blocks = requests[1]["messages"][-2]["content"]
        self.assertEqual([block["type"] for block in response_blocks], ["text", "tool_use", "text"])
        self.assertEqual([block["text"] for block in response_blocks if block["type"] == "text"],
                         ["Use the observed object size as a baseline.", "This describes the fixture only."])
        report = json.loads((self.run / "report.json").read_text())
        self.assertEqual(report["accepted_proposal"]["interpretation"], "The cell count stayed stable.")
        key, = report["evidence"]
        self.assertEqual(cells[-1].metadata.evidence_id, key)
        rec = report["evidence"][key]
        self.assertEqual(rec["execution_id"], cells[-1].metadata.execution_id)
        self.assertEqual(rec["cell_id"], cells[-1].id)
        self.assertEqual(rec["files"][0]["execution_id"], rec["execution_id"])
        inline, named = rec["files"]
        notebook_png = next(out.data["image/png"] for out in cells[-1].outputs if "image/png" in out.get("data", {}))
        self.assertEqual(base64.b64decode(notebook_png), (self.run / inline["path"]).read_bytes())
        for index, (request, item) in enumerate(((requests[2], inline), (requests[3], named)), 1):
            assistant, results = request["messages"][-2:]
            result, = results["content"]
            self.assertEqual(result["tool_use_id"], assistant["content"][0]["id"])
            text, image = result["content"]
            self.assertEqual(image["type"], "image")
            self.assertEqual(image["source"]["type"], "base64")
            self.assertEqual(image["source"]["media_type"], "image/png")
            raw = base64.b64decode(image["source"]["data"], validate=True)
            self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(raw, (self.run / item["path"]).read_bytes())
            metadata = json.loads(text["text"])
            returned = metadata.get("attached_image", metadata)
            self.assertEqual(returned["artifact_id"], f"A{index:02d}")
        archived, = [out for out in cells[-1].outputs if out.get("metadata", {}).get("artifact_id") == named["artifact_id"]]
        self.assertEqual(base64.b64decode(archived.data["image/png"]), (self.run / named["path"]).read_bytes())
        blocked_mime = requests[4]["messages"][-1]["content"][0]
        self.assertTrue(blocked_mime["is_error"])
        self.assertIn("Raw notebook MIME is local", blocked_mime["content"])

        replay = self.root / "replay"
        replay.mkdir()
        replay_input = replay / "same-input.rds"
        replay_input.write_bytes(self.data.read_bytes())
        self.assertEqual(digest(replay_input), self.original)
        replay_book = nbformat.read(path, as_version=4)
        env = dict(PATH="/usr/bin:/bin", HOME=str(replay), LANG="C.UTF-8",
                   BDA_DATASET=str(replay_input), BDA_DESIGN=str(self.run / "design.json"))
        NotebookClient(replay_book, kernel_name=self.kernel, timeout=30).execute(cwd=str(replay), env=env)
        nbformat.write(replay_book, replay / "replay.ipynb")
        replay_cell = next(cell for cell in replay_book.cells if cell.id == cells[-1].id)
        self.assertIn("cell count change: 0", replay_cell.outputs[0]["text"])
        self.assertTrue(any("image/png" in out.get("data", {}) for out in replay_cell.outputs))
        self.assertEqual(digest(path), original_notebook)

    def test_sdk_receives_authorized_labels_and_individual_records_without_allowlist(self):
        labels = ["COVID-19", "Lung", "CXCL10", "CD4 T cell", "Healthy Control", "Treatment"]
        design = dict(disease=labels[0], tissue=labels[1], marker=labels[2], cell_type=labels[3],
                      reference=labels[4], target=labels[5])
        code = ('labels <- unlist(design[c("disease","tissue","marker","cell_type","reference","target")]); '
                'cat(labels); write.csv(data.frame(donor_id=paste0("donor", seq_along(labels)), label=labels), "labels.csv", row.names=FALSE)')
        steps = iter([
            action("execute_r", purpose="Read aggregate labels", code=code, files=["labels.csv"]),
            lambda ctx: ("read_artifact", dict(evidence_id=next(iter(ctx["evidence"])), name="labels.csv",
                                               offset=0, limit=6, columns=["donor_id", "label"])),
            incomplete, accept,
        ])
        requests = []

        def respond(request):
            payload = json.loads(request.content)
            requests.append(payload)
            ctx = json.loads(payload["messages"][0]["content"])
            name, args = next(steps)(ctx)
            return httpx.Response(200, json=dict(
                id="msg", type="message", role="assistant", model="fixture", stop_reason="tool_use",
                content=[dict(type="tool_use", id=f"tool{len(requests)}", name=name, input=args)],
                usage=dict(input_tokens=12, output_tokens=7)))

        model = object.__new__(ConfiguredModel)
        model.name = "fixture"
        with Anthropic(api_key="fixture", base_url="http://fixture.invalid", max_retries=0,
                       http_client=httpx.Client(transport=httpx.MockTransport(respond))) as model.client:
            report = run_study(self.data, self.run, "Check authorised aggregate labels", design, model,
                               mode="reviewed", approve=lambda *args: True, kernel=self.kernel, budget=4,
                               finalization_budget=0)
        self.assertEqual(report["status"], "INSUFFICIENT_DATA", report)
        self.assertEqual(len(requests), 4)
        first_context = requests[0]["messages"][0]["content"]
        for label in labels:
            self.assertNotIn(label, first_context)
        r_text = json.loads(requests[1]["messages"][-1]["content"][0]["content"])["facts"]["output"]
        page = json.loads(requests[2]["messages"][-1]["content"][0]["content"])["facts"]
        self.assertTrue(all(label in r_text for label in labels))
        self.assertEqual([row["label"] for row in page["rows"]], labels)
        self.assertEqual(page["rows"][0]["donor_id"], "donor1")

    def test_configured_credential_is_excluded_from_sdk_payload_and_tool_execution(self):
        secret = "fixture-account-secret"
        requests = []
        steps = iter([
            action("execute_r", purpose="Inspect the clean kernel environment", files=[],
                   code='stopifnot(Sys.getenv("ANTHROPIC_API_KEY") == ""); cat(paste0("fixture-account-", "secret"))'),
            action("execute_r", purpose="Exercise the credential guard", files=[], code=f'cat("{secret}")'),
            incomplete, accept,
        ])

        def respond(request):
            payload = json.loads(request.content)
            requests.append(payload)
            ctx = json.loads(payload["messages"][0]["content"])
            name, args = next(steps)(ctx)
            return httpx.Response(200, json=dict(id="msg", type="message", role="assistant", model="fixture",
                stop_reason="tool_use",
                content=[dict(type="tool_use", id=f"tool{len(requests)}", name=name, input=args)],
                usage=dict(input_tokens=12, output_tokens=7)))

        model = object.__new__(ConfiguredModel)
        model.name = "fixture"
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": secret}), Anthropic(
            api_key="fixture", base_url="http://fixture.invalid", max_retries=0,
            http_client=httpx.Client(transport=httpx.MockTransport(respond)),
        ) as model.client:
            report = run_study(self.data, self.run, "Inspect obj@meta.data", {}, model, mode="reviewed",
                               approve=lambda *args: True, kernel=self.kernel, budget=4, finalization_budget=0)
        self.assertEqual(report["status"], "INSUFFICIENT_DATA", report)
        self.assertNotIn(secret, json.dumps(requests))
        self.assertNotIn(secret, (self.run / "model_turns.jsonl").read_text())
        self.assertNotIn(secret, (self.run / "tool_calls.jsonl").read_text())
        self.assertIn("[redacted]", requests[1]["messages"][-1]["content"][0]["content"])
        self.assertIn("Remove the configured API credential", requests[2]["messages"][-1]["content"][0]["content"])
        self.assertEqual(len([cell for cell in report["executions"] if cell["origin"] == "model"]), 1)

    def test_matrix_output_pages_and_same_session_query(self):
        model = Actions([
            action("execute_r", code="m <- matrix(1:6, nrow=2); print(m)", purpose="View values", files=[]),
            lambda ctx: ("read_execution_output", dict(
                execution_id=ctx["history"][-1]["execution_id"], offset=0, limit=16)),
            action("execute_r", code="print(dim(m))", purpose="View shape", files=[]),
            incomplete, accept,
        ])
        report = run_study(self.data, self.run, "Check authorized matrix output", {}, model, mode="reviewed",
                           approve=lambda *args: True, kernel=self.kernel, budget=5)
        self.assertEqual(report["status"], "INSUFFICIENT_DATA", report)
        reply = model.turns[1][2]["result"]
        self.assertFalse(reply["is_error"])
        self.assertIn("[,1]", reply["content"])
        page = json.loads(model.turns[2][2]["result"]["content"])
        self.assertEqual(len(page["text"]), 16)
        self.assertEqual(page["next_offset"], 16)
        self.assertIn("[1] 2 3", model.turns[3][2]["result"]["content"])
        self.assertEqual(len(report["evidence"]), 2)

    def test_repeated_r_errors_keep_kernel_and_bound_diagnosis(self):
        def diagnose(ctx):
            recovery = ctx["execution_recovery"]
            self.assertTrue(recovery["repeated"])
            self.assertEqual(recovery["consecutive"], 2)
            self.assertEqual(len({item["execution_id"] for item in recovery["failures"]}), 2)
            error, independent, skipped = model.turns[2][2]
            self.assertTrue(error["result"]["is_error"])
            self.assertFalse(independent["result"]["is_error"])
            self.assertIn("R state are uncertain", skipped["result"]["content"])
            return "execute_r", dict(code='cat(retained); writeLines("fixture", "result.txt")',
                                     purpose="Check retained state.", files=["result.txt"], question_id="Q01")

        def read_alias(ctx):
            self.assertEqual(ctx["execution_recovery"]["status"], "diagnosing")
            evidence = next(item for item in ctx["evidence"].values() if item.get("artifacts"))
            return "read_artifact", dict(evidence_id=evidence["evidence_ref"],
                                         name=evidence["artifacts"][0]["artifact_ref"])

        def finish_with_alias(ctx):
            reply = json.loads(model.turns[-1][2]["result"]["content"])
            self.assertEqual(reply["facts"]["text"].strip(), "fixture")
            evidence = next(item for item in ctx["evidence"].values() if item.get("artifacts"))
            self.assertIn("17", evidence["excerpt"])
            return "propose_finish", dict(status="COMPLETED", outcome="DESCRIPTIVE", evidence=[evidence["evidence_ref"]],
                                           interpretation="The assignment survived the R errors.",
                                           limitations="Synthetic fixture.")

        def failed_execution():
            return action("execute_r", code='retained <- 17; stop("repeatable fixture failure")',
                          purpose="Preserve a value before failing.")

        def run(output, driver):
            return run_study(self.data, output, "Check error recovery", {}, driver, budget=12, no_skills=True,
                             kernel=self.kernel, mode="reviewed", approve=lambda *_: True)

        class RecoveryActions(Actions):
            def turn(self, ctx, tools, last):
                call, usage = super().turn(ctx, tools, last)
                if len(self.turns) == 2:
                    return [call, dict(type="tool_use", id="inspect-error-notebook", name="read_notebook",
                                       input=dict(independent=True)),
                            dict(type="tool_use", id="skip-r", name="execute_r",
                                 input=dict(code="retained <- 999", purpose="Check independent execution.",
                                            independent=True))], usage
                return call, usage

        model = RecoveryActions([question, failed_execution(), failed_execution(), diagnose, read_alias, finish_with_alias])
        report = run(self.run, model)
        self.assertEqual(report["status"], "COMPLETED", report["reason"])
        book = nbformat.read(self.run / "research.ipynb", as_version=4)
        self.assertEqual(book.metadata.scientific_review, "unreviewed")
        self.assertEqual(book.metadata.proposals[report["proposal_id"]].evidence_ids,
                         report["unreviewed_proposal"]["evidence"])
        self.assertEqual(digest(self.data), self.original)

        def continue_after_exhaustion(ctx):
            self.assertEqual(ctx["phase"], "research")
            self.assertGreater(ctx["remaining_calls"], 0)
            self.assertNotIn("execution_recovery", ctx)
            episode = ctx["recent_recovery"]
            self.assertEqual((episode["status"], episode["ended_by"]), ("failed", "local_recovery_limit"))
            self.assertEqual(episode["unresolved_question_ids"], list(ctx["questions"]))
            self.assertIn(episode["attempts"][-1]["evidence_id"], ctx["evidence"])
            return "execute_r", dict(code="cat(retained + 1L)", purpose="Continue with a different calculation.",
                                     recovery=dict(action="resume", execution_id="X01"))

        failed = action("execute_r", code='retained <- 17L; stop("fixture failure")',
                        purpose="Preserve a value before failing.", question_id="Q01")
        diagnostic = action("execute_r", code="cat(retained)", purpose="Diagnose in the same session.")
        class FinalizationDriver(Actions):
            def summarize(self, *_args, **_kwargs):
                self.summary_started = True
                return "Finalization fixture.", None

        exhausted = FinalizationDriver([question, failed, failed, failed, failed, diagnostic,
                                        continue_after_exhaustion, incomplete, accept])
        continued = run_study(self.data, self.root / "recovery-exhausted", "Check recovery handoff", {}, exhausted,
                              budget=100, finalization_budget=1, kernel=self.kernel, mode="reviewed",
                              no_skills=True, approve=lambda *_: True)
        self.assertEqual(continued["status"], "INSUFFICIENT_DATA", continued["reason"])
        self.assertFalse(getattr(exhausted, "summary_started", False))
        self.assertEqual(len(exhausted.turns), 9)
        closed, resumed = continued["recovery_episodes"]
        self.assertEqual(closed["status"], "failed")
        self.assertEqual(resumed["status"], "recovered")
        self.assertEqual(continued["evidence"][resumed["resolution_evidence_id"]]["facts"]["output"], "18")

    def test_recovery_requires_linked_resumption_with_evidence(self):
        failure = action("execute_r", purpose="Measure a synthetic count.", code='n <- 10L; stop("fixture")',
                         question_id="Q01")

        check_environment = action("execute_r", purpose="Inspect the environment before measuring.",
                                   code='cat("ready")', intent="environment")

        def validate_repair(ctx):
            self.assertEqual(ctx["execution_recovery"]["status"], "diagnosing")
            invalid_target, invalid_question, invalid_resume, diagnosed = model.turns[-1][2]
            for rejected, message in (
                (invalid_target, "Use a failed execution"),
                (invalid_question, "Use the original question"),
                (invalid_resume, "an analysis intent to resume"),
            ):
                self.assertTrue(rejected["result"]["is_error"])
                self.assertIn(message, rejected["result"]["content"])
            result = json.loads(diagnosed["result"]["content"])
            self.assertEqual(result["facts"]["output"], "TRUE")
            self.assertNotIn("evidence_id", result)
            return "execute_r", dict(purpose="Verify the repair.", code='stopifnot(n == 10L); cat("validated")',
                                     intent="environment", recovery=dict(action="validate", execution_id="X02"))

        def resume(ctx):
            self.assertEqual(ctx["execution_recovery"]["status"], "repair_validation")
            result = json.loads(model.turns[-1][2]["result"]["content"])
            self.assertEqual(result["facts"]["output"], "validated")
            self.assertNotIn("evidence_id", result)
            return "execute_r", dict(purpose="Measure the count with the repaired analysis.", code="cat(n)",
                                     recovery=dict(action="resume", execution_id="X02"))

        class RecoveryActions(Actions):
            def turn(self, ctx, tools, last):
                call, usage = super().turn(ctx, tools, last)
                recovery = call["input"].get("recovery", {}).get("action")
                if recovery == "resume":
                    no_output = dict(call, id="resume-without-evidence", input={**call["input"], "code": "invisible(n)"})
                    return [no_output, call], usage
                if recovery != "diagnose":
                    return call, usage
                rejected = [
                    dict(recovery=dict(action="diagnose", execution_id="X01")),
                    dict(question_id="Q02"),
                    dict(recovery=dict(action="resume", execution_id="X02")),
                ]
                return [
                    *[dict(call, id=f"invalid-recovery-{i}", input={**call["input"], **args})
                      for i, args in enumerate(rejected)],
                    call,
                ], usage

        model = RecoveryActions([question, question, check_environment, failure, failure,
                                 action("execute_r", purpose="Inspect the retained state.", code="cat(is.integer(n))",
                                        intent="environment", independent=True,
                                        recovery=dict(action="diagnose", execution_id="X02")),
                                 validate_repair, resume, incomplete, accept])
        report = run_study(self.data, self.run, "Check recovery transitions", {}, model,
                           mode="reviewed", kernel=self.kernel, no_skills=True, approve=lambda *_: True)
        self.assertEqual(report["status"], "INSUFFICIENT_DATA", report["reason"])
        self.assertEqual(report["execution_recovery"], {})
        episode, = report["recovery_episodes"]
        self.assertEqual(episode["status"], "recovered")
        self.assertEqual([(step["action"], step["status"]) for step in episode["attempts"]],
                         [("diagnose", "code_error"), ("diagnose", "completed"), ("validate", "completed"),
                          ("resume", "no_visible_output"), ("resume", "completed")])
        self.assertTrue(all(attempt["evidence_id"] is None for attempt in episode["attempts"][1:4]))
        result = report["evidence"][episode["resolution_evidence_id"]]
        self.assertEqual(result["facts"]["output"], "10")
        self.assertEqual(result["question_id"], episode["target"]["question_id"])

    def test_ordinary_error_preserves_state_then_timeout_finalizes_and_releases_kernel(self):
        def execute(code):
            return action("execute_r", purpose="Exercise the session", code=code, files=[])

        model = Actions([
            execute('baseline <- ncol(obj); cat("printed before failure"); stop("fixture failure")'),
            execute('cat(baseline - ncol(obj))'),
            execute('Sys.sleep(8)'),
        ])
        process = {}
        start = RRuntime._start

        def track(runtime, *args):
            start(runtime, *args)
            process.update(pid=runtime.client.km.provisioner.pid, exchange=runtime.exchange)

        with patch.object(RRuntime, "_start", track):
            report = run_study(self.data, self.run, "Check failures", {}, model, kernel=self.kernel,
                               mode="reviewed", limits=Limits(timeout=3), approve=lambda *args: True)
        self.assertEqual(report["status"], "FAILED")
        self.assertIn("timed_out", report["reason"])
        self.assertFalse(Path(f"/proc/{process['pid']}").exists())
        self.assertFalse(process["exchange"].exists())
        notebook = nbformat.read(self.run / "research.ipynb", as_version=4)
        nbformat.validate(notebook)
        errors, repair, timeout = [cell for cell in notebook.cells if cell.metadata.get("origin") == "model"]
        self.assertEqual(errors.metadata.status, "code_error")
        self.assertIn("fixture failure", errors.outputs[-1].evalue)
        self.assertIn("partial assignments", model.turns[1][2]["result"]["content"])
        partial = report["evidence"][errors.metadata.evidence_id]
        self.assertTrue(partial["partial_result"])
        self.assertEqual(partial["facts"]["output"], "printed before failure")
        self.assertEqual(partial["status"], "code_error")
        self.assertEqual(repair.outputs[0].text, "0")
        self.assertEqual(timeout.metadata.status, "timed_out")
        self.assertEqual(timeout.metadata.execution_id, report["executions"][-1]["execution_id"])
        self.assertEqual(len(report["evidence"]), 2)


@unittest.skipUnless(os.getenv("BDA_TEST_R_KERNEL"), "select a local R kernel with SeuratObject")
class InitialObservationIntegration(unittest.TestCase):
    def observe(self, design, *, size=10):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        data, run = root / "study.rds", root / "run"
        kernel = os.environ["BDA_TEST_R_KERNEL"]
        create_seurat_fixture(data, kernel, size)
        run.mkdir()
        for folder in ("executions", "artifacts"):
            (run / folder).mkdir()
        write_json(run / "workflow.json", dict(dataset=str(data), sha256=digest(data), format="rds", design=design))
        with ExitStack() as stack:
            runtime = RRuntime(run, kernel, mode="reviewed")
            stack.callback(runtime.close)
            return runtime.observe_study()

    def test_optional_overview_includes_metadata_design_and_declared_composition(self):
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


@unittest.skipUnless(os.getenv("BDA_TEST_ISOLATED") and os.getenv("BDA_TEST_R_KERNEL"),
                     "enable the isolated test with a local Seurat kernelspec and working isolation backend")
class IsolatedCliTest(unittest.TestCase):
    def test_covid19_autonomous_session_recovers_after_errors_and_capture_limit(self):
        repo = Path(__file__).resolve().parents[1]
        dataset = repo / "example/covid19.rds"
        self.assertTrue(dataset.is_file(), "The repository's COVID-19 RDS is required for this test")
        sentinel = "fixture-startup-credential"
        model = Actions([
            action("execute_r", purpose="Observe the loaded data and verify read-only inputs", files=[], code=(
                'stopifnot(file.access(Sys.getenv("BDA_DATASET"), 2L) != 0L, '
                'file.access(Sys.getenv("BDA_DESIGN"), 2L) != 0L, '
                'Sys.getenv("ANTHROPIC_API_KEY") == "", '
                f'!file.exists({json.dumps(str(repo / ".gitignore"))})); '
                'initial_cells <- ncol(obj); print(dim(obj))')),
            action("execute_r", purpose="Exercise error recovery", files=[],
                   code='saved_cells <- initial_cells; stop("repair this query")'),
            action("read_execution_output", execution_id="missing-execution", offset=0),
            action("execute_r", purpose="Exercise output recovery", files=[],
                   code='preserved_cells <- saved_cells; cat(strrep("x", 2200000L))'),
            action("execute_r", purpose="Summarize in the same session", files=[],
                   code='stopifnot(ncol(obj) == preserved_cells); print(preserved_cells)'),
            incomplete, accept,
        ])
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"ANTHROPIC_API_KEY": sentinel}):
            run = Path(tmp) / "run"
            with patch("biodiscovery.agent.ConfiguredModel", return_value=model), patch(
                    "biodiscovery.agent.approve_cell", side_effect=AssertionError("Unexpected manual approval")):
                status = main([str(dataset), str(run), "--research-goal", "Verify autonomous R execution",
                               "--memory-mb", "4096", "--capture-mb", "2", "--budget", "7", "--use-configured-model"])
            report = json.loads((run / "report.json").read_text())
            self.assertEqual(status, 0, report["reason"])
            self.assertEqual(report["status"], "INSUFFICIENT_DATA")
            self.assertNotIn(sentinel, (run / "model_turns.jsonl").read_text())
        replies = [turn[2]["result"] for turn in model.turns[1:]]
        self.assertIn("24505 44721", replies[0]["content"])
        self.assertTrue(all(reply["is_error"] for reply in replies[1:4]))
        self.assertIn("repair this query", replies[1]["content"])
        self.assertIn("Unknown execution ID", replies[2]["content"])
        self.assertIn("2 MiB capture limit", replies[3]["content"])
        self.assertIn("44721", replies[4]["content"])
        self.assertNotIn("xxxxxxxxxxxxxxxx", json.dumps(model.turns))

    def test_repair_transcript_and_nonstandard_result_reach_critic(self):
        def cell(source):
            def request(ctx):
                return "execute_r", dict(question_id=next(iter(ctx["questions"])),
                                         purpose="Verify persistent expression axes", code=source, files=[])
            return request

        model = Actions([
            action("execute_r", purpose="Inspect the loaded binding", code=(
                'stopifnot(file.access(Sys.getenv("BDA_DATASET"), 2L) != 0L, '
                'file.access(Sys.getenv("BDA_DESIGN"), 2L) != 0L); '
                'before <- ncol(obj); stop("repair this cell")'), files=[]),
            question,
            cell('cat(strrep("a",6100)); cat("after-repair", before - ncol(obj)); plot(1:3)'),
            lambda ctx: ("read_execution_output", dict(execution_id=next(iter(ctx["evidence"].values()))["execution_id"],
                                                        offset=6000)),
            lambda ctx: ("read_execution_output", dict(execution_id=next(iter(ctx["evidence"].values()))["execution_id"],
                                                        offset=0, format="notebook_json")),
            lambda ctx: ("propose_finish", dict(request_review=True, status="COMPLETED", outcome="NO_OBSERVED_DIFFERENCE",
                                                interpretation="Cell count was stable in this session.",
                                                limitations="Engineering fixture.", evidence=list(ctx["evidence"]))),
            accept])
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)/"run"
            data = Path(td) / "study.rds"
            create_seurat_fixture(data, os.environ["BDA_TEST_R_KERNEL"])
            with patch("biodiscovery.agent.ConfiguredModel", return_value=model), patch.dict(
                os.environ, {"BDA_OUTPUT_CHARS": "6000"},
            ):
                main([str(data), str(run), "--research-goal", "Check object stability",
                      "--kernel", os.environ["BDA_TEST_R_KERNEL"], "--memory-mb", "3584", "--use-configured-model"])
            report = json.loads((run/"report.json").read_text())
            self.assertEqual(report["status"], "COMPLETED", report["reason"])
            self.assertTrue(model.turns[1][2]["result"]["is_error"])
            self.assertIn("repair this cell", model.turns[1][2]["result"]["content"])
            self.assertNotIn("initial_observation", model.turns[0][0])
            self.assertIn("obj", model.turns[0][0]["r_session"])
            output = json.loads(model.turns[3][2]["result"]["content"][0]["text"])
            self.assertTrue(output["facts"]["truncated"])
            self.assertEqual(output["continuation"], dict(tool="read_execution_output",
                                                         execution_id=output["execution_id"], offset=6000))
            self.assertEqual(model.turns[3][2]["result"]["content"][1]["type"], "image")
            self.assertIn("after-repair 0", json.loads(model.turns[4][2]["result"]["content"])["text"])
            self.assertIn('"output_type"', json.loads(model.turns[5][2]["result"]["content"])["text"])
