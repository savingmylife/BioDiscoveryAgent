from copy import deepcopy
import json
import os
from unittest import TestCase
from unittest.mock import patch

from biodiscovery.core.context import archive_preview, context_limits, prepare_context
from biodiscovery.core.model import request_messages
from biodiscovery.core.report import synthesis_context


def exchange(turn, tools):
    replies = []
    thinking = dict(type="thinking", thinking=f"opaque-{turn}", signature=f"signed-{turn}", extra="intact")
    for name, args, body in tools:
        call = dict(type="tool_use", id=f"call-{turn}-{len(replies)}", name=name, input=args)
        replies.append(dict(call=call, result=dict(type="tool_result", tool_use_id=call["id"],
                                                   is_error=False, content=json.dumps(body))))
    return dict(turn=turn, blocks=[thinking, *(reply["call"] for reply in replies)], replies=replies)


class ResearchInputBudget(TestCase):
    def test_keeps_analysis_reads_and_linked_evidence_when_old_batches_leave(self):
        early = exchange(1, [("execute_r", {}, {"evidence_id": "E01", "execution_id": "X01", "cell_id": "n1",
                                                "facts": {"output": "old statistic " * 3500}})])
        skill = exchange(2, [("load_skill", {}, {"body": "used documentation " * 3500})])
        analysis = exchange(3, [("execute_r", {}, {"evidence_id": "E02", "execution_id": "X02", "cell_id": "n2",
                                                  "facts": {"output": "current object summary"}})])
        reread = exchange(4, [("read_execution_output", {"execution_id": "X01"},
                               {"text": "the requested page", "offset": 250, "execution_id": "X01", "cell_id": "n1"})])
        environment = exchange(5, [("execute_r", {"intent": "environment"}, {"execution_id": "X03", "cell_id": "n3",
                                                                             "facts": {"output": "version"}}),
                                   ("read_notebook", {}, {"cells": []})])
        exchanges = [early, skill, analysis, reread, environment]
        original = deepcopy(exchanges)
        context = dict(
            goal="Main objective", design={"group": "comparison"},
            evidence={"E01": {"execution_id": "X01"}, "E02": {"execution_id": "X02"}},
            research_notes=[{"kind": "finding", "evidence_ids": ["E01", "E02"], "text": "Model checkpoint"}],
            history=[dict(call_id=x["replies"][0]["call"]["id"], action="execute_r", evidence=label,
                          execution_id=f"X{int(label[1:]):02d}", purpose="Analysis source")
                     for label, x in [("E01", early), ("E02", analysis)]],
        )
        previews = {"E01": {"excerpt": "old statistic", "read": {"tool": "read_execution_output", "execution_id": "X01"}},
                    "E02": {"excerpt": "current object summary"}}
        tools = [{"name": name} for name in ("execute_r", "load_skill", "read_execution_output", "read_notebook")]
        diagnostics = {}
        view, active, _ = prepare_context(context, {"exchanges": exchanges}, tools, 500_000, 160_000, 8192,
                                          configured=True, soft_tokens=20_000, evidence_previews=previews,
                                          diagnostics=diagnostics)
        self.assertEqual(active, [analysis, reread, environment])
        self.assertEqual(view["goal"], context["goal"])
        self.assertEqual(view["design"], context["design"])
        self.assertEqual(view["research_notes"], context["research_notes"])
        self.assertEqual(view["evidence_previews"], {"E01": previews["E01"]})
        self.assertEqual(view["history"][0]["execution_id"], "X01")
        self.assertEqual(diagnostics["limits_hit"], [])
        self.assertTrue(diagnostics["soft_input_target_hit"])
        self.assertLessEqual(diagnostics["estimated_input_tokens"], 20_000)
        messages = request_messages(view, active)
        self.assertEqual(messages[-2]["content"][0], environment["blocks"][0])
        self.assertEqual([block["id"] for block in messages[-2]["content"][1:]],
                         [block["tool_use_id"] for block in messages[-1]["content"]])
        _, disabled, _ = prepare_context(context, {"exchanges": exchanges}, tools, 500_000, 160_000, 8192,
                                         configured=True, soft_tokens=0)
        self.assertEqual(disabled, exchanges)
        self.assertEqual(exchanges, original)

    def test_soft_override_cannot_bypass_hard_limit_or_drop_native_exchange(self):
        last = exchange(1, [("execute_r", {}, {"error": "not recoverable by a reference " * 2200})])
        ctx = {"history": [], "evidence": {}, "research_notes": []}
        tools = [{"name": "execute_r"}]
        diagnostics = {}
        _, batches, _ = prepare_context(ctx, {"exchanges": [last]}, tools, 500_000, 160_000, 8192,
                                         configured=True, soft_tokens=10_000, diagnostics=diagnostics)
        self.assertEqual(batches, [last])
        self.assertTrue(diagnostics["soft_input_target_exceeded"])
        view, _, _ = prepare_context(ctx, {"exchanges": [last]}, tools, 500_000, 10_000, 8192,
                                      configured=True, soft_tokens=5000, diagnostics=diagnostics)
        self.assertIsNone(view)
        self.assertIn("tokens", diagnostics["limits_hit"])

    def test_old_long_note_remains_addressable_by_version(self):
        source = "Retained content " * 4000
        ctx = {"history": [], "evidence": {}, "research_notes": [
            {"kind": "question", "text": "Main question"},
            {"kind": "finding", "text": source, "record_id": "N01", "version": 3},
            {"kind": "counterevidence", "text": "Conflicting result"},
        ]}
        view, _, _ = prepare_context(ctx, {}, [{"name": "read_memory"}], 500_000, 160_000, 8192,
                                      configured=True, soft_tokens=15_000)
        note = view["research_notes"][1]
        self.assertEqual(note["text"], source[:600])
        self.assertEqual(note["continuation"], dict(tool="read_memory", record_id="N01", version=3, text_offset=600))
        self.assertEqual(ctx["research_notes"][1]["text"], source)
        self.assertEqual(view["research_notes"][2], ctx["research_notes"][2])

    def test_compact_output_preserves_notebook_page_source(self):
        item = exchange(1, [("read_execution_output", {"format": "notebook_json"},
                             {"text": "x" * 2000, "offset": 123, "execution_id": "X01", "cell_id": "n1",
                              "output_source": "output_blocks", "partial_result": True})])
        packed = archive_preview(item, {"read_execution_output"})
        preview = json.loads(packed["replies"][0]["result"]["content"])
        self.assertEqual(preview["output_preview"], dict(tool="read_execution_output", execution_id="X01",
                                                         format="notebook_json", offset=123))
        self.assertEqual(preview["next_offset"], 363)
        self.assertTrue(preview["partial_result"])

    def test_setting_can_be_enabled_and_disabled(self):
        for value in ("0", "32000"):
            with patch.dict(os.environ, {"BDA_RESEARCH_CONTEXT_SOFT_TOKENS": value}):
                self.assertEqual(context_limits()["research_context_soft_tokens"], int(value))
        with patch.dict(os.environ, {"BDA_RESEARCH_CONTEXT_SOFT_TOKENS": "-1"}):
            with self.assertRaisesRegex(ValueError, "nonnegative"):
                context_limits()


