import json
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

        raw = "results\r  |========    | 60%\r  |============| 100%\n| data | 3 |\n"
        self.assertEqual(strip_progress(raw), "results\n| data | 3 |\n")
