"""Offline presentation checks using the locally recorded study."""
import json
import re
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote

import nbformat

from biodiscovery.v2.notebook import ResearchNotebook
from biodiscovery.v2.report import report_markdown


class ResearchPresentationTest(unittest.TestCase):
    def test_model_can_order_markdown_subsections(self):
        authored = "#### Mechanistic hypothesis\n\nTentative.\n\n#### Cell states\n\nDescriptive."
        report = dict(
            status="PARTIAL", reason="Stopped", goal="Study cell states", questions={}, research_notes={},
            executions=[], evidence={}, open_questions=[],
            unreviewed_proposal=dict(interpretation=authored, evidence=[], limitations="Limited replication."),
        )
        document = report_markdown(report, dict(format="rds", dataset="study.rds"))
        self.assertIn(authored, document)
        self.assertIn("Unreviewed model interpretation", document)
        self.assertIn("Limited replication.", document)

    def test_render_covid19_free05_archive(self):
        root = Path(__file__).resolve().parents[1] / "outputs/covid19-free05"
        files = ("report.json", "workflow.json", "research.ipynb")
        if not all((root / name).is_file() for name in files):
            self.skipTest("covid19-free05 local archive is unavailable")

        report = json.loads((root / "report.json").read_text())
        manifest = json.loads((root / "workflow.json").read_text())
        original = nbformat.read(root / "research.ipynb", as_version=4)
        markdown = report_markdown(report, manifest)
        with tempfile.TemporaryDirectory() as tmp:
            notebook = ResearchNotebook(Path(tmp), manifest["kernel"])
            notebook.book = nbformat.read(root / "research.ipynb", as_version=4)
            notebook.finish(report)
            rendered = nbformat.read(notebook.path, as_version=4)
            nbformat.validate(rendered)

        sections = ["Research objective", "Data overview", "Exploration", "Main findings",
                    "Scientific hypotheses", "Limitations and follow-up", "Evidence index"]
        positions = [markdown.index(f"## {heading}\n") for heading in sections]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("Unreviewed model interpretation", markdown)
        self.assertIn("44,721", markdown)
        self.assertIn("donor_id", markdown)
        self.assertIn("Counterevidence", markdown)
        self.assertIn("HLA-DRA", markdown)
        hypothesis = markdown.split("## Scientific hypotheses", 1)[1].split("## Limitations", 1)[0]
        self.assertIn("综合的进一步研究假设", hypothesis)
        self.assertIn("### Model-proposed follow-up", markdown)
        self.assertNotIn("```json", markdown)
        visible = re.sub(r"\]\([^)]+\)", "]", markdown)
        self.assertNotRegex(visible, r"\b[0-9a-f]{32}\b")

        old_code = [cell for cell in original.cells if cell.cell_type == "code"]
        new_code = [cell for cell in rendered.cells if cell.cell_type == "code"]
        self.assertEqual([cell.id for cell in old_code], [cell.id for cell in new_code])
        self.assertEqual([cell.id for cell in original.cells if cell.metadata.get("kind") == "model_research_note"],
                         [cell.id for cell in rendered.cells if cell.metadata.get("kind") == "model_research_note"])
        for past, current in zip(old_code, new_code):
            self.assertEqual(past.source, current.source)
            self.assertEqual(past.outputs, current.outputs)
            self.assertEqual(past.execution_count, current.execution_count)
            for key, value in past.metadata.items():
                self.assertEqual(current.metadata[key], value)
        self.assertTrue(any(cell.metadata.get("jupyter", {}).get("outputs_hidden") for cell in new_code))
        self.assertTrue(any(cell.outputs and not cell.metadata.get("collapsed") for cell in new_code))
        self.assertTrue(any(out.output_type == "error" for cell in new_code for out in cell.outputs))
        for index, cell in enumerate(rendered.cells):
            if cell.cell_type == "code":
                heading = rendered.cells[index - 1]
                self.assertIn(cell.metadata.purpose, heading.source)
                self.assertIn(f'execution-{cell.metadata.execution_number:03d}', heading.source)

        notebook_text = "\n".join(cell.source for cell in rendered.cells if cell.cell_type == "markdown")
        self.assertIn("report.md#evidence-", notebook_text)
        self.assertNotRegex(notebook_text, r"\b[0-9a-f]{32}\b")
        for href in re.findall(r"\]\(([^)]+)\)", markdown):
            path, _, anchor = href.partition("#")
            if path:
                self.assertTrue((root / unquote(path)).is_file(), href)
            if anchor:
                target = notebook_text if path == "research.ipynb" else markdown
                self.assertIn(f'id="{anchor}"', target)
