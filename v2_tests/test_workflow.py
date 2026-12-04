import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx2 as httpx
import nbformat
from anthropic import Anthropic
from langgraph.checkpoint.sqlite import SqliteSaver
from nbclient.exceptions import CellTimeoutError

from benchmarks.v2.run import DESIGN, FixtureModel
from biodiscovery.agent import run_study
from biodiscovery.memory import Memory
from biodiscovery.v2.model import ConfiguredModel, SKILL
from biodiscovery.v2.skills import Skills


class Actions:
    name = "offline"

    def __init__(self, actions):
        self.actions = iter(actions)
        self.turns = []

    def turn(self, ctx, tools, last):
        self.turns.append((ctx, tools, last))
        name, args = next(self.actions)(ctx)
        return dict(type="tool_use", id=f"call{len(self.turns)}", name=name, input=args), None


def action(tool, **args):
    return lambda ctx: (tool, args)


question = action("set_question", question_id="", question="Is the planned comparison identifiable?",
                  status="investigating", reason="Assess the design.")
incomplete = action("propose_finish", status="INSUFFICIENT_DATA", outcome="UNRESOLVED",
                    interpretation="Missing study metadata.", evidence=[], limitations="No observation.")
accept = action("review", decision="accept", reason="Limitations are explicit.")
reanalyze = action("review", decision="reanalyze", reason="Inspect the experimental units.")


