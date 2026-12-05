import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx2 as httpx
from anthropic import Anthropic

from biodiscovery.agent import run_study
from biodiscovery.v2.artifacts import SCAN_ENTRIES, archive_file, scan_files
from biodiscovery.v2.model import ConfiguredModel, Disclosure, DisclosureRequired, READ_NOTEBOOK


def reply(content, stop="tool_use"):
    return httpx.Response(200, json=dict(id="msg", type="message", role="assistant", model="fixture",
        stop_reason=stop, content=content, usage=dict(input_tokens=21, output_tokens=9)))


def tool(name, args, key=None):
    return dict(type="tool_use", id=key or name, name=name, input=args)


class ReliabilityTests(unittest.TestCase):
    def study(self, responses, *, budget, reserve, disclosure="authorized", approve=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        data = root / "fixture.rds"
        data.touch()
        gateway = object.__new__(ConfiguredModel)
        gateway.name = "fixture"
        requests = []
        steps = iter(responses)

        def serve(request):
            requests.append(json.loads(request.content))
            return next(steps)(requests[-1])

        with Anthropic(api_key="fixture", base_url="http://fixture.invalid", max_retries=0,
                       http_client=httpx.Client(transport=httpx.MockTransport(serve))) as gateway.client:
            report = run_study(data, root / "run", "Check a synthetic design", {}, gateway, no_skills=True,
                               budget=budget, finalization_budget=reserve, disclosure=disclosure,
                               approve_disclosure=approve)
        return report, root / "run", requests

    def test_pending_proposal_uses_reserved_call_for_critic(self):
        for decision in ("accept", None):
            with self.subTest(decision=decision):
                proposal = dict(status="INSUFFICIENT_DATA", outcome="UNRESOLVED",
                                interpretation="Only the design was examined.", limitations="No results.",
                                request_review=True)
                def review(payload):
                    self.assertEqual(json.loads(payload["messages"][0]["content"])["phase"], "critic")
                    self.assertIn("review", [entry["name"] for entry in payload["tools"]])
                    if decision:
                        return reply([tool("review", dict(decision=decision, reason="Fixture."))])
                    return reply([dict(type="thinking", thinking="hidden", signature="fixture")], "max_tokens")

                report, run, requests = self.study([lambda _: reply([tool("propose_finish", proposal)]), review],
                                                   budget=2, reserve=1)
                self.assertEqual(len(requests), 2)
                self.assertNotIn("summary", report)
                self.assertEqual(report["status"], "INSUFFICIENT_DATA" if decision else "BUDGET_EXHAUSTED")
                self.assertEqual(bool(report["accepted_proposal"]), bool(decision))
                self.assertEqual(bool(report["pending_proposal"]), not decision)
                self.assertEqual(json.loads((run / "usage.json").read_text())["calls"], 2)

    def test_retry_tokens_are_temporary_and_critic_has_own_limit(self):
        proposal = dict(status="PARTIAL", outcome="UNRESOLVED", interpretation="Incomplete.",
                        limitations="Synthetic.", request_review=True)
        steps = [lambda _: reply([], "max_tokens"),
                 lambda _: reply([dict(type="text", text="Check the recorded design.")], "end_turn"),
                 lambda _: reply([tool("propose_finish", proposal)]),
                 lambda _: reply([tool("review", dict(decision="accept", reason="Fixture."))])]
        with patch.dict(os.environ, dict(BDA_MODEL_OUTPUT_TOKENS="3000", BDA_MODEL_MAX_OUTPUT_TOKENS="6000",
                                         BDA_MODEL_CRITIC_OUTPUT_TOKENS="2500", BDA_MODEL_EFFORT="high")):
            report, _, requests = self.study(steps, budget=4, reserve=1)
        self.assertEqual(report["status"], "PARTIAL")
        self.assertEqual([request["max_tokens"] for request in requests], [3000, 6000, 3000, 2500])
        self.assertTrue(all("output_config" not in request for request in requests))

    def test_restricted_blocks_default_and_unapproved_synthesis_without_using_budget(self):
        report, run, requests = self.study([], budget=2, reserve=1, disclosure="restricted")
        self.assertEqual((report["status"], report["stop_phase"], requests), ("HUMAN_REQUIRED", "model_disclosure", []))
        self.assertEqual(json.loads((run / "usage.json").read_text())["calls"], 0)

        approved = []
        def approve(record, payload):
            approved.append(record)
            return record["source"]["phase"] == "research"

        report, run, requests = self.study([
            lambda _: reply([dict(type="text", text="Public fixture.")], "end_turn"),
        ], budget=2, reserve=1, disclosure="restricted", approve=approve)
        self.assertEqual(report["summary"]["error_type"], "DisclosureRequired")
        self.assertEqual(len(requests), 1)
        self.assertNotEqual(approved[0]["content_sha256"], approved[1]["content_sha256"])
        self.assertEqual(approved[1]["source"]["run_id"], report["run_id"])
        self.assertIn("dataset_sha256", approved[1]["source"])
        self.assertEqual(json.loads((run / "usage.json").read_text())["calls"], 1)

    def test_disclosure_binds_history_images_critic_and_target_to_exact_request(self):
        requests = []
        challenges = []
        def serve(request):
            requests.append(json.loads(request.content))
            return reply([dict(type="text", text="Fixture.")], "end_turn")

        def approve(record, _):
            challenges.append(record)
            return len(challenges) == 1

        gateway = object.__new__(ConfiguredModel)
        gateway.name = "fixture"
        gateway.disclosure = Disclosure("restricted", {"run_id": "fixture"}, approve)
        with Anthropic(api_key="fixture", base_url="http://fixture.invalid", max_retries=0,
                       http_client=httpx.Client(transport=httpx.MockTransport(serve))) as gateway.client:
            gateway.turn({"phase": "research"}, [READ_NOTEBOOK], None)
            gateway.turn({"phase": "research"}, [READ_NOTEBOOK], None)
            call = tool("read_notebook", {})
            feedback = dict(type="tool_result", tool_use_id=call["id"], content=[
                dict(type="text", text="SYNTHETIC_PRIVATE_OUTPUT_ERROR_MEMORY"),
                dict(type="image", source=dict(type="base64", media_type="image/png", data="dGVzdA==")),
            ])
            exchange = dict(blocks=[call], replies=[dict(call=call, result=feedback)])
            with self.assertRaises(DisclosureRequired):
                gateway.turn({"phase": "research"}, [READ_NOTEBOOK], exchange)
            with self.assertRaises(DisclosureRequired):
                gateway.turn({"phase": "critic", "proposal": "SYNTHETIC_PRIVATE_PROPOSAL"}, [READ_NOTEBOOK], None)
            with self.assertRaises(DisclosureRequired):
                gateway.summarize({"notes": ["SYNTHETIC_PRIVATE_NOTE"]}, audit=None, output_tokens=3000)
            gateway.client.base_url = "http://other.invalid"
            with self.assertRaises(DisclosureRequired):
                gateway.turn({"phase": "research"}, [READ_NOTEBOOK], None)
        self.assertEqual(len(requests), 2)
        self.assertEqual(challenges[0]["content_sha256"], challenges[-1]["content_sha256"])
        self.assertNotEqual(challenges[0]["approval_id"], challenges[-1]["approval_id"])
        self.assertNotIn("SYNTHETIC_PRIVATE", json.dumps(requests))

    def test_native_short_references_and_bounded_memory(self):
        note = dict(kind="finding", question_id="Q01", text="Fixture evidence remains incomplete. " * 11)

        def result(payload):
            return json.loads(payload["messages"][-1]["content"][-1]["content"])

        def write(payload):
            self.assertEqual(list(json.loads(payload["messages"][0]["content"])["questions"]), ["Q01"])
            self.assertEqual(result(payload)["question_id"], "Q01")
            self.assertNotIn("question_ref", result(payload))
            return reply([tool("write_research_notes", {"notes": [note]}, "note1")])

        def repeat(payload):
            self.assertEqual(result(payload)["research_notes"][0]["record_id"], "N01")
            return reply([tool("write_research_notes", {"notes": [note]}, "note2")])

        def bad_reference(payload):
            self.assertTrue(result(payload)["research_notes"][0]["reused"])
            return reply([tool("read_memory", {"question_id": "N01"}, "wrong")])

        def index(payload):
            self.assertIn("Wrong reference type", result(payload))
            return reply([tool("read_memory", {}, "index")])

        def detail(payload):
            rows = result(payload)["records"]
            self.assertEqual({item["record_id"] for item in rows}, {"Q01", "N01"})
            self.assertLessEqual(len(rows[0]["text"]), 160)
            return reply([tool("read_memory", {"record_id": "N01"}, "detail")])

        def finish(payload):
            self.assertEqual(result(payload)["records"][0]["text"], note["text"])
            return reply([tool("propose_finish", dict(status="INSUFFICIENT_DATA", outcome="UNRESOLVED",
                          interpretation="The data remain insufficient.", limitations="Fixture."))])

        steps = [lambda _: reply([tool("set_question", dict(operation="create", question="Is the design informative?",
                   reason="Review the fixture.", status="investigating"))]), write, repeat, bad_reference, index, detail, finish]
        report, _, requests = self.study(steps, budget=8, reserve=1)
        self.assertEqual(report["status"], "INSUFFICIENT_DATA")
        self.assertEqual(len(report["research_notes"]), 1)
        for key in [*report["questions"], *report["research_notes"]]:
            self.assertNotIn(key, json.dumps(requests))

    def test_file_discovery_bounds_and_rejects_escaping_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / "work"
            work.mkdir()
            (root / "artifacts").mkdir()
            (root / "outside.txt").write_text("fixture")
            (work / "escape").symlink_to(root, target_is_directory=True)
            (work / "escape.txt").symlink_to(root / "outside.txt")
            fd = os.open(work, os.O_DIRECTORY)
            try:
                self.assertEqual(scan_files(fd), {})
                for path in ("../outside.txt", "escape.txt", "escape/outside.txt"):
                    with self.assertRaises((OSError, ValueError)):
                        archive_file(fd, path, root, 1024)
                for i in range(SCAN_ENTRIES):
                    (work / f"{i}.txt").touch()
                self.assertIsNone(scan_files(fd))
            finally:
                os.close(fd)
