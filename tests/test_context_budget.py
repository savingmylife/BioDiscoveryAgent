from copy import deepcopy
import json
import os
from unittest import TestCase
from unittest.mock import patch

from biodiscovery.core.context import archive_preview, context_limits, prepare_context
from biodiscovery.core.model import model_limits, request_messages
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
        self.assertEqual([item["turn"] for item in active], [1, 3, 4, 5])
        old = json.loads(active[0]["replies"][0]["result"]["content"])
        self.assertEqual(old["facts"]["output"], ("old statistic " * 3500)[:240])
        self.assertEqual(old["output_preview"]["execution_id"], "X01")
        self.assertEqual(view["goal"], context["goal"])
        self.assertEqual(view["design"], context["design"])
        self.assertEqual(view["research_notes"], context["research_notes"])
        self.assertNotIn("evidence_previews", view)
        self.assertEqual(view["history"], [])
        self.assertEqual(diagnostics["limits_hit"], [])
        self.assertTrue(diagnostics["soft_input_target_hit"])
        self.assertLessEqual(diagnostics["estimated_input_tokens"], 20_000)
        messages = request_messages(view, active)
        self.assertEqual(messages[-2]["content"][0], environment["blocks"][0])
        self.assertEqual([block["id"] for block in messages[-2]["content"][1:]],
                         [block["tool_use_id"] for block in messages[-1]["content"]])
        _, disabled, _ = prepare_context(context, {"exchanges": exchanges}, tools, 500_000, 160_000, 8192,
                                         configured=True, soft_tokens=150_000)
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

    def test_context_defaults_and_shell_overrides(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(model_limits()["context_tokens"], 256_000)
            self.assertEqual(context_limits()["context_chars"], 1_048_576)
        with patch.dict(os.environ, {"BDA_MODEL_CONTEXT_TOKENS": "90000", "BDA_CONTEXT_CHARS": "300000"}):
            self.assertEqual(model_limits()["context_tokens"], 90_000)
            self.assertEqual(context_limits()["context_chars"], 300_000)

    def test_late_research_turn_fits_under_new_defaults(self):
        batches = [exchange(i, [("load_skill", {}, {"body": "x" * 25_000})]) for i in range(1, 29)]
        ctx = dict(phase="research", remaining_calls=2, history=[], evidence={}, research_notes=[])
        diagnostics = {}
        with patch.dict(os.environ, {}, clear=True):
            _, active, omitted = prepare_context(
                ctx, {"exchanges": batches}, [{"name": "load_skill"}],
                context_limits()["context_chars"], model_limits()["context_tokens"], 8192,
                configured=True, sync={}, diagnostics=diagnostics,
            )
        self.assertGreater(diagnostics["full_chars"], 524_288)
        self.assertGreater(diagnostics["full_estimated_input_tokens"] + 8192, 131_072)
        self.assertEqual(diagnostics["limits_hit"], [])
        self.assertLess(len(active), len(batches))
        self.assertGreater(omitted, 0)
        self.assertLessEqual(diagnostics["estimated_input_tokens"], 48_000)

    def test_default_soft_target_is_audited_and_previews_old_execution(self):
        first = exchange(1, [("execute_r", {}, dict(execution_id="X01",
            cell_id="cell1", facts={"output": "long old R output " * 4500}))])
        middle = exchange(2, [("execute_r", {}, dict(execution_id="X02",
            cell_id="cell2", facts={"output": "recent R output"}))])
        last = exchange(3, [("load_skill", {}, {"body": "x" * 85000})])
        ctx = dict(phase="research", remaining_calls=3, history=[], evidence={"E01": dict(kind="finding", claim="Signal is higher in the target group.",
                                        execution_ids=["X01"])}, research_notes=[])
        diag = {}
        with patch.dict(os.environ, {}, clear=True):
            for hard, expected in ((131072, 48000), (90000, 36000)):
                view, kept, _ = prepare_context(ctx, {"exchanges": [first, middle, last]},
                    [{"name": "read_execution_output"}], 1_000_000, hard, 1024,
                    configured=True, diagnostics=diag)
                self.assertEqual(diag["soft_input_tokens"], expected)
                self.assertTrue(diag["soft_input_target_hit"])
                preview = json.loads(kept[0]["replies"][0]["result"]["content"])
                self.assertEqual(preview["output_preview"]["execution_id"], "X01")
                self.assertEqual(len(preview["facts"]["output"]), 240)
                self.assertEqual(view["evidence"], ctx["evidence"])
                self.assertNotIn("evidence_id", preview)

    def test_setting_defaults_to_a_ratio_and_accepts_override(self):
        for value, expected in (("0", 36_000), ("32000", 32_000), ("960000", 36_000)):
            with patch.dict(os.environ, {"BDA_RESEARCH_CONTEXT_SOFT_TOKENS": value,
                                        "BDA_MODEL_CONTEXT_TOKENS": "90000"}):
                self.assertEqual(context_limits()["research_context_soft_tokens"], expected)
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


class StableResearchPrefix(TestCase):
    def test_dynamic_research_state_follows_native_results(self):
        context = dict(phase="research", goal="Check", research_budget=4, remaining_calls=4, history=[])
        first = request_messages(context)
        native = exchange(1, [("execute_r", {}, {"text": "result"})])
        second = request_messages(dict(context, remaining_calls=3, evidence={"E01": {}},
                                       guides={"example": {"operations": {"op": "x"}}}), [native])
        self.assertEqual(first[0], second[0])
        self.assertNotIn("remaining_calls", json.loads(first[0]["content"]))
        self.assertEqual(second[-1]["content"][:-1], [native["replies"][0]["result"]])
        self.assertEqual(json.loads(second[-1]["content"][-1]["text"])["remaining_calls"], 3)
        self.assertEqual(len(native["replies"]), 1)
        retry = request_messages(dict(context, request_feedback="Retry"))
        self.assertEqual(retry[0], first[0])
        self.assertEqual(json.loads(retry[1]["content"]), {"request_feedback": "Retry"})
        summary = {"evidence": {"E01": {}}}
        self.assertEqual(json.loads(request_messages(summary)[0]["content"]), summary)


    def test_incremental_state_preserves_prefix_without_repeating_guides_on_clip(self):
        note = dict(record_id="N01", version=1, kind="finding", text="Initial finding")
        evidence = {"E01": {"execution_id": "X01"}}
        guides = {"s": {"operations": {"op": "signature"}}}
        objects = {"X01": {"operation": "op"}}
        context = dict(phase="research", goal="Check", remaining_calls=9, history=[],
                       research_notes=[note], evidence=evidence, guides=guides, objects=objects)
        sync = {}

        def send(active, **limits):
            nonlocal sync
            updated = {}
            view, kept, omitted = prepare_context(
                context, {"exchanges": active}, [{"name": "load_skill"}],
                limits.get("chars", 500_000), 131_072, 4096, configured=True,
                sync=sync, sync_update=updated,
            )
            sync = updated
            messages = request_messages(view, kept)
            block = messages[-1]["content"]
            return messages, json.loads(block[-1]["text"] if isinstance(block, list) else block), omitted

        first, state, _ = send([])
        self.assertEqual(state["remaining_calls"], 9)
        self.assertTrue(state["state_snapshot"])
        a = exchange(1, [("load_skill", {}, {"body": "documentation " * 800})])
        b = exchange(2, [("load_skill", {}, {"body": "small"})])
        c = exchange(3, [("load_skill", {}, {"body": "smaller"})])
        context["remaining_calls"] = 8
        context["evidence"] = {**evidence, "E02": {"execution_id": "X02"}}
        second, delta, _ = send([a])
        self.assertEqual(second[:len(first)], first)
        self.assertEqual(delta, {"remaining_calls": 8, "evidence": {"E02": {"execution_id": "X02"}}})
        context["remaining_calls"] = 7
        context["runtime_environment"] = {"version": "after lazy startup"}
        context["research_notes"] = [{**note, "version": 2, "text": "Updated finding"}]
        third, delta, _ = send([a, b])
        self.assertEqual(third[:len(second)], second)
        self.assertEqual(delta["research_notes"], context["research_notes"])
        self.assertEqual(delta["runtime_environment"], context["runtime_environment"])
        self.assertNotIn("guides", delta)
        context["remaining_calls"] = 6
        clipped, snapshot, omitted = send([a, b, c], chars=3500)
        self.assertEqual(omitted, 1)
        self.assertNotIn("state_snapshot", snapshot)
        self.assertNotIn("guides", snapshot)
        self.assertNotIn("objects", snapshot)
        self.assertEqual(snapshot["evidence"], {"E02": context["evidence"]["E02"]})
        self.assertEqual(snapshot["omitted_tool_exchanges"], 1)
        self.assertEqual(clipped[-2]["content"], c["blocks"])
        context["remaining_calls"] = 5
        d = exchange(4, [("load_skill", {}, {"body": "another"})])
        following, delta, omitted = send([a, b, c, d], chars=3500)
        self.assertEqual(omitted, 1)
        self.assertEqual(following[:len(clipped)], clipped)
        self.assertEqual(delta, {"remaining_calls": 5})

    def test_literature_prefix_stays_byte_stable_as_new_turns_arrive(self):
        ctx = dict(phase="research", goal="Test", remaining_calls=8, history=[],
                   evidence={}, research_notes=[])
        lit = exchange(1, [("read_literature", {}, dict(
            passage="source passage", paper_id="p", source_id="s", section="1", next_offset=14))])
        calls = [lit, exchange(2, [("write_research_notes", {}, {"record_id": "L01"})])]
        sync = {}
        sent = []
        for i in (1, 2):
            updated = {}
            view, active, _ = prepare_context(dict(ctx, remaining_calls=8-i),
                {"exchanges": calls[:i]}, [], 500_000, 100_000, 1024,
                configured=True, sync=sync, sync_update=updated)
            sent.append(request_messages(view, active))
            sync = updated
        self.assertEqual(json.dumps(sent[0], ensure_ascii=False),
                         json.dumps(sent[1][:len(sent[0])], ensure_ascii=False))
        self.assertIn("source passage", json.dumps(sent[1]))

    def test_soft_window_compacts_archived_success_but_retains_error_warning_and_recent(self):
        def result(turn, **facts):
            return exchange(turn, [("execute_r", {}, dict(execution_id=f"X{turn:02d}", cell_id=f"cell-{turn}",
                evidence_id=f"E{turn:02d}", facts=dict(output="x" * 16000, **facts)))])
        early, error, warning, fresh, latest = result(1), result(2), result(3, warnings=["Warning"]), result(4), result(5)
        error["replies"][0]["result"]["is_error"] = True
        source = [early, error, warning, fresh, latest]
        original = deepcopy(source)
        ctx = dict(phase="research", remaining_calls=5, history=[], evidence={}, research_notes=[])
        sync = {}
        tools = [{"name": "read_execution_output"}]
        view, active, _ = prepare_context(ctx, {"exchanges": source}, tools, 400_000, 100_000, 2048,
                                           configured=True, soft_tokens=18_000, sync={}, sync_update=sync)
        self.assertEqual(active[1:], source[1:])
        preview = json.loads(active[0]["replies"][0]["result"]["content"])
        self.assertEqual(preview["evidence_id"], "E01")
        self.assertEqual(len(preview["facts"]["output"]), 240)
        self.assertEqual(preview["output_preview"]["execution_id"], "X01")
        self.assertEqual(source, original)
        _, later, _ = prepare_context(ctx, {"exchanges": source}, tools, 400_000, 100_000, 2048,
                                       configured=True, soft_tokens=50_000, sync=sync)
        self.assertEqual(later, active)

    def test_calibrated_estimate_keeps_realistic_75000_token_replay(self):
        # 320K characters plus protocol and system text yields ~75K after
        # calibration. Reserve enough output capacity to expose the old cut.
        batches = [exchange(i, [("load_skill", {}, {"body": "x" * 12_800})])
                   for i in range(1, 26)]
        ctx = dict(phase="research", remaining_calls=10, history=[], research_notes=[], evidence={})
        diagnostics = {}
        view, kept, omitted = prepare_context(ctx, {"exchanges": batches}, [{"name": "load_skill"}],
                                              1_000_000, 131_072, 24_000, configured=True,
                                              sync={}, diagnostics=diagnostics, soft_tokens=125_000)
        self.assertIsNotNone(view)
        self.assertEqual(kept, batches)
        self.assertEqual(omitted, 0)
        self.assertEqual(diagnostics["limits_hit"], [])
        self.assertAlmostEqual(diagnostics["estimated_input_tokens"], 75_000, delta=4000)
        uncalibrated = {}
        prepare_context(ctx, {"exchanges": batches}, [{"name": "load_skill"}],
                        1_000_000, 131_072, 24_000, configured=True, diagnostics=uncalibrated)
        self.assertIn("tokens", uncalibrated["limits_hit"])

    def test_wire_audit_and_snapshot_accept_split_research_state(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from biodiscovery.core.model import append_model_trace

        native = exchange(1, [("execute_r", {}, {"text": "result"})])
        with TemporaryDirectory() as directory:
            root = Path(directory)
            events = []
            for turn in (2, 3):
                event = dict(turn=turn, kind="request", payload=dict(system="research", tools=[],
                    messages=request_messages(dict(phase="research", goal="audit", research_budget=4,
                                                   remaining_calls=4-turn), [native])))
                append_model_trace(root, event)
                events.append(event)
            self.assertEqual(events[0]["prompt_sha256"], events[1]["prompt_sha256"])
            self.assertGreater(events[0]["request_bytes"]["history"], 0)
