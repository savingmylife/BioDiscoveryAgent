import json
import unittest
from copy import deepcopy

from biodiscovery.v2.context import estimate_request_tokens, prepare_context
from biodiscovery.v2.model import exchange_messages, request_messages, research_system_prompt


def exchange(turn, name, data, *, image=False, error=False, args=None):
    call = dict(id=f"call{turn}", type="tool_use", name=name, input=args or {})
    content = json.dumps(data)
    if image:
        content = [dict(type="text", text=content),
                   dict(type="image", source=dict(type="base64", data="eA==", media_type="image/png"))]
    result = dict(type="tool_result", is_error=error, tool_use_id=call["id"], content=content)
    return dict(turn=turn, blocks=[call], replies=[dict(call=call, result=result)])


def output(n, text):
    return dict(status="completed", cell_id=f"c{n}", execution_id=f"X{n:02}",
                evidence_id=f"E{n:02}", facts=dict(output=text))


def research_context(**fields):
    return dict(dict(phase="research", history=[], questions={}, evidence={}, research_notes=[]), **fields)


class ResearchReplayTest(unittest.TestCase):
    def test_archived_bulk_is_referenced_and_recent_or_unarchived_feedback_survives(self):
        bulk = "A measured result. " * 300
        old = output(1, bulk)
        old["attached_image"] = dict(artifact_id="A01", name="plot.png")
        records = [
            exchange(1, "execute_r", old, image=True),
            exchange(2, "execute_r", dict(status="completed"), image=True),
            exchange(3, "execute_r", output(3, bulk + "Warning: unreliable fit")),
            exchange(4, "execute_r", dict(status="code_error", error="Inspect alignment"), error=True),
            exchange(5, "load_skill", dict(body=bulk, resources=[]), args=dict(name="guide")),
            exchange(6, "read_r_documentation", output(6, bulk)),
            exchange(8, "execute_r", output(8, bulk)),
        ]
        records[5]["discovery_only"] = True
        context = research_context()
        tools = [dict(name=name) for name in ("execute_r", "read_execution_output", "read_artifact",
                                             "read_skill_resource", "read_r_documentation")]
        _, replay, _ = prepare_context(context, dict(calls=8, exchanges=records), tools, 100000, 65000,
                                       100, configured=True)
        for index in (1, 2, 3, 6):
            self.assertEqual(replay[index], records[index])
        for index in (0, 4, 5):
            result = replay[index]["replies"][0]["result"]
            self.assertEqual(result["tool_use_id"], replay[index]["blocks"][0]["id"])
            self.assertEqual(json.loads(result["content"])["replay"]["status"], "historical_preview")
        first = json.loads(replay[0]["replies"][0]["result"]["content"])
        self.assertIn(dict(tool="read_artifact", evidence_id="E01", name="plot.png"),
                      first["replay"]["read_original"])
        self.assertEqual(records[0]["replies"][0]["result"]["content"][1]["type"], "image")

    def test_budget_does_not_silently_discard_unarchived_execution_error(self):
        failure = exchange(1, "execute_r", dict(error="Bad alignment " * 200), error=True)
        candidate, kept, omitted = prepare_context(
            research_context(), dict(calls=3, exchanges=[failure]), [], 1000, 65000, 100, configured=True)
        self.assertIsNone(candidate)
        self.assertEqual(kept, [failure])
        self.assertEqual(omitted, 0)

    def test_research_results_and_latest_exchange_outlive_technical_history(self):
        error = dict(output(2, "e" * 2000), status="code_error", error="Fixture failed")
        latest = exchange(3, "execute_r", output(3, "m" * 1800))
        current = exchange(4, "read_memory", dict(records=[]))
        history = [dict(call_id="call2", action="execute_r", execution_id="X02",
                        error=True, message="Fixture failed")]
        records = [exchange(1, "execute_r", dict(output(1, "t" * 2500), intent="environment")),
                   exchange(2, "execute_r", error, error=True), latest, current]
        original = deepcopy(records)
        tools = [dict(name=name) for name in ("execute_r", "read_execution_output", "read_memory")]
        for char_limit in (3200, 1900):
            with self.subTest(char_limit=char_limit):
                candidate, kept, omitted = prepare_context(
                    research_context(history=history), dict(calls=12, exchanges=records),
                    tools, char_limit, 65000, 100, configured=True)
                self.assertEqual([item["turn"] for item in kept], [3, 4])
                self.assertEqual(omitted, 2)
                self.assertEqual(candidate["history"][0]["message"], "Fixture failed")
                if char_limit == 3200:
                    self.assertEqual(kept, [latest, current])
                else:
                    body = json.loads(kept[0]["replies"][0]["result"]["content"])
                    self.assertTrue(body["facts"]["truncated"])
                    self.assertEqual(body["replay"]["status"], "historical_preview")
                    self.assertEqual(body["replay"]["read_original"],
                                     [dict(tool="read_execution_output", execution_id="X03", offset=0)])
                feedback = [message for item in kept for message in exchange_messages(item)]
                self.assertLessEqual(
                    len(json.dumps([candidate, tools, feedback], ensure_ascii=False, separators=(",", ":"))),
                    char_limit)
                self.assertLessEqual(estimate_request_tokens(
                    research_system_prompt("research", tools), tools, request_messages(candidate, kept)) + 100, 65000)
                self.assertEqual(records, original)

    def test_execution_pages_deduplicate_by_source_and_actual_coverage(self):
        def page(turn, offset, text, *, source="transcript"):
            return exchange(turn, "read_execution_output", dict(
                execution_id="X01", cell_id="c1", status="completed", output_source=source, offset=offset,
                offset_unit="characters", text=text, next_offset=offset + len(text), truncated=True))

        records = [
            page(1, 1000, "a" * 1200),                       # exactly repeated
            page(2, 1800, "a" * 400 + "b" * 400),            # covered by the union of pages 3 and 4
            page(3, 1000, "a" * 1200),
            page(4, 2200, "b" * 1200),
            page(5, 1000, "a" * 1200, source="artifact"),    # same offset and text, different source
            page(6, 3000, "b" * 400 + "c" * 400),            # overlap without full coverage
            page(7, 1250, "a" * 250),                        # duplicate inside a mixed batch
            exchange(8, "read_memory", dict(records=[])),
        ]
        extra = exchange(9, "read_artifact", dict(evidence_id="E01", facts=dict(text="Another result.")))
        records[6]["blocks"].extend(extra["blocks"])
        records[6]["replies"].extend(extra["replies"])
        original = deepcopy(records)
        tools = [dict(name=name) for name in ("read_execution_output", "read_memory", "read_artifact")]
        _, kept, omitted = prepare_context(research_context(), dict(calls=15, exchanges=records),
                                           tools, 42000, 65000, 100, configured=True)
        self.assertEqual(kept, records[2:])
        self.assertEqual(omitted, 2)
        self.assertEqual(records, original)
        messages = request_messages({}, kept)[1:]
        for assistant, user in zip(messages[::2], messages[1::2]):
            self.assertEqual([block["id"] for block in assistant["content"]],
                             [block["tool_use_id"] for block in user["content"]])

        candidate, kept, omitted = prepare_context(
            research_context(), dict(calls=15, exchanges=[records[3], records[-1]]),
            tools, 1650, 65000, 100, configured=True)
        self.assertIsNotNone(candidate)
        self.assertEqual(omitted, 0)
        preview = json.loads(kept[0]["replies"][0]["result"]["content"])
        self.assertEqual((preview["offset"], preview["next_offset"], preview["output_source"]),
                         (2200, 2680, "transcript"))
        self.assertEqual(preview["replay"]["read_original"][0]["offset"], 2200)
