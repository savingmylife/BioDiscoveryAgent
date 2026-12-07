import json
import unittest

from biodiscovery.v2.context import prepare_context


class ResearchReplayTest(unittest.TestCase):
    def test_archived_bulk_is_referenced_and_recent_or_unarchived_feedback_survives(self):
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
        context = dict(phase="research", history=[], questions={}, evidence={}, research_notes=[])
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
        context = dict(phase="research", history=[], questions={}, evidence={}, research_notes=[])
        call = dict(type="tool_use", id="x", name="execute_r", input={})
        result = dict(type="tool_result", tool_use_id="x", is_error=True,
                      content=json.dumps(dict(error="Bad alignment " * 200)))
        exchange = dict(turn=1, blocks=[call], replies=[dict(call=call, result=result)])
        candidate, kept, omitted = prepare_context(
            context, dict(calls=3, exchanges=[exchange]), [], 1000, 65000, 100, configured=True)
        self.assertIsNone(candidate)
        self.assertEqual(kept, [exchange])
        self.assertEqual(omitted, 0)
