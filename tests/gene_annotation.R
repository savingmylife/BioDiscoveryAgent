# Verify annotation compatibility and the reusable mapping contract.
root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
for (relative in c("single-cell-visualization/scripts/common.R", "functional-enrichment/scripts/genes.R")) {
  path <- file.path(root, relative)
  if (!file.exists(path)) path <- Sys.glob(file.path(root, "*", relative))
  stopifnot(length(path) == 1L)
  source(path)
}
human <- map_gene_ids(c("ENSG00000141510.8", "no-match"), "ENSEMBL", "SYMBOL")
mouse <- map_gene_ids("ENSMUSG00000059552", "ENSEMBL", "SYMBOL", species = "mouse")
stopifnot(identical(unname(mapped_gene_ids(human)), c("TP53", NA_character_)),
          identical(unname(mapped_gene_ids(mouse)), "Trp53"),
          "ORGDBVERSION" %in% human$metadata$name, "ORGDBVERSION" %in% mouse$metadata$name)

# Use a fixed mapping to test collisions independently of upstream annotation releases.
ids <- c("a", "b", "c", "d", "e", "e.2", "f")
targets <- c("A", "A", NA, NA, "E", "E", "F")
mapping <- list(table = data.frame(input_id = ids, key = c("a", "b", "c", "d", "e", "e", "f"),
  target_id = targets, status = c("unique", "unique", "unmapped", "ambiguous", "unique", "unique", "unique")))
mapping$table$matches <- list("A", "A", character(), c("C", "D"), "E", "E", "F")
rows <- gene_mapping_rows(mapping, c(rev(ids), "absent"))
report <- gene_mapping_coverage(rows)
stopifnot(identical(rows$status, c(rev(mapping$table$status), "not_in_mapping")),
          report$many_to_one == 2, report$duplicate_target == 4,
          report$not_in_mapping == 1, report$one_to_many == 1, report$unmapped == 1)
de <- data.frame(gene = rev(ids), logFC = seq_along(ids))
annotated <- annotate_gene_table(de, mapping)
stopifnot(identical(annotated$table$gene, de$gene), identical(annotated$table$logFC, de$logFC),
          identical(annotated$table$mapped_id, rev(targets)),
          nrow(annotate_gene_table(de[FALSE, ], mapping)$table) == 0L)
raw <- Matrix::Matrix(matrix(seq_len(21), 7L, dimnames = list(ids, c("sample3", "sample1", "sample2"))), sparse = TRUE)
fail <- function(expr) inherits(try(force(expr), silent = TRUE), "try-error")
stopifnot(fail(map_gene_matrix(raw, mapping, scale = "counts", duplicates = "sum")),
          fail(map_gene_matrix(raw, mapping, scale = "counts")),
          fail(map_gene_matrix(log1p(raw), mapping, scale = "log_normalized", duplicates = "sum")))
raw <- raw[c("f", "b", "a", "d", "c", "e"), ]
counts <- map_gene_matrix(raw, mapping, scale = "counts", duplicates = "sum")
stopifnot(identical(rownames(counts$expression), c("F", "A", "E")),
          identical(colnames(counts$expression), colnames(raw)),
          identical(unname(counts$expression["A", ]), unname(raw["a", ] + raw["b", ])),
          identical(Matrix::colSums(counts$expression), Matrix::colSums(raw[c("a", "b", "e", "f"), ])),
          counts$summary$excluded == 2, counts$summary$collapsed == 1)
normalized <- map_gene_matrix(log1p(raw), mapping, scale = "log_normalized", duplicates = "drop")
stopifnot(identical(rownames(normalized$expression), c("F", "E")),
          identical(colnames(normalized$expression), colnames(raw)),
          identical(unname(normalized$expression["F", ]), unname(log1p(raw["f", ]))),
          normalized$summary$excluded == 4, normalized$summary$collapsed == 0)
empty <- map_gene_matrix(raw["c", , drop = FALSE], mapping, scale = "counts")
stopifnot(nrow(empty$expression) == 0L, identical(colnames(empty$expression), colnames(raw)),
          empty$summary$excluded == 1L)
stopifnot(length(local_gmt_collections()) == 3L,
          identical(local_gmt_collections()$GO$release, "MSigDB 2025.1.Hs"))
cat("PASS human and mouse OrgDb, repeatable mapping, collision policies, and GMT catalog\n")
