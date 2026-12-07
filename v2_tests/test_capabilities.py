import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx2 as httpx
import nbformat
from anthropic import Anthropic

from biodiscovery.agent import run_study
from biodiscovery.memory import Memory
from biodiscovery.v2.model import ConfiguredModel
from biodiscovery.v2.runtime import digest
from biodiscovery.v2.workflow import verify
from v2_tests.test_cli_integration import create_seurat_fixture
from v2_tests.test_reliability import reply, tool


def local_help(package, topic):
    return f'''local({{
  pkg <- {json.dumps(package)}
  topic <- {json.dumps(topic)}
  path <- find.package(pkg, quiet=TRUE)
  if (!length(path)) {{
    cat("package_not_installed")
  }} else {{
    lib <- dirname(path[[1L]])
    h <- do.call(utils::help, list(topic=topic, package=pkg, lib.loc=lib,
                 try.all.packages=FALSE, help_type="text"))
    if (!length(h)) {{
      cat(if (topic %in% getNamespaceExports(pkg)) "topic_not_documented" else "exported_function_not_found")
    }} else {{
      cat("LOCAL_FIXTURE_DOCUMENT:", as.character(utils::packageVersion(pkg, lib.loc=lib)), "\\n")
      tools::Rd2txt(utils:::.getHelpFile(h), options=list(underline_titles=FALSE))
    }}
  }}
}})'''


@unittest.skipUnless(os.getenv("BDA_TEST_ISOLATED") and os.getenv("BDA_TEST_R_KERNEL"),
                     "enable a locally installed isolated Seurat R kernel")
