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

    def test_initial_skill_index_supports_direct_native_execution(self):
        import subprocess

        class Driver:
            name = "offline-index"

            def turn(self, context, tools, previous):
                entry = context["skill_index"]["cell-composition"]
                operation = "cell-composition/scripts/composition.R::cell_composition"
                assert "group_col" in entry["operations"][operation]
                assert not context["guides"]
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
            self.assertEqual(len(report["evidence"]), 1, report["reason"])
            rows = (root / "run" / "tool_calls.jsonl").read_text().splitlines()
            self.assertEqual([json.loads(row)["call"]["name"] for row in rows], ["run_skill"])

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
                                       code=("stopifnot(nrow(skill_inputs$prior$table) == 24L, getOption('width') == 200L); "
                                             "cat(rep('\\r |          \\r |==== | 42%\\r |=====| 100%\\n', 200), sep=''); "
                                             "cat('\\n\\n\\n'); print(paste0('bo','und'))"))),
                    ("run_skill", dict(operation=self.composition, purpose="Check input error",
                                       arguments=dict(comp["arguments"], cell_type_col="missing_column"))),
                    ("read_memory", dict(kind="analysis", query="bound", detail=True)),
                    ("read_execution_output", dict(execution_id="X04")),
                    ("execute_r", dict(code="print('should not run')", purpose="Rejected path",
                                       intent="environment", scripts=["../bad.R"])),
                    ("run_skill", dict(operation=self.composition, purpose="Rejected dependency",
                                       arguments=comp["arguments"], dependencies=["../bad.R"])),
                    ("run_skill_sequence", dict(steps=[comp, {**plot, "dependencies": ["../bad.R"]}])),
                    ("finish", dict(status="COMPLETED", outcome="DESCRIPTIVE", interpretation="E04",
                                    limitations="Fixture", unresolved_questions=[], evidence=["E04"])),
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

        with TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = root / "fixture.rds"
            subprocess.run(["Rscript", "scripts/make_harness_fixture.R", str(dataset)], check=True)
            report = run_study(dataset, root / "run", "Offline tool interfaces",
                               {"unit_field": "unit", "group_field": "condition"}, Driver(), budget=13)
            if report.get("error_type") == "StartupError":
                self.skipTest(report["reason"])
            self.assertEqual(report["status"], "COMPLETED", report["reason"])
            cited = report["conclusion"]["evidence"]
            self.assertEqual(len(cited), 1)
            self.assertEqual(report["evidence"][cited[0]]["provenance"]["path"], "custom_r")
            with sqlite3.connect(root / "run" / "memory.sqlite") as database:
                outputs = database.execute(
                    "SELECT json_extract(body, '$.content.facts.output') FROM records WHERE kind='evidence'"
                ).fetchall()
                analysis = database.execute("""
                    SELECT json_extract(body, '$.status'), json_extract(body, '$.content.evidence_id'),
                           json_extract(body, '$.content.facts.output'), json_extract(body, '$.content.facts.error')
                    FROM records WHERE kind='analysis' AND version=2
                """).fetchall()
            self.assertEqual(sum(status == "completed" and bool(evidence) for status, evidence, _, _ in analysis), 4)
            self.assertTrue(all(output is None for status, evidence, output, _ in analysis
                                if status == "completed" and evidence))
            self.assertTrue(any(status == "code_error" and "missing_column" in (error or "")
                                for status, _, _, error in analysis))
            from scripts.evaluate_run import evaluate
            metrics = evaluate(root / "run")
            self.assertEqual(metrics["output_reads"], 1)
            self.assertEqual(metrics["evidence"], 4)
            self.assertTrue(any("bound" in (row[0] or "") for row in outputs))
            self.assertFalse(any("42%" in (row[0] or "") or "100%" in (row[0] or "") for row in outputs))
