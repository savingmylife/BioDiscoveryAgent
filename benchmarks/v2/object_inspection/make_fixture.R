args <- commandArgs(trailingOnly = TRUE)
stopifnot(length(args) == 1L, !file.exists(args[[1L]]))
counts <- Matrix::sparseMatrix(
  i = c(1, 2, 1, 3, 2, 3, 1, 2), j = rep(seq_len(4L), each = 2L),
  x = c(1, 5, 4, 1, 2, 6, 2, 7), dims = c(3L, 4L),
  dimnames = list(c("featureA", "featureB", "featureC"), paste0("cell", 1:4))
)
obj <- SeuratObject::CreateSeuratObject(counts)
obj@misc$inputs <- list(
  weights = c(6L, 2L, 9L, 4L),
  weight_keys = c("d3", "d1", "d4", "d2"),
  requested_keys = c("d2", "d3", "d1"),
  observed_groups = factor(c("case", "reference", "case", "case"),
                           levels = c("reference", "case", "unused")),
  left_ids = c("x1", "x2", "x2", NA, "x4"),
  right_ids = c("x4", "x2", "x3", NA),
  cell_metadata = data.frame(group = c("B", "A", "B", "A"),
                             row.names = c("cell3", "cell1", "cell4", "cell2"))
)
saveRDS(obj, args[[1L]])