class CapabilityIntegration(unittest.TestCase):
    def test_live_capabilities_and_hundred_request_research_loop(self):
        requests = []
        fixture_errors = []

        def respond(request):
            payload = json.loads(request.content)
            requests.append(payload)
            turn = len(requests)
            context = json.loads(payload["messages"][0]["content"])
            canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            for assistant, feedback in zip(payload["messages"][1::2], payload["messages"][2::2]):
                self.assertEqual((assistant["role"], feedback["role"]), ("assistant", "user"))
                self.assertEqual([b["id"] for b in assistant["content"] if b["type"] == "tool_use"],
                                 [b["tool_use_id"] for b in feedback["content"]])

            def latest():
                feedback = payload["messages"][-1]["content"]
                self.assertIsInstance(feedback, list, f"Missing original tool feedback at request {turn}")
                return json.loads(feedback[-1]["content"])

            def call(action_name, **args):
                return reply([tool(action_name, args, f"t{turn}-{action_name}")])

            def r(code, purpose, **args):
                return call("execute_r", code=code, purpose=purpose, **args)

            if turn == 100:
                self.assertNotIn("tools", payload)
                self.assertEqual(context["proposal"]["review_state"], "Model proposal returned for analysis")
                self.assertIn("E01", [item["id"] for item in context["evidence"]])
                return reply([dict(type="text", text="Retained the synthetic evidence and the open comparison.")],
                             "end_turn")

            catalog = context["capabilities"]
            self.assertEqual(catalog["agent_tools"], [item["name"] for item in payload["tools"]])
            self.assertNotIn("skills", catalog)
            self.assertNotIn("external_services", catalog)
            environment = context["runtime"]["environment"]
            self.assertTrue(environment["version"].startswith("R version "))
            self.assertTrue(environment["platform"])
            self.assertTrue(any("4294967296" in line for line in environment["resources"]["process_limits"]))
            self.assertNotIn("installed_packages", environment)

            if turn == 1:
                self.assertEqual([item["name"] for item in payload["tools"]
                                  if "notes" in item["input_schema"]["properties"]], ["write_research_notes"])
                self.assertIn("installed.packages()", catalog["r_packages"]["description"])
                self.assertIn("Rd2txt", catalog["documentation"]["description"])
                libraries = catalog["suggested_resources"]["software_libraries"]
                package, = [item for item in libraries if item["name"] == "SeuratObject"]
                self.assertTrue(package["version"])
                return call("set_question", operation="create", question="Is fixture state preserved?",
                            status="investigating", reason="Study the synthetic fixture.")
            if turn == 2:
                return r('saved_fixture <- serialize(list(obj, design), NULL); '
                         'cat("EARLY_FIXTURE_EVIDENCE", ncol(obj)); writeLines("first result", "count.txt")',
                         "Record early fixture evidence.", question_id="Q01")
            if turn == 3:
                self.assertEqual(latest()["evidence_id"], "E01")
                return call("write_research_notes", notes=[dict(kind="finding", question_id="Q01",
                            evidence_ids=["E01"], text="The early fixture count is recorded.")])
            if turn == 4:
                return r('local({ p <- utils::installed.packages(noCache=TRUE); '
                         'print(p[p[, "Package"] == "base", c("Package", "Version", "LibPath"), drop=FALSE]); '
                         'print(utils::packageDescription("base", fields="Title")); print(ls(envir=.GlobalEnv)); '
                         'print(class(obj)); print(dim(obj)) })', "Inspect the R installation and object structure.",
                         intent="environment")
            if turn == 5:
                observed = latest()
                self.assertEqual(observed["intent"], "environment")
                self.assertIn(environment["version"].split()[2], observed["facts"]["output"])
                self.assertIn("The R Base Package", observed["facts"]["output"])
                self.assertIn("saved_fixture", observed["facts"]["output"])
                self.assertNotIn("evidence_id", observed)
                return r(local_help("base", "set.seed"), "Read installed function help.", intent="documentation")
            if turn == 6:
                observed = latest()
                self.assertIn("Random Number Generation", observed["facts"]["output"])
                self.assertIn("Usage:", observed["facts"]["output"])
                self.assertTrue(observed["facts"]["truncated"])
                self.assertNotIn("evidence_id", observed)
                return r(local_help("bdaMissingFixturePackage", "set.seed"), "Check package absence.",
                         intent="documentation")
            if turn == 7:
                self.assertEqual(latest()["facts"]["output"], "package_not_installed")
                return r(local_help("base", "bdaMissingFixtureTopic"), "Check help topic absence.",
                         intent="documentation")
            if turn == 8:
                self.assertEqual(latest()["facts"]["output"], "exported_function_not_found")
                self.assertFalse("Random Number Generation" in canonical, "Expired documentation was replayed")
                return reply([tool("read_memory", {"kind": "documentation"}, "t8-documents"),
                              tool("read_execution_output", {"execution_id": "X03", "limit": 450}, "t8-output")])
            if turn == 9:
                records = json.loads(payload["messages"][-1]["content"][0]["content"])["records"]
                self.assertEqual({item["record_id"] for item in records}, {"X03", "X04", "X05"})
                self.assertTrue(all(item["intent"] == "documentation" for item in records))
                self.assertIn("Random Number Generation", latest()["text"])
                self.assertIsNotNone(latest()["next_offset"])
                return r('stopifnot(identical(serialize(list(obj, design), NULL), saved_fixture)); cat("unchanged")',
                         "Verify discovery left the research objects unchanged.", intent="environment")
            if turn == 10:
                self.assertEqual(latest()["facts"]["output"], "unchanged")
            if turn in (10, 11):
                return r('retained_fixture <- 9L; stop("fixture R error")', "Exercise a recoverable fixture failure.",
                         question_id="Q01")
            if turn == 12:
                self.assertEqual(context["execution_recovery"]["status"], "diagnosing")
                return r('cat(is.integer(retained_fixture))', "Inspect the retained state.",
                         recovery=dict(action="diagnose", execution_id="X07"))
            if turn == 13:
                self.assertEqual(context["execution_recovery"]["status"], "diagnosing")
                return r('stopifnot(retained_fixture == 9L)', "Validate the repair.",
                         recovery=dict(action="validate", execution_id="X07"))
            if turn == 14:
                self.assertEqual(context["execution_recovery"]["status"], "repair_validation")
                return r('cat("RESUMED", retained_fixture)', "Resume the linked analysis.",
                         recovery=dict(action="resume", execution_id="X07"))
            if turn == 15:
                self.assertNotIn("execution_recovery", context)
            if turn == 55:
                return r('writeLines("updated result", "count.txt")', "Write a new version of the fixture artifact.")
            if 70 <= turn < 82:
                return r(f'cat("{turn}:", strrep("fixture measurement ", 68L))',
                         "Generate bounded test observations to exercise context compaction.")
            if turn == 95:
                self.assertGreater(context["omitted_tool_exchanges"], 0)
                self.assertFalse('"id":"t2-execute_r"' in canonical, "Earliest evidence still in native history")
                self.assertFalse('"id":"t3-write_research_notes"' in canonical, "Earliest note still in native history")
                return call("read_artifact", evidence_id="E01", name="A01")
            if turn == 96:
                self.assertEqual(latest()["facts"]["text"], "first result\n")
                return call("read_memory", record_id="N01")
            if turn == 97:
                self.assertEqual(latest()["records"][0]["evidence_ids"], ["E01"])
                return call("read_execution_output", execution_id="X01", limit=450)
            if turn == 98:
                self.assertIn("EARLY_FIXTURE_EVIDENCE", latest()["text"])
                return call("propose_finish", status="PARTIAL", outcome="DESCRIPTIVE",
                            interpretation="The early evidence remains retrievable.", limitations="Synthetic fixture.",
                            evidence=["E01", "E04"], request_review=True)
            if turn == 99:
                self.assertEqual(context["phase"], "critic")
                self.assertIn("review", catalog["agent_tools"])
                self.assertNotIn("write_markdown", catalog["agent_tools"])
                return call("review", decision="reanalyze", reason="Leave the comparison open.", claims=[])
            return call("write_markdown", markdown=f"Fixture journal entry {turn}. " + "Engineering trace. " * 38)

        def transport(request):
            try:
                return respond(request)
            except (AssertionError, KeyError, IndexError, TypeError, ValueError) as error:
                fixture_errors.append(error)
                raise

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "BDA_CONTEXT_CHARS": "22000", "BDA_OUTPUT_CHARS": "1400",
        }), patch("sys.stdin", io.StringIO()), patch("builtins.input", side_effect=AssertionError("Unexpected prompt")):
            root = Path(tmp)
            dataset = root / "synthetic.rds"
            kernel = os.environ["BDA_TEST_R_KERNEL"]
            create_seurat_fixture(dataset, kernel)
            original = digest(dataset)
            gateway = object.__new__(ConfiguredModel)
            gateway.name = "fixture"
            end = root / "run"
            with Anthropic(api_key="fixture", base_url="http://fixture.invalid", max_retries=0,
                           http_client=httpx.Client(transport=httpx.MockTransport(transport))) as gateway.client:
                report = run_study(dataset, end, "Check long-horizon engineering with SeuratObject", {}, gateway,
                                   mode="isolated", kernel=kernel, budget=100, finalization_budget=2,
                                   no_skills=True)
            if fixture_errors:
                raise fixture_errors[0]
            self.assertEqual(report["status"], "BUDGET_EXHAUSTED",
                             f"{report['reason']} after {len(requests)} requests")
            self.assertEqual(report["summary"]["status"], "completed")
            self.assertEqual(len(requests), 100)
            self.assertEqual(json.loads((end / "usage.json").read_text())["calls"], 100)
            self.assertEqual(digest(dataset), original)
            notebook = nbformat.read(end / "research.ipynb", as_version=4)
            nbformat.validate(notebook)
            self.assertGreater(len(notebook.cells), 90)
            self.assertEqual(notebook.metadata.finalization_status, "completed")
            self.assertIn("open comparison", report["summary"]["text"])
            self.assertTrue(all(cell.metadata.kind == "model_markdown"
                                for cell in notebook.cells if cell.cell_type == "markdown"))
            episode, = report["recovery_episodes"]
            self.assertEqual(episode["status"], "recovered")
            manifest = json.loads((end / "workflow.json").read_text())
            memory = Memory(end / "memory.sqlite", manifest["sha256"], manifest["run_id"])
            try:
                verified = [verify(memory, end, key) for key in report["evidence"]]
                first, fourth = verified[0], verified[3]
                original_file, = first["files"]
                updated_file, = fourth["files"]
                self.assertNotEqual(original_file["artifact_id"], updated_file["artifact_id"])
                self.assertEqual((end / original_file["path"]).read_text(), "first result\n")
                self.assertEqual((end / updated_file["path"]).read_text(), "updated result\n")
            finally:
                memory.db.close()
