import tempfile
import unittest
from pathlib import Path

from biodiscovery.memory import Memory


class MemoryTest(unittest.TestCase):
    def test_recovery_revision_and_isolation(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "memory.sqlite"
            memory = Memory(path, "dataset-a", "run-a")
            key = memory.save_memory("evidence", {"observation": "fixture"}, ["fixture:1"])
            memory.db.close()
            memory = Memory(path, "dataset-a", "run-a")
            self.assertEqual(memory.search_memory("fixture")[0]["id"], key)
            memory.update_memory(key, {"status": "invalid"}, "fixture correction")
            self.assertEqual(memory.read_memory(key, 1)["status"], "active")
            self.assertEqual(memory.list_memory()[0]["status"], "invalid")
            memory.db.close()
            with self.assertRaises(ValueError):
                Memory(path, "dataset-b", "run-a")
