"""Offline presentation checks using the locally recorded study."""
import json
from hashlib import sha256
import tempfile
import unittest
from pathlib import Path

import httpx2 as httpx
import nbformat
from anthropic import Anthropic

from biodiscovery.agent import run_study
from biodiscovery.v2.model import ConfiguredModel


class ResearchPresentationTest(unittest.TestCase):
    def test_budget_summary_is_in_notebook_and_preserves_the_run_status(self):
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
                    report = run_study(dataset, root / "run", "检查供体结构", {}, model, budget=2,
                                       finalization_budget=1, disclosure="authorized")
                self.assertEqual(report["status"], "BUDGET_EXHAUSTED")
                self.assertEqual(len(requests), 2)
                self.assertIn("tools", requests[0])
                self.assertNotIn("tools", requests[1])
                self.assertNotIn("tool_choice", requests[1])
                context = json.loads(requests[1]["messages"][0]["content"])
                self.assertEqual(context["goal"], "检查供体结构")
                self.assertEqual(context["notes"][0]["text"], "尚未核对配对。")
                usage = json.loads((root / "run/usage.json").read_text())
                self.assertEqual(usage["calls"], 2)
                self.assertEqual(usage["finalization_calls"], 1)
                self.assertEqual(usage["responses"][1]["input_tokens"], 17)
                trace = [json.loads(line) for line in (root / "run/model_turns.jsonl").read_text().splitlines()]
                self.assertEqual([(event["turn"], event["kind"]) for event in trace if event.get("phase") == "finalization"],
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
                self.assertEqual(book.metadata.status, "BUDGET_EXHAUSTED")
                self.assertIn("Run status: BUDGET_EXHAUSTED", book.cells[-1].source)
                if stop == "end_turn":
                    self.assertEqual(len(book.cells), 2)
                    self.assertEqual(book.cells[0].source, "配对结构仍待核对。")
                    self.assertEqual(report["summary"]["status"], "completed")
                    self.assertEqual(report["summary"]["text"], "配对结构仍待核对。")
                else:
                    self.assertEqual(len(book.cells), 1)
                    self.assertIn("Budget synthesis incomplete", book.cells[-1].source)
                    self.assertEqual(report["summary"]["status"], "unavailable")
                self.assertFalse((root / "run/report.md").exists())
