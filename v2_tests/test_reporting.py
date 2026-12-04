"""Offline presentation checks using the locally recorded study."""
import json
from hashlib import sha256
import re
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote

import httpx2 as httpx
import nbformat
from anthropic import Anthropic

from biodiscovery.agent import run_study
from biodiscovery.v2.model import ConfiguredModel
from biodiscovery.v2.notebook import ResearchNotebook
from biodiscovery.v2.report import synthesis_context, synthesis_markdown


class ResearchPresentationTest(unittest.TestCase):
    def test_budget_summary_is_separate_and_preserves_the_run_status(self):
        for stop in ("end_turn", "max_tokens"):
            with self.subTest(stop=stop), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                dataset = root / "study.rds"
                dataset.touch()
                requests = []

                def serve(request):
                    requests.append(json.loads(request.content))
                    if len(requests) == 1:
                        reason, blocks = "tool_use", [dict(
                            type="tool_use", id="question", name="set_question",
                            input=dict(operation="create", question="供体是否可比？", reason="查看设计", status="investigating",
                                       notes=[dict(kind="limitation", text="尚未核对配对。")]),
                        )]
                    else:
                        reason, blocks = stop, [dict(type="text", text="配对结构仍待核对。")]
                    return httpx.Response(200, json=dict(id="msg", type="message", role="assistant", model="fixture",
                        stop_reason=reason, content=blocks, usage=dict(input_tokens=17, output_tokens=4)))

                model = object.__new__(ConfiguredModel)
                model.name = "fixture"
                with Anthropic(api_key="fixture", base_url="http://fixture.invalid", max_retries=0,
                               http_client=httpx.Client(transport=httpx.MockTransport(serve))) as model.client:
                    report = run_study(dataset, root / "run", "检查供体结构", {}, model, budget=1,
                                       summarize_on_budget_exhaustion=True)
                self.assertEqual(report["status"], "BUDGET_EXHAUSTED")
                self.assertEqual(len(requests), 2)
                self.assertIn("tools", requests[0])
                self.assertNotIn("tools", requests[1])
                self.assertNotIn("tool_choice", requests[1])
                context = json.loads(requests[1]["messages"][0]["content"])
                self.assertEqual(context["goal"], "检查供体结构")
                self.assertEqual(context["notes"][0]["text"], "尚未核对配对。")
                usage = json.loads((root / "run/usage.json").read_text())
                self.assertEqual(usage["calls"], 1)
                self.assertEqual(usage["summary"]["calls"], 1)
                self.assertEqual(usage["summary"]["responses"][0]["input_tokens"], 17)
                trace = [json.loads(line) for line in (root / "run/model_turns.jsonl").read_text().splitlines()]
                self.assertEqual([(event["turn"], event["kind"]) for event in trace if event.get("phase") == "summary"],
                                 [(2, "request"), (2, "response")])
                request_events = [event for event in trace if event["kind"] == "request"]
                self.assertEqual(len(request_events), 2)
                self.assertEqual(len(list((root / "run/prompts").glob("*.json"))), 2)
                for event, request in zip(request_events, requests):
                    digest = event["prompt_sha256"]
                    data = (root / "run/prompts" / f"{digest}.json").read_bytes()
                    self.assertEqual(sha256(data).hexdigest(), digest)
                    snapshot = json.loads(data)
                    self.assertEqual(snapshot["system"], request["system"])
                    self.assertEqual(snapshot.get("tools"), request.get("tools"))
                    self.assertNotIn("检查供体结构", data.decode())
                    self.assertNotIn("尚未核对配对。", data.decode())
                book = nbformat.read(root / "run/research.ipynb", as_version=4)
                text = book.cells[-1].source
                self.assertIn("研究总结", text)
                self.assertIn("供体是否可比？", text)
                self.assertIn("尚未核对配对。", text)
                if stop == "end_turn":
                    self.assertEqual(report["summary"]["status"], "completed")
                    self.assertIn("配对结构仍待核对。", text)
                else:
                    self.assertEqual(report["summary"]["status"], "unavailable")
                    self.assertIn("独立总结未生成", text)
                self.assertFalse((root / "run/report.md").exists())

    def test_model_can_order_markdown_subsections(self):
        authored = "#### Mechanistic hypothesis\n\nTentative.\n\n#### Cell states\n\nDescriptive."
        report = dict(
            status="PARTIAL", reason="Stopped", goal="Study cell states", questions={}, research_notes={},
            executions=[], evidence={}, open_questions=[],
            unreviewed_proposal=dict(interpretation=authored, evidence=[], limitations="Limited replication."),
        )
        document = synthesis_markdown(report)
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
        context, _ = synthesis_context(report, manifest)
        self.assertTrue(any("facts" in item for item in context["evidence"]))
        self.assertTrue(all(item["id"].startswith("E") for item in context["evidence"]))
        self.assertIn("44,721", context["proposal"]["interpretation"])
        original = nbformat.read(root / "research.ipynb", as_version=4)
        with tempfile.TemporaryDirectory() as tmp:
            notebook = ResearchNotebook(Path(tmp), manifest["kernel"])
            notebook.book = nbformat.read(root / "research.ipynb", as_version=4)
            notebook.finish(report)
            rendered = nbformat.read(notebook.path, as_version=4)
            nbformat.validate(rendered)

        markdown = rendered.cells[-1].source
        sections = ["研究总结", "主要发现与生物学解释", "科学假设", "局限与未解决问题", "证据索引"]
        positions = [markdown.index(f"## {heading}\n") for heading in sections]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("未经评审的模型解读", markdown)
        self.assertIn("44,721", markdown)
        self.assertIn("反证", markdown)
        self.assertIn("HLA-DRA", markdown)
        hypothesis = markdown.split("### 科学假设", 1)[1].split("### 局限与未解决问题", 1)[0]
        self.assertIn("综合的进一步研究假设", hypothesis)
        self.assertIn("#### 模型提出的后续方向", markdown)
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
        self.assertIn("](#evidence-", notebook_text)
        self.assertNotIn("report.md", notebook_text)
        self.assertNotRegex(re.sub(r"\]\([^)]+\)", "]", notebook_text), r"\b[0-9a-f]{32}\b")
        for href in re.findall(r"\]\(([^)]+)\)", markdown):
            path, _, anchor = href.partition("#")
            if path:
                self.assertTrue((root / unquote(path)).is_file(), href)
            if anchor:
                self.assertIn(f'id="{anchor}"', notebook_text)