def inspect(ctx):
    return "inspect_design", dict(question_id=next(iter(ctx["questions"])), purpose="Count observed units.")


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dataset = self.root / "study.rds"
        self.dataset.write_bytes(b"placeholder, never passed to R")
        self.out = self.root / "run"

    def study(self, model, **kwargs):
        return run_study(self.dataset, self.out, "Assess collection depth", DESIGN, model, **kwargs)

    def test_review_returns_to_analysis_and_preserves_question_version(self):
        def revise(ctx):
            return "set_question", dict(question_id=next(iter(ctx["questions"])), question="How many units?",
                                        status="investigating", reason=ctx["review"]["reason"])
        model = Actions([question, incomplete, reanalyze, revise, inspect, incomplete, accept])
        with patch("biodiscovery.v2.runtime.MetadataRuntime.observe", side_effect=CellTimeoutError("timeout")) as calc:
            report = self.study(model)
        self.assertEqual(report["status"], "FAILED")
        self.assertIn("timed_out", report["reason"])
        self.assertIsNone(report["accepted_proposal"])
        manifest = json.loads((self.out / "workflow.json").read_text())
        memory = Memory(self.out / "memory.sqlite", manifest["sha256"], manifest["run_id"])
        self.addCleanup(memory.db.close)
        record, = memory.list_memory("hypothesis")
        self.assertEqual(record["version"], 2)
        self.assertEqual(memory.read_memory(record["id"], 1)["content"]["question"],
                         "Is the planned comparison identifiable?")
        execution, = memory.list_memory("analysis")
        self.assertEqual(execution["status"], "timed_out")
        calc.assert_called_once_with("inspect_design", "Count observed units.",
                                     execution_id=execution["id"], question_id=record["id"])
        self.assertEqual(len(model.turns), 5)

    def test_budget_reserves_review_and_refuses_unreviewed_completion(self):
        model = Actions([question, incomplete, reanalyze])
        report = self.study(model, budget=3)
        self.assertEqual(report["status"], "BUDGET_EXHAUSTED")
        self.assertIsNone(report["accepted_proposal"])
        self.assertEqual([t["name"] for t in model.turns[-2][1]], ["propose_finish"])
        self.assertEqual([t["name"] for t in model.turns[-1][1]], ["review"])
        self.assertEqual(json.loads((self.out / "usage.json").read_text())["calls"], 3)

    def test_tools_validated_and_graph_checkpoint_readable(self):
        bad = action("propose_finish", status="COMPLETED", outcome="DESCRIPTIVE",
                     evidence=["foreign-evidence"], interpretation="Unverified", limitations="Unknown")
        model = Actions([action("run_r", code="unregistered"), bad, incomplete, accept])
        report = self.study(model)
        self.assertEqual(report["status"], "INSUFFICIENT_DATA")
        self.assertTrue(model.turns[1][2]["result"]["is_error"])
        self.assertTrue(model.turns[2][2]["result"]["is_error"])
        book = nbformat.read(self.out / "research.ipynb", as_version=4)
        nbformat.validate(book)
        self.assertEqual(book.metadata.status, "INSUFFICIENT_DATA")
        self.assertTrue(all(cell.cell_type == "markdown" for cell in book.cells))
        with SqliteSaver.from_conn_string(str(self.out / "graph.sqlite")) as saver:
            state = saver.get({"configurable": {"thread_id": report["run_id"]}})["channel_values"]
            self.assertEqual(state["status"], report["status"])

    def test_skill_catalog_and_multiple_on_demand_guides(self):
        for name in ("first", "second", "unused"):
            path = self.root / name
            path.mkdir()
            (path / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Description\n---\nBody for {name}")
        model = Actions([action("load_skill", name="first"), action("load_skill", name="second"), incomplete, accept])
        self.study(model, skills=Skills(self.root))
        self.assertEqual(model.turns[0][0]["guides"], {})
        self.assertEqual(set(model.turns[2][0]["guides"]), {"first", "second"})
        self.assertNotIn("Body for unused", json.dumps(model.turns))

    def test_context_trims_old_history_and_preserves_required_fields(self):
        # Each invalid action gives the next turn a real controller error.
        steps = [action("unknown", purpose=str(i) + "x" * 230) for i in range(8)] + [incomplete, accept]
        baseline = Actions(steps)
        self.study(baseline, background="Context", constraints="Only aggregates")
        def size(context, tools, previous):
            return (len(json.dumps(context, ensure_ascii=False))
                    + len(json.dumps([tools, previous], ensure_ascii=False)))
        limit = max(size(dict(ctx, history=[]), tools, prev) for ctx, tools, prev in baseline.turns) + 600
        bounded = Actions(steps)
        with patch.dict("os.environ", {"BDA_CONTEXT_CHARS": str(limit)}):
            report = run_study(self.dataset, self.root / "bounded", "Assess collection depth", DESIGN, bounded,
                               background="Context", constraints="Only aggregates")
        self.assertEqual(report["status"], "INSUFFICIENT_DATA")
        self.assertLess(len(bounded.turns[7][0]["history"]), len(baseline.turns[7][0]["history"]))
        for (ctx, tools, previous), (original, _, _) in zip(bounded.turns, baseline.turns):
            self.assertLessEqual(size(ctx, tools, previous), limit)
            for field in ("goal", "background", "constraints", "design", "runtime", "limits",
                          "literature_allowed", "remaining_calls", "evidence"):
                self.assertEqual(ctx[field], original[field])

    def test_required_context_overflow_blocks_before_model_call(self):
        model = Actions([])
        with patch.dict("os.environ", {"BDA_CONTEXT_CHARS": "100"}):
            report = self.study(model)
        self.assertEqual(report["status"], "HUMAN_REQUIRED")
        self.assertEqual(model.turns, [])
        self.assertEqual(json.loads((self.out / "usage.json").read_text())["calls"], 0)

    def test_identical_invalid_calls_stop_without_retrying_computation(self):
        bad = action("inspect_design", question_id="foreign", purpose="Count units")
        model = Actions([bad, bad, bad, incomplete, accept])
        with patch("biodiscovery.v2.runtime.RRuntime.observe") as observe:
            report = self.study(model)
        observe.assert_not_called()
        self.assertEqual(report["status"], "PARTIAL")
        self.assertIsNone(report["accepted_proposal"])
        self.assertEqual(len(model.turns), 3)
        self.assertTrue(model.turns[-1][0]["history"][-1]["no_progress"])

    def test_historical_directory_refused(self):
        self.out.mkdir()
        original = self.out / "workflow.json"
        original.write_text("old")
        with self.assertRaises(FileExistsError):
            self.study(FixtureModel())
        self.assertEqual(original.read_text(), "old")

    def test_design_values_and_unstructured_metadata_stay_local(self):
        model = Actions([incomplete, accept])
        design = dict(DESIGN, target="private-group-label", donors=["private-donor-id"])
        run_study(self.dataset, self.out, "Assess replication", design, model)
        self.assertNotIn("private-", json.dumps(model.turns))
        self.assertTrue(model.turns[0][0]["design"]["additional_design_information_local"])
        self.assertEqual(json.loads((self.out / "workflow.json").read_text())["design"], design)


class GatewayTest(unittest.TestCase):
    def test_invalid_sdk_responses_preserve_usage_without_dispatch(self):
        from biodiscovery.v2.model import ModelProtocolError
        for count, stop in ((0, "end_turn"), (2, "tool_use"), (1, "max_tokens")):
            with self.subTest(count=count, stop=stop):
                def serve(request):
                    blocks = [dict(type="tool_use", id=f"tool{i}", name="load_skill",
                                   input={"name": "sample-replication"}) for i in range(count)]
                    return httpx.Response(200, json=dict(id="msg", type="message", role="assistant",
                        model="fixture", stop_reason=stop, content=blocks, usage=dict(input_tokens=12, output_tokens=7)))
                gateway = object.__new__(ConfiguredModel)
                gateway.name = "fixture"
                with Anthropic(api_key="fixture", base_url="http://fixture.invalid", max_retries=0,
                               http_client=httpx.Client(transport=httpx.MockTransport(serve))) as gateway.client:
                    with self.assertRaises(ModelProtocolError) as caught:
                        gateway.turn({"goal": "Check protocol"}, [SKILL], None)
                self.assertEqual(caught.exception.usage["output_tokens"], 7)

    def test_real_sdk_request_shape_and_call_id_round_trip_offline(self):
        requests = []
        def serve(request):
            requests.append(json.loads(request.content))
            return httpx.Response(200, json=dict(id="msg", type="message", role="assistant", model="fixture",
                stop_reason="tool_use", content=[dict(type="tool_use", id="tool1", name="load_skill",
                                                      input={"name": "sample-replication"})],
                usage=dict(input_tokens=12, output_tokens=7)))
        gateway = object.__new__(ConfiguredModel)
        gateway.name = "fixture"
        gateway.client = Anthropic(api_key="fixture", base_url="http://fixture.invalid",
                                   http_client=httpx.Client(transport=httpx.MockTransport(serve)), max_retries=0)
        self.addCleanup(gateway.client.close)
        call, usage = gateway.turn({"goal": "assess replication"}, [SKILL], None)
        last = dict(call=call, result=dict(type="tool_result", tool_use_id=call["id"], content="one guide"))
        gateway.turn({"phase": "research"}, [SKILL], last)
        self.assertEqual(usage["input_tokens"], 12)
        before, after = requests[-1]["messages"][-2:]
        self.assertEqual(before["content"][0]["id"], after["content"][0]["tool_use_id"])
        self.assertEqual(requests[0]["tool_choice"]["type"], "any")