class SummaryPriority(TestCase):
    def test_large_evidence_keeps_other_observations_and_counterevidence(self):
        report = dict(goal="Main question", status="BUDGET_EXHAUSTED", evidence={
            "early": dict(purpose="Counter-check", scope="study", facts={"output": "Original result. " * 500}),
            "latest": dict(purpose="Latest check", scope="study", facts={"output": "New result. " * 700}),
        }, research_notes={"note": dict(kind="counterevidence", status="active", text="Counter-check disagreed",
                                      attribution="model", evidence_ids=["early"])})
        manifest = dict(background="", constraints="", model_limits={"context_tokens": 4000},
                        context_limits={"context_chars": 5000})
        view = synthesis_context(report, manifest, 1000)
        self.assertEqual(view["notes"][0]["evidence"], ["E01"])
        self.assertEqual({item["id"] for item in view["evidence"]}, {"E01", "E02"})
        self.assertTrue(all(item["facts"]["truncated"] for item in view["evidence"]))

    def test_old_feedback_does_not_push_out_active_note(self):
        report = dict(goal="Main question", status="BUDGET_EXHAUSTED", evidence={
            "key": dict(purpose="estimate", scope="study", facts={"output": "estimate = 3"}, partial_result=True),
        }, research_notes={"note": dict(kind="limitation", status="active", text="Missing replication",
                                        attribution="model", evidence_ids=["key"])})
        manifest = dict(background="", constraints="", model_limits={"context_tokens": 2500},
                        context_limits={"context_chars": 30000, "research_context_soft_tokens": 1})
        exchanges = [dict(replies=[], blocks=[dict(type="text", text="historical explanation " * 15)])
                     for _ in range(60)]
        view = synthesis_context(report, manifest, 800, exchanges=exchanges)
        self.assertEqual(view["notes"][0]["evidence"], ["E01"])
        self.assertEqual(view["evidence"][0]["facts"], {"output": "estimate = 3"})
        self.assertTrue(view["evidence"][0]["partial_result"])
        self.assertLess(len(view["recent_feedback"]), 60)
