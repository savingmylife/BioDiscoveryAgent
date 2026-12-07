import json
import os
from pathlib import Path
import tempfile
import unittest

from biodiscovery.agent import run_study
from v2_tests.test_cli_integration import create_seurat_fixture
from v2_tests.test_workflow import Actions, action


@unittest.skipUnless(os.getenv("BDA_TEST_R_KERNEL"), "select a local R kernel")
class PseudobulkIntegration(unittest.TestCase):
    def test_sparse_aggregation_and_invalid_inputs(self):
        model = Actions([
            action("execute_r", purpose="Verify synthetic pseudobulk", code=r'''
x <- Matrix::sparseMatrix(i=c(1,2,1,2,1), j=c(1,1,2,3,4), x=1:5,
                          dimnames=list(c("gene1","gene2"), letters[1:4]))
m <- data.frame(id=c("d","b","a","c"), u=factor(c("A","A:B","A","A:B")),
                v=c("B:C","C","B:C","C"))
pb <- bda_pseudobulk(x, m, c("u","v"), cell_id="id")
stopifnot(inherits(pb$counts,"sparseMatrix"),
          identical(rownames(pb$metadata), colnames(pb$counts)),
          identical(as.character(pb$metadata$u), c("A","A:B")),
          identical(as.numeric(pb$counts[,1]), c(6,2)),
          identical(as.numeric(pb$counts[,2]), c(3,4)),
          identical(unname(pb$diagnostics$cells_per_aggregate), c(2L,2L)),
          pb$diagnostics$metadata_reordered, pb$diagnostics$total_counts==15)
rownames(m) <- m$id
stopifnot(all(bda_pseudobulk(as.matrix(x),m,c("u","v"))$counts == pb$counts))
reject <- function(expr, text) {
  result <- tryCatch({force(expr); ""}, error=conditionMessage)
  stopifnot(grepl(text,result,fixed=TRUE))
}
bad <- m; bad$id[1] <- bad$id[2]
reject(bda_pseudobulk(x,bad,"u","id"), "unique")
reject(bda_pseudobulk(x,m[-1,],"u"), "exactly match")
reject(bda_pseudobulk(t(x),m,"u"), "exactly match")
bad <- m; bad$u[1] <- NA
reject(bda_pseudobulk(x,bad,"u"), "complete")
bad <- x; bad[1,1] <- 0.5
reject(bda_pseudobulk(bad,m,"u"), "integer-valued")
bad <- x; bad[1,1] <- -1
reject(bda_pseudobulk(bad,m,"u"), "nonnegative")
cat("pseudobulk checks passed")
'''),
            action("execute_r", purpose="Reuse retained aggregate",
                   code='total <- sum(pb$counts); stopifnot(total == 15); cat("retained counts:", total)'),
            action("propose_finish", status="INSUFFICIENT_DATA", outcome="UNRESOLVED",
                   interpretation="Synthetic check.", limitations="No research inference."),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "fixture.rds"
            kernel = os.environ["BDA_TEST_R_KERNEL"]
            create_seurat_fixture(data, kernel)
            report = run_study(data, root/"run", "Check aggregation", {}, model,
                               mode="reviewed", kernel=kernel, approve=lambda *_: True, budget=3)
        self.assertEqual(report["status"], "INSUFFICIENT_DATA", report["reason"])
        for i, text in ((1, "pseudobulk checks passed"), (2, "retained counts: 15")):
            reply = model.turns[i][2]["result"]
            self.assertFalse(reply["is_error"], reply["content"])
            self.assertIn(text, json.loads(reply["content"])["facts"]["output"])
