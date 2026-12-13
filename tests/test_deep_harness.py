import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch


@skipUnless(importlib.util.find_spec("deepagents"), "requires optional Deep Agents environment")
class DeepHarnessTest(TestCase):
    def test_native_todos_and_science_dispatch_respect_request_budget(self):
        from anthropic.types import Message
        from biodiscovery.deep_harness import run_deep_harness

        calls = []
        state = {"calls": 0, "usage": [], "evidence": []}

        def send(payload, audit):
            calls.append(payload)
            names = {tool["name"] for tool in payload["tools"]}
            self.assertIn("write_todos", names)
            self.assertIn("read_file", names)
            self.assertFalse(names & {"ls", "glob", "grep", "edit_file", "write_file", "task"})
            if len(calls) == 1:
                name, args = "write_todos", {"todos": [{"content": "Verify evidence", "status": "in_progress"}]}
            else:
                name, args = "finish", {}
            response = Message(id=f"message-{len(calls)}", type="message", role="assistant", model="offline",
                               content=[dict(type="tool_use", id=f"toolu_{len(calls)}", name=name, input=args)],
                               stop_reason="tool_use", usage={"input_tokens": 3, "output_tokens": 2})
            audit("request", payload)
            audit("response", response.model_dump(mode="json"))
            return response

        def execute(study, call):
            self.assertEqual(call["name"], "finish")
            study["status"] = "COMPLETED"
            return {"result": {"content": "Verified", "is_error": False}}

        port = SimpleNamespace(tools=[dict(name="finish", description="Finish research",
                                          input_schema={"type": "object", "properties": {}})],
                               execute=execute)
        manifest = dict(goal="Offline wiring test", design={}, background="", constraints="", budget=2,
                        finalization_budget=0, model_limits=dict(output_tokens=1024, max_output_tokens=2048,
                                                                context_tokens=65536))
        provider = SimpleNamespace(name="offline-provider", _request=send)
        with TemporaryDirectory() as directory, patch("biodiscovery.deep_harness.build_scientific_session",
                                                      return_value=port):
            root = Path(directory)
            (root / "prompts").mkdir()
            run_deep_harness(manifest, root, provider, SimpleNamespace(notebook=Mock()), None, None, state)
            self.assertIn('"kind": "todos"', (root / "model_turns.jsonl").read_text())
        self.assertEqual(state["status"], "COMPLETED")
        self.assertEqual(state["calls"], 2)
        self.assertEqual(len(state["usage"]), 2)


class PromptSnapshotTest(TestCase):
    def test_snapshot_accepts_native_compaction_prompt(self):
        from biodiscovery.core.prompts import snapshot_prompt

        with TemporaryDirectory() as directory:
            root = Path(directory)
            digest = snapshot_prompt(root, {"messages": [{"role": "user", "content": "Summarize this research."}]})
            self.assertTrue((root / f"{digest}.json").is_file())
