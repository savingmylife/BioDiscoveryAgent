import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from anthropic import Anthropic
import httpx2 as httpx
import nbformat

from biodiscovery.agent import run_study
from biodiscovery.v2.model import ConfiguredModel
from v2_tests.test_cli_integration import create_seurat_fixture
from v2_tests.test_reliability import reply, tool


@unittest.skipUnless(os.getenv("BDA_TEST_ISOLATED") and os.getenv("BDA_TEST_R_KERNEL"),
                     "enable a locally installed isolated Seurat R kernel")
class ObjectInspectionIntegration(unittest.TestCase):
    def test_current_and_historical_object_structure(self):
        requests = []
        observations = {}
        errors = []

        def respond(payload, turn):
            ctx = json.loads(payload["messages"][0]["content"])

            def action(name, **args):
                return reply([tool(name, args, f"t{turn}-{name}")])

            def r(code, intent="environment"):
                return action("execute_r", code=code, purpose="Exercise the synthetic session.", intent=intent)

            def latest():
                return json.loads(payload["messages"][-1]["content"][-1]["content"])

            def summaries(output):
                rows = [json.loads(line) for line in output.splitlines() if line.startswith("{")]
                self.assertTrue(rows)
                self.assertTrue(all("observed_at_utc" in row and "validity" in row for row in rows))
                self.assertTrue(all(len(line.encode()) <= 6144 for line in output.splitlines() if line.startswith("{")))
                self.assertNotIn("private_axis_value", output)
                return rows

            if turn == 1:
                self.assertIn("bda_inspect", ctx["capabilities"]["r_packages"]["description"])
                return r("""
named <- c(private_axis_value=10, other=20)
plain <- c(10,20)
f <- factor(c("B","A","B"))
chr <- as.character(f)
md <- data.frame(group=f, label=chr)
wide_col <- structure(1L, class=rep(strrep("x",64),16))
wide <- structure(rep(list(wide_col),16), class="data.frame",
                  names=paste0("col",1:16), row.names=1L)
sp <- Matrix::sparseMatrix(i=c(1,2), j=c(1,3), x=c(2,4), dims=c(2,3),
                           dimnames=list(c("private_axis_value","f2"), c("c1","c2","c3")))
fn <- function() NULL
makeActiveBinding("sentinel", function() stop("active binding evaluated"), .GlobalEnv)
if (requireNamespace("SingleCellExperiment", quietly=TRUE))
  sce <- SingleCellExperiment::SingleCellExperiment(assays=list(counts=sp))
""")
            if turn == 2:
                return r("""
for (binding in c("named","plain","f","chr","sp","md","wide","obj","sce","fn","sentinel"))
  bda_inspect(binding)
""")
            if turn == 3:
                historical = latest()
                self.assertEqual(historical["execution_id"], "X02")
                self.assertEqual(historical["intent"], "environment")
                rows = {row["binding"]: row for row in summaries(historical["facts"]["output"])}
                observations["historical"] = rows["named"]
                self.assertTrue(rows["named"]["names"]["present"])
                self.assertFalse(rows["plain"]["names"]["present"])
                self.assertEqual(rows["f"]["factor_levels"], 2)
                self.assertEqual(rows["f"]["typeof"], "integer")
                self.assertEqual(rows["chr"]["typeof"], "character")
                self.assertEqual(rows["sp"]["dim"], [2, 3])
                self.assertTrue(rows["sp"]["sparse"])
                self.assertEqual(rows["sp"]["colnames"]["length"], 3)
                self.assertEqual(rows["md"]["columns"]["shown"][0]["name"], "group")
                self.assertEqual(rows["md"]["columns"]["shown"][0]["factor_levels"], 2)
                self.assertIn("exceeded", rows["wide"]["omitted"])
                self.assertIn("RNA", rows["obj"]["container"]["assays"]["shown"])
                if rows["sce"]["exists"]:
                    self.assertIn("counts", rows["sce"]["container"]["assays"]["shown"])
                self.assertEqual(rows["fn"]["status"], "unsupported_structure")
                self.assertEqual(rows["sentinel"]["status"], "active_binding_not_evaluated")
                return r('named <- c(1,2,3); rm(plain); stop("synthetic error after assignment")', "exploration")
            if turn == 4:
                self.assertEqual(latest()["status"], "code_error")
                return action("read_notebook", limit=1)
            if turn == 5:
                for assistant, feedback in zip(payload["messages"][1::2], payload["messages"][2::2]):
                    self.assertEqual([block["id"] for block in assistant["content"] if block["type"] == "tool_use"],
                                     [block["tool_use_id"] for block in feedback["content"]])
                historical, = [json.loads(block["content"]) for message in payload["messages"][2::2]
                               for block in message["content"] if block["tool_use_id"] == "t2-execute_r"]
                self.assertNotIn("output", historical["facts"])
                self.assertEqual(historical["replay"], dict(
                    status="historical_reference", read_original=[
                        dict(tool="read_execution_output", execution_id="X02", offset=0)]))
                return r("""
bda_inspect("named")
bda_inspect("plain")
bda_check_keys(c("c2","c1"), c("c1","c2"))
bda_check_keys(c("private_axis_value", NA, "c2","c2"), c("c2","outside","c2"))
bda_check_keys(1:2, c("1","2"))
""")
            if turn == 6:
                current = latest()
                self.assertEqual(current["execution_id"], "X04")
                rows = summaries(current["facts"]["output"])
                self.assertEqual(rows[0]["length"], 3)
                self.assertFalse(rows[0]["names"]["present"])
                self.assertFalse(rows[1]["exists"])
                self.assertTrue(rows[2]["set_equal"])
                self.assertFalse(rows[2]["order_equal"])
                self.assertTrue(rows[2]["safe_one_to_one_alignment"])
                self.assertEqual(rows[3]["left"]["missing"], 1)
                self.assertEqual(rows[3]["left"]["duplicates"], 1)
                self.assertEqual(rows[3]["left"]["matched"], 2)
                self.assertAlmostEqual(rows[3]["right"]["match_fraction"], 2 / 3)
                self.assertFalse(rows[3]["safe_one_to_one_alignment"])
                self.assertEqual(rows[3]["relationship"], "duplicates_on_both_sides")
                self.assertEqual(rows[4]["status"], "unsupported_or_incompatible_key_types")
                return action("read_memory", kind="environment", limit=10)
            if turn == 7:
                self.assertIn("X02", [row["record_id"] for row in latest()["records"]])
                return action("read_execution_output", execution_id="X02")
            if turn == 8:
                original = latest()
                self.assertEqual(original["execution_id"], "X02")
                self.assertEqual(original["observation_scope"], "at_execution")
                self.assertEqual(summaries(original["text"])[0], observations["historical"])
                return action("propose_finish", status="INSUFFICIENT_DATA", outcome="UNRESOLVED",
                              interpretation="Technical observations only.", limitations="Synthetic fixture.")
            self.fail("Unexpected extra request")

        def transport(request):
            payload = json.loads(request.content)
            requests.append(payload)
            try:
                return respond(payload, len(requests))
            except Exception as exc:
                errors.append(exc)
                raise

        with tempfile.TemporaryDirectory() as tmp, patch("sys.stdin", io.StringIO()):
            root = Path(tmp)
            data = root / "fixture.rds"
            kernel = os.environ["BDA_TEST_R_KERNEL"]
            create_seurat_fixture(data, kernel)
            model = object.__new__(ConfiguredModel)
            model.name = "offline-object-inspection"
            with Anthropic(api_key="fixture", base_url="http://fixture.invalid", max_retries=0,
                           http_client=httpx.Client(transport=httpx.MockTransport(transport))) as model.client:
                report = run_study(data, root / "run", "Check object inspection", {}, model, mode="isolated",
                                   kernel=kernel, budget=8, finalization_budget=0, no_skills=True)
            if errors:
                raise errors[0]
            self.assertEqual(report["status"], "INSUFFICIENT_DATA", report["reason"])
            self.assertEqual(len(requests), 8)
            self.assertFalse(report["evidence"])
            book = nbformat.read(root / "run/research.ipynb", as_version=4)
            nbformat.validate(book)
            self.assertEqual(book.metadata.scientific_review, "unreviewed")
