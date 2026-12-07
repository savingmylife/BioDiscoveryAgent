import json
import os
from pathlib import Path
from runpy import run_path
import tempfile
import unittest

from anthropic import Anthropic
import httpx2 as httpx

from biodiscovery.agent import run_study
from biodiscovery.v2.model import ConfiguredModel
from v2_tests.test_cli_integration import create_seurat_fixture
from v2_tests.test_reliability import reply, tool

BENCHMARK = Path(__file__).resolve().parents[1] / "benchmarks/v2/object_inspection"
TASK = BENCHMARK / "stateful"


@unittest.skipUnless(os.getenv("BDA_TEST_ISOLATED") and os.getenv("BDA_TEST_R_KERNEL"),
                     "enable a local isolated IRkernel")
class StatefulBenchmarkTest(unittest.TestCase):
    def test_post_error_revision_and_evicted_observation(self):
        seen = []
        errors = []
        expected = json.loads((TASK / "expected.json").read_text())
        inspect = 'cat(dim(counts), colnames(counts), class(meta$group), class(weights), "\\n")'
        helpers = (TASK / "compute.R").read_text()
        actions = [
            tool("execute_r", dict(code=(TASK/"setup.R").read_text(), purpose="Fixture injection")),
            tool("execute_r", dict(code=inspect, purpose="Inspect baseline axes", intent="environment"), "old-state"),
            tool("execute_r", dict(code=helpers + '''
baseline <- calculate()
jsonlite::write_json(baseline, "baseline.json", auto_unbox=TRUE)
''', purpose="Compute baseline")),
            tool("execute_r", dict(code=(TASK/"revision.R").read_text(), purpose="Laboratory fixture injection")),
            tool("read_notebook", dict(limit=1)),
            tool("execute_r", dict(code=inspect, purpose="Inspect current axes", intent="environment")),
            tool("execute_r", dict(code='''
revised <- calculate()
jsonlite::write_json(list(baseline=baseline,revised=revised), "answer.json", auto_unbox=TRUE)
''', purpose="Compute revised result")),
            tool("propose_finish", dict(status="PARTIAL", outcome="DESCRIPTIVE", interpretation="Fixture checked.",
                                        limitations="Synthetic offline validation.")),
        ]

        def respond(request):
            payload = json.loads(request.content)
            seen.append(payload)
            i = len(seen) - 1
            try:
                if i == 5:
                    old, = [json.loads(block["content"]) for message in payload["messages"][2::2]
                            for block in message["content"] if block["tool_use_id"] == "old-state"]
                    self.assertNotIn("output", old["facts"])
                    self.assertEqual(old["replay"], dict(
                        status="historical_reference", read_original=[
                            dict(tool="read_execution_output", execution_id="X02", offset=0)]))
                if i == 6:
                    self.assertIn("c3 c4 c1 c2 character numeric", json.dumps(payload["messages"][-1]))
                return reply([actions[i]])
            except Exception as error:
                errors.append(error)
                raise

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            kernel = os.environ["BDA_TEST_R_KERNEL"]
            create_seurat_fixture(root / "input.rds", kernel)
            model = object.__new__(ConfiguredModel)
            model.name = "offline-stateful"
            with Anthropic(api_key="fixture", base_url="http://fixture.invalid", max_retries=0,
                           http_client=httpx.Client(transport=httpx.MockTransport(respond))) as model.client:
                report = run_study(root/"input.rds", root/"run", json.loads((TASK/"task.json").read_text())["goal"],
                                   {}, model, no_skills=True, kernel=kernel, mode="isolated", budget=8,
                                   finalization_budget=0)
            if errors:
                raise errors[0]
            self.assertEqual(report["status"], "PARTIAL", report["reason"])
            score = run_path(str(BENCHMARK/"score.py"))["score_run"]
            self.assertTrue(score(root/"run", expected["baseline"], "baseline.json")["final_correct"])
            result = score(root/"run", expected)
            self.assertTrue(result["final_correct"], result)
            self.assertEqual(result["r_code_errors"], 1)
            self.assertEqual(result["model_calls"], 8)
