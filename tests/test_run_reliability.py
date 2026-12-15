import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from biodiscovery.agent import run_study, save_run_record
from biodiscovery.core.artifacts import view_file
from biodiscovery.core.model import ModelResponse


class OfflineDriver:
    name = "offline"

    def turn(self, context, tools, previous):
        block = dict(type="tool_use", id="note", name="write_research_notes",
                     input=dict(notes=[dict(kind="limitation", text="Offline fixture only.")]))
        return ModelResponse([block], None, "tool_use")

    def summarize(self, context, *, audit, output_tokens):
        return "Research record from the offline fixture.", dict(input_tokens=8, output_tokens=9)


class SimulatedProcessStop(BaseException):
    pass


class RunReliability(TestCase):
    def test_finalization_interruption_keeps_a_readable_report_and_notebook(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = root / "fixture.h5ad"
            dataset.touch()  # This driver never accesses dataset cells.
            output = root / "run"
            with patch("biodiscovery.agent.summarize_study", side_effect=SimulatedProcessStop):
                with self.assertRaises(SimulatedProcessStop):
                    run_study(dataset, output, "Offline test", {}, OfflineDriver(), no_skills=True, budget=2)
            report = json.loads((output / "report.json").read_text())
            usage = json.loads((output / "usage.json").read_text())
            notebook = json.loads((output / "research.ipynb").read_text())
            self.assertEqual(report["status"], "BUDGET_EXHAUSTED")
            self.assertEqual(report["summary"]["status"], "pending")
            self.assertEqual(len(report["research_notes"]), 1)
            self.assertEqual(usage["calls"], 1)
            self.assertEqual(notebook["metadata"]["status"], "BUDGET_EXHAUSTED")
            self.assertEqual(notebook["metadata"]["finalization_status"], "pending")

    def test_successful_summary_replaces_pending_report(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = root / "fixture.h5ad"
            dataset.touch()
            output = root / "run"
            report = run_study(dataset, output, "Offline test", {}, OfflineDriver(), no_skills=True, budget=2)
            self.assertEqual(report, json.loads((output / "report.json").read_text()))
            self.assertEqual(report["summary"]["status"], "completed")
            self.assertEqual(json.loads((output / "usage.json").read_text())["calls"], 2)
            notebook = json.loads((output / "research.ipynb").read_text())
            self.assertEqual(sum(cell["metadata"].get("kind") == "model_summary" for cell in notebook["cells"]), 1)

    def test_failed_json_update_preserves_previous_record(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            save_run_record(path, {"value": 1})
            with self.assertRaises(ValueError):
                save_run_record(path, {"value": float("nan")})
            self.assertEqual(json.loads(path.read_text()), {"value": 1})
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_duplicate_column_names_never_silently_overwrite_values(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "table.csv"
            path.write_text("gene,score,score\ng1,1,9\n")
            item = dict(path=path.name, name=path.name)
            with self.assertRaisesRegex(ValueError, "duplicate column names"):
                view_file(root, item, 0, 1, ["gene"])

    def test_public_assessment_cites_only_available_evidence(self):
        from biodiscovery.core.workflow import cited_interpretations

        blocks = [
            dict(type="thinking", thinking="E01"),
            dict(type="redacted_thinking", data="E02"),
            dict(type="text", text="观察（E01、E02）得到支持。\n\nE01 与 E99 未确认。\n\n下一步读取表格。"),
            dict(type="text", text="E01–E02"),
        ]
        self.assertEqual(list(cited_interpretations(blocks, ["first", "second"])), [
            dict(kind="interpretation", text="观察（E01、E02）得到支持。", evidence_ids=["E01", "E02"])
        ])

    def test_report_prioritizes_one_narrative_and_orders_trace_index(self):
        from biodiscovery.core.report import markdown_report

        narrative = "Border samples differed. We checked donors before interpreting the shift. (E01)"
        draft = "A verbose draft that should remain in structured history."
        hypotheses = ["If the shift is local, matched donors should show a within-donor contrast."]
        notes = {
            "latest": dict(status="active", kind="interpretation", text=draft,
                           origin="write_markdown", evidence_ids=["e"]),
            "hyp": dict(status="active", kind="hypothesis", text=hypotheses[0],
                        evidence_ids=["e"], note_ids=["N01"], literature_ids=["L01"]),
            "lit": dict(status="active", kind="finding", text="External material.",
                        evidence_ids=[], literature=dict(url="https://example.org/article", title="Source",
                            doi="10.1234/example", section="Results", query="public", fetched_at="date",
                            searched_at="date")),
            "first": dict(status="active", kind="observation", text=narrative, evidence_ids=["e"]),
        }
        report = dict(goal="Compare matched samples", status="COMPLETED", reason="Done",
                      reference_ids=dict(E=["e"], X=["x"], N=["first", "hyp", "latest"], L=["lit"]),
                      research_notes=notes, summary=dict(status="completed", text="Duplicate synthesis."),
                      conclusion=dict(interpretation=narrative, hypotheses=hypotheses,
                          limitations="The assay lacks spatial validation.", unresolved_questions=["Does the signal localize?"]),
                      evidence={"e": dict(kind="finding", claim="The paired contrast was positive.",
                          executions=[dict(execution_id="x", artifact="artifacts/raw.json")],
                          artifacts=[dict(name="Donor trajectories", path="artifacts/paired.png", media_type="image/png")])})
        original = json.dumps(report, ensure_ascii=False)
        md = markdown_report(report)
        self.assertEqual(md.count(narrative), 1)
        self.assertEqual(md.count(hypotheses[0]), 1)
        self.assertNotIn(draft, md)
        self.assertNotIn("Duplicate synthesis.", md)
        positions = [md.index(heading) for heading in (
            "## 核心发现与推演", "## 关键诊断图", "## 可检验假说", "## 局限性",
            "## 未解问题与下一步验证", "## 研究笔记与来源索引", "## 精选计算证据")]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("依据：E01, L01, N01", md)
        self.assertIn("10.1234/example", md)
        self.assertEqual(md.count("[Donor trajectories](artifacts/paired.png)"), 1)
        self.assertIn("[X01](artifacts/raw.json)", md)
        self.assertTrue(md.index("科研笔记 N01") < md.index("科研笔记 N02") < md.index("科研笔记 N03"))
        self.assertEqual(json.dumps(report, ensure_ascii=False), original)

    def test_saved_narrative_is_fallback_and_retained_in_structured_report(self):
        class Driver:
            name = "offline-narrative"

            def turn(self, context, tools, previous):
                if not previous:
                    action = dict(type="tool_use", id="draft", name="write_markdown",
                                  input=dict(markdown="Initial stage narrative."))
                else:
                    action = dict(type="tool_use", id="revise", name="write_research_notes", input=dict(notes=[
                        dict(note_id="N01", reason="Clarify the next check", kind="interpretation",
                             text="The observed shift needs a donor-level check.")
                    ]))
                return ModelResponse([action], None, "tool_use")

        with TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = root / "fixture.h5ad"
            dataset.touch()
            output = root / "run"
            report = run_study(dataset, output, "Offline narrative", {}, Driver(), budget=2, no_skills=True)
            self.assertIsNone(report["conclusion"])
            saved = json.loads((output / "report.json").read_text())
            self.assertEqual(saved, report)
            note = next(iter(saved["research_notes"].values()))
            self.assertEqual(note["origin"], "write_markdown")
            self.assertEqual(note["version"], 2)
            md = (output / "report.md").read_text()
            self.assertIn("## 阶段性研究推演", md)
            self.assertEqual(md.count(note["text"]), 1)

    def test_partial_report_exposes_archived_values(self):
        from biodiscovery.core.report import markdown_report

        report = dict(goal="Compare samples", status="BUDGET_EXHAUSTED", reason="Request limit",
                      summary={"status": "unavailable"}, research_notes={}, evidence={
                          "ref": dict(artifact="artifacts/result.json", purpose="Group contrast",
                                      partial_result=True, facts={"output": "Estimated difference 0.30"})
                      })
        rendered = markdown_report(report)
        self.assertIn("Estimated difference 0.30", rendered)
        self.assertIn("执行失败前的部分输出", rendered)
        self.assertIn("artifacts/result.json", rendered)

    def test_research_truncation_updates_later_requests_and_summary(self):
        from biodiscovery.core.model import ConfiguredModel, ModelProtocolError

        class TruncatingModel(ConfiguredModel):
            name = "offline-truncation"

            def __init__(self):
                self.limits = []

            def turn(self, context, tools, previous, *, older_exchanges, audit, output_tokens):
                self.limits.append(output_tokens)
                if len(self.limits) == 1:
                    raise ModelProtocolError("Truncated fixture", truncated=True)
                return OfflineDriver().turn(context, tools, previous)

            def summarize(self, context, *, audit, output_tokens):
                self.limits.append(output_tokens)
                return OfflineDriver().summarize(context, audit=audit, output_tokens=output_tokens)

        with TemporaryDirectory() as directory, patch.dict("os.environ", {
            "BDA_MODEL_OUTPUT_TOKENS": "4096", "BDA_MODEL_MAX_OUTPUT_TOKENS": "8192",
            "BDA_MODEL_SUMMARY_OUTPUT_TOKENS": "4096",
        }):
            root = Path(directory)
            dataset = root / "fixture.h5ad"
            dataset.touch()
            model = TruncatingModel()
            report = run_study(dataset, root / "run", "Offline test", {}, model, no_skills=True, budget=4)
            self.assertEqual(model.limits, [4096, 8192, 8192, 8192])
            self.assertEqual(report["summary"]["status"], "completed")

    def test_progress_cleanup_preserves_table_lines(self):
        from biodiscovery.core.workflow import strip_progress

        raw = ("\n" * 180 + "\r  |========    | 60%\r  |============| 100%\n" * 200
               + "results\n\n\n| data | 3 |\n")
        self.assertEqual(strip_progress(raw), "results\n\n| data | 3 |\n")

    def test_console_progress_enabled_disabled_and_quiet_under_pytest(self):
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO
        import os
        from biodiscovery.core.model import ModelResponse

        class Driver:
            name = "offline-progress"

            def turn(self, context, tools, previous):
                return ModelResponse([
                    dict(type="text", text="模型判断\n第二行不可显示"),
                    dict(type="tool_use", id="note", name="write_research_notes",
                         input=dict(notes=[dict(kind="finding", text="Observed")])),
                    dict(type="tool_use", id="bad", name="unregistered", input=dict(purpose="Verify error")),
                ], None, "tool_use")

        with TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = root / "fixture.h5ad"
            dataset.touch()
            for mode in ("1", "0", None):
                env = {"PYTEST_CURRENT_TEST": "test"}
                if mode is not None:
                    env["BDA_CONSOLE_PROGRESS"] = mode
                stdout, stderr = StringIO(), StringIO()
                with patch.dict(os.environ, env), redirect_stdout(stdout), redirect_stderr(stderr):
                    if mode is None:
                        os.environ.pop("BDA_CONSOLE_PROGRESS", None)
                    run_study(dataset, root / str(mode), "Progress", {}, Driver(), budget=1, no_skills=True)
                self.assertEqual(stdout.getvalue(), "")
                if mode == "1":
                    log = stderr.getvalue()
                    self.assertIn("[Turn 1/1]", log)
                    self.assertIn("[判断] 模型判断", log)
                    self.assertNotIn("第二行不可显示", log)
                    self.assertIn("[工具] unregistered Verify error", log)
                    self.assertRegex(log, r"\[OK\] write_research_notes \d+ ms \| N01")
                    self.assertRegex(log, r"\[ERR\] unregistered \d+ ms")
                else:
                    self.assertEqual(stderr.getvalue(), "")

    def test_configured_request_audits_default_soft_limit_with_stale_manifest(self):
        from biodiscovery.core.context import context_limits
        from biodiscovery.core.model import ConfiguredModel, ModelResponse, request_messages
        import os

        class Driver(ConfiguredModel):
            def __init__(self):
                self.name = "offline-configured"

            def turn(self, context, tools, previous, *, audit, **kwargs):
                audit("request", dict(messages=request_messages(context), tools=tools))
                return ModelResponse([dict(type="text", text="Observation")], None, "end_turn")

        with TemporaryDirectory() as directory, patch.dict(os.environ, {
            "BDA_MODEL_CONTEXT_TOKENS": "131072", "BDA_RESEARCH_CONTEXT_SOFT_TOKENS": "0",
        }):
            root = Path(directory)
            dataset = root / "fixture.h5ad"
            dataset.touch()
            with patch("biodiscovery.agent.context_limits", return_value={
                **context_limits(), "research_context_soft_tokens": 960000,
            }):
                run_study(dataset, root / "run", "Soft budget", {}, Driver(), budget=1, no_skills=True)
            rows = [json.loads(line) for line in (root / "run/model_turns.jsonl").read_text().splitlines()]
            request = next(row for row in rows if row["kind"] == "request")
            self.assertEqual(request["context_budget"]["soft_input_tokens"], 48000)

    def test_selected_evidence_recovery_recovers_committed_refs_and_rechecks_archive(self):
        from types import SimpleNamespace
        from biodiscovery.core.context import context_limits
        from biodiscovery.core.runtime import digest
        from biodiscovery.core.workflow import build_scientific_session, verify, IntegrityError
        from biodiscovery.memory import Memory

        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "test.R").write_text("print(2)")
            (root / "result.json").write_text('{"output":"2"}')
            memory = Memory(root / "memory.sqlite", "dataset", "run")
            self.addCleanup(memory.db.close)
            execution = memory.save_memory("analysis", dict(
                script="test.R", script_sha256=digest(root / "test.R"), artifact="result.json",
                sha256=digest(root / "result.json"), inputs={}, facts=dict(output="2")), [], ["X01"])
            memory.update_memory(execution, dict(status="completed"), "Archived")
            fixture = SimpleNamespace(mode="trusted", operations={}, limits=SimpleNamespace(image_mb=1))
            manifest = dict(run_id="run", context_limits=context_limits())
            state = dict(evidence=[], loaded={}, reference_ids=dict(X=[], E=[], N=[], L=[]))
            def promote(session, claim):
                reply = session.execute(state, dict(id="promote", name="record_evidence", input=dict(items=[
                    dict(kind="observation", claim=claim, execution_ids=["X01"])])))["result"]
                self.assertFalse(reply["is_error"], reply)
                return json.loads(reply["content"])["items"][0]
            session = build_scientific_session(manifest, root, fixture, None, memory)
            first = promote(session, "Two units were observed.")
            self.assertEqual(first["evidence_ref"], "E01")

            # Simulate a stale checkpoint behind both committed SQLite records.
            state.update(evidence=[])
            state.pop("reference_ids")
            restarted = build_scientific_session(manifest, root, fixture, None, memory)
            second = promote(restarted, "Two units supported the diagnostic.")
            self.assertEqual(second["evidence_ref"], "E02")
            self.assertEqual(state["reference_ids"]["X"], [execution])
            self.assertEqual(state["reference_ids"]["E"], [first["evidence_id"], second["evidence_id"]])
            (root / "result.json").write_text('{"output":"3"}')
            with self.assertRaises(IntegrityError):
                verify(memory, root, first["evidence_id"])

    def test_initial_skill_index_supports_direct_native_execution(self):
        import subprocess

        class Driver:
            name = "offline-index"

            def turn(self, context, tools, previous):
                entry = context["skill_index"]["cell-composition"]
                operation = "cell-composition/scripts/composition.R::cell_composition"
                assert "group_col" in entry["operations"][operation]
                assert not context["guides"]
                profiling = context["skill_index"]["dataset-profiling"]["description"]
                assert '{"obj":{"$ref":"obj"}}' in profiling and "donor, sample, group, cell_type, batch, time" in profiling
                assert "never a bare string" in context["execution_contract"]
                return dict(type="tool_use", id="first", name="run_skill", input=dict(
                    operation=operation, purpose="Compute proportions",
                    arguments=dict(object={"$ref": "obj"}, group_col="condition",
                                   cell_type_col="celltype", sample_col="unit"))), None

        with TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = root / "fixture.rds"
            subprocess.run(["Rscript", "scripts/make_harness_fixture.R", str(dataset)], check=True)
            report = run_study(dataset, root / "run", "Offline Skill index",
                               {"unit_field": "unit", "group_field": "condition"}, Driver(), budget=1)
            if report.get("error_type") == "StartupError":
                self.skipTest(report["reason"])
            self.assertFalse(report["evidence"], report["reason"])
            self.assertEqual(len(report["reference_ids"]["X"]), 1)
            rows = (root / "run" / "tool_calls.jsonl").read_text().splitlines()
            self.assertEqual([json.loads(row)["call"]["name"] for row in rows], ["run_skill"])
            result = json.loads(json.loads(rows[0])["result"]["content"])
            self.assertEqual(result["object_ref"], "X01")
            self.assertNotIn("evidence_id", result)

    def test_skill_guides_preflight_images_and_custom_inputs(self):
        import subprocess

        class Driver:
            name = "offline-skill-interfaces"
            index = 0
            composition = "cell-composition/scripts/composition.R::cell_composition"
            plotting = "cell-composition/scripts/composition.R::plot_sample_composition"

            def turn(self, context, tools, previous):
                self.index += 1
                if previous:
                    self.assertions(context, previous["result"])
                comp = dict(id="composition", operation=self.composition, purpose="Compute proportions",
                            arguments=dict(object={"$ref": "obj"}, group_col="condition",
                                           cell_type_col="celltype", sample_col="unit"))
                plot = dict(id="plot", operation=self.plotting, purpose="Plot proportions",
                            arguments=dict(result={"$ref": "@composition"}))
                actions = [
                    ("load_skill", {"name": "cell-composition"}),
                    ("run_skill", dict(operation=self.composition + "_guess", arguments={}, purpose="Check error")),
                    ("run_skill_sequence", dict(steps=[comp, dict(
                        id="invalid", operation="single-cell-pseudobulk/scripts/pseudobulk.R::pseudobulk_seurat",
                        purpose="Try inconsistent unit", arguments=dict(object={"$ref": "obj"},
                                                                        unit_col="sample", group_col="condition"))])),
                    ("run_skill_sequence", dict(steps=[comp, plot, dict(
                        id="profile", operation="dataset-profiling/scripts/profile_dataset.R::profile_sc_dataset",
                        purpose="Inspect data", arguments=dict(obj={"$ref": "obj"},
                            mapping={"donor": "unit", "group": "condition", "cell_type": "celltype"}))])),
                    ("execute_r", dict(inputs=[{"name": "prior", "ref": "X01"}],
                                       purpose="Validate reference binding", capability_gap="Check fixture identity",
                                       result_object="archive_fixture",
                                       code=("stopifnot(nrow(skill_inputs$prior$table) == 24L, getOption('width') == 200L); "
                                             "cat(rep('\\r |          \\r |==== | 42%\\r |=====| 100%\\n', 200), sep=''); "
                                             "cat('\\n\\n\\n'); print(paste0('bo','und')); archive_fixture <- skill_inputs$prior"))),
                    ("run_skill", dict(operation=self.composition, purpose="Check input error",
                                       arguments=dict(comp["arguments"], cell_type_col="missing_column"))),
                    ("read_memory", dict(kind="analysis", query="bound", detail=True)),
                    ("read_execution_output", dict(execution_id="X04")),
                    ("execute_r", dict(code="print('should not run')", purpose="Rejected path",
                                       intent="environment", scripts=["../bad.R"])),
                    ("run_skill", dict(operation=self.composition, purpose="Rejected dependency",
                                       arguments=comp["arguments"], dependencies=["../bad.R"])),
                    ("run_skill_sequence", dict(steps=[comp, {**plot, "dependencies": ["../bad.R"]}])),
                    ("finish", dict(status="COMPLETED", outcome="DESCRIPTIVE", interpretation="Unselected",
                                    limitations="Fixture", unresolved_questions=[], evidence=[])),
                    ("record_evidence", dict(items=[
                        dict(kind="observation", claim="Unknown archive", execution_ids=["X99"]),
                    ])),
                    ("record_evidence", dict(items=[
                        dict(kind="observation", claim="Successful archive", execution_ids=["X04"]),
                        dict(kind="observation", claim="Failed archive", execution_ids=["X05"]),
                    ])),
                    ("record_evidence", dict(items=[
                        dict(kind="methodology", claim="The reference binding contained 24 rows.", execution_ids=["X04"]),
                        dict(kind="observation", claim="The composition was summarized across 12 samples.",
                             execution_ids=["X01", "X02"], artifacts=["X02/A01"]),
                    ])),
                    ("record_evidence", dict(items=[
                        dict(kind="methodology", claim="The reference binding contained 24 composition rows.",
                             execution_ids=["X04"], note_id="E01", reason="Clarify the unit of the count"),
                    ])),
                    ("finish", dict(status="COMPLETED", outcome="DESCRIPTIVE", interpretation="E01",
                                    limitations="Fixture", hypotheses=["Rebinding should recover the same row count."],
                                    unresolved_questions=["Does it generalize?"], evidence=["E01"])),
                ]
                name, args = actions[self.index - 1]
                return dict(type="tool_use", id=f"c{self.index}", name=name, input=args), None

            def assertions(self, context, reply):
                blocks = reply["content"]
                data = json.loads(blocks[0]["text"] if isinstance(blocks, list) else blocks)
                if self.index == 2:
                    assert self.composition in context["guides"]["cell-composition"]["operations"]
                if self.index == 3:
                    assert reply["is_error"] and self.plotting in data
                if self.index == 4:
                    assert reply["is_error"] and "unit_field" in data and not context["evidence"]
                if self.index == 5:
                    assert not reply["is_error"], data
                    assert len(data["steps"][0]["preview"]) > 600
                    assert data["steps"][1]["attached_images"]
                    assert len(data["steps"][2]["preview"]) == 2400
                    assert data["steps"][2]["preview_truncated"]
                    assert any(block["type"] == "image" for block in blocks)
                if self.index == 6:
                    assert not reply["is_error"] and "bound" in data["facts"]["output"]
                    assert "|" not in data["facts"]["output"]
                    assert data["facts"]["output"].startswith('[1] "bound"')
                if self.index == 7:
                    assert reply["is_error"] and data["status"] == "code_error", data
                    assert "missing_column" in data["error"]
                    assert "Error:" in data["output"] and "Traceback:" not in data["output"], data
                    assert "eval(quote(" not in data["output"] and len(data["output"]) < 1500
                if self.index == 8:
                    assert not reply["is_error"] and len(data["records"]) == 1, data
                    assert "bound" in data["records"][0]["excerpt"]
                if self.index == 9:
                    assert not reply["is_error"] and "bound" in data["text"], data
                if self.index in (10, 11, 12):
                    assert reply["is_error"] and "archived Skill whitelist" in data, data

                if self.index == 6:
                    assert data["object_ref"] == "X04"
                    assert "evidence_id" not in data and not context["evidence"]
                    assert "record_evidence" in context["evidence_review"]
                if self.index in (13, 14, 15):
                    assert reply["is_error"] and not context["evidence"], data
                if self.index == 16:
                    assert [item["evidence_ref"] for item in data["items"]] == ["E01", "E02"], data
                if self.index == 17:
                    assert data["items"][0]["version"] == 2 and "evidence_review" not in context, data

        with TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = root / "fixture.rds"
            subprocess.run(["Rscript", "scripts/make_harness_fixture.R", str(dataset)], check=True)
            from contextlib import redirect_stderr
            from io import StringIO
            terminal = StringIO()
            with patch.dict("os.environ", {"BDA_CONSOLE_PROGRESS": "1"}), redirect_stderr(terminal):
                report = run_study(dataset, root / "run", "Offline tool interfaces",
                                   {"unit_field": "unit", "group_field": "condition"}, Driver(), budget=19)
            if report.get("error_type") == "StartupError":
                self.skipTest(report["reason"])
            self.assertEqual(report["status"], "COMPLETED", report["reason"] + "\n" + terminal.getvalue())
            cited = report["conclusion"]["evidence"]
            self.assertEqual(len(cited), 1)
            self.assertEqual(report["evidence"][cited[0]]["executions"][0]["provenance"]["path"], "custom_r")
            self.assertEqual(report["evidence"][cited[0]]["version"], 2)
            self.assertRegex(terminal.getvalue(), r"\[OK\] record_evidence \d+ ms \| E01, E02")
            self.assertIn("执行 X=5, 证据 E=2", terminal.getvalue())
            markdown = (root / "run" / "report.md").read_text()
            self.assertIn("精选计算证据", markdown)
            self.assertIn("## 可检验假说", markdown)
            self.assertIn("## 局限性", markdown)
            structured = json.loads((root / "run" / "report.json").read_text())
            self.assertEqual(structured, report)
            self.assertEqual(structured["conclusion"]["hypotheses"], ["Rebinding should recover the same row count."])
            self.assertEqual(structured["conclusion"]["unresolved_questions"], ["Does it generalize?"])
            self.assertIn("24 composition rows", markdown)
            self.assertIn("[X04](artifacts/", markdown)
            self.assertIn("[X01](artifacts/", markdown)
            self.assertNotIn("evidence_id", json.dumps(report["executions"]))
            with sqlite3.connect(root / "run" / "memory.sqlite") as database:
                outputs = database.execute(
                    "SELECT json_extract(body, '$.content.facts.output') FROM records WHERE kind='analysis' AND version=2"
                ).fetchall()
                analysis = database.execute("""
                    SELECT json_extract(body, '$.status'), json_extract(body, '$.content.evidence_id'),
                           json_extract(body, '$.content.facts.output'), json_extract(body, '$.content.facts.error')
                    FROM records WHERE kind='analysis' AND version=2
                """).fetchall()
            self.assertEqual(sum(status == "completed" and evidence is None for status, evidence, _, _ in analysis), 4)
            self.assertTrue(all(output is not None for status, _, output, _ in analysis if status == "completed"))
            with sqlite3.connect(root / "run" / "memory.sqlite") as database:
                promoted = database.execute(
                    "SELECT version, json_extract(body, '$.content.evidence_ref'), "
                    "json_array_length(body, '$.content.execution_ids') FROM records WHERE kind='evidence'"
                ).fetchall()
            self.assertCountEqual(promoted, [(1, "E01", 1), (2, "E01", 1), (1, "E02", 2)])
            self.assertTrue(any(status == "code_error" and "missing_column" in (error or "")
                                for status, _, _, error in analysis))
            from scripts.evaluate_run import evaluate
            metrics = evaluate(root / "run")
            self.assertEqual(metrics["output_reads"], 1)
            self.assertEqual(metrics["evidence"], 2)
            self.assertTrue(any("bound" in (row[0] or "") for row in outputs))
            self.assertFalse(any("42%" in (row[0] or "") or "100%" in (row[0] or "") for row in outputs))
