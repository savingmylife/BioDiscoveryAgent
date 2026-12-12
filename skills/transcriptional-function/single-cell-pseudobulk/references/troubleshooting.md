# Troubleshooting pseudobulk analyses

Use the checks appropriate to the observed error. Confirm the object's class,
dimensions, names and available assays or layers. Inspect help for the
installed package version and reproduce the issue with a small, named subset
that preserves the relevant matrix class, grouping levels and pairing.

| Symptom | Diagnostic |
| --- | --- |
| `rowsum()` reports a grouping length mismatch | Base `rowsum(x, group)` groups **rows**, so `length(group)` must equal `nrow(x)`. With features × cells and a cell group per column, choose a sparse-aware cell aggregation interface. Recompute group labels after any subset. |
| Features appear where samples are expected | Inspect both axis names and dimensions. Determine orientation from feature and cell IDs, even when dimensions are plausible. |
| Row counts agree but aggregate labels or values look wrong | Name and order checks are separate. Verify IDs are unique and align metadata with `match(colnames(counts), rownames(meta))` after confirming all intended IDs are present. |
| Memory usage unexpectedly rises | Check `class()` before and after operations. Whole-matrix `as.matrix()` on sparse input makes zeros explicit. Prefer sparse-aware methods and keep diagnostic subsets small. |
| Design matrix is non-full-rank | Inspect `colnames(X)`, `qr(X)$rank`, retained cells of the sample-by-factor table and unused levels. Check for redundant terms, complete confounding or missing interaction combinations. A simplified model must still answer an identifiable question. |
| Contrast is missing or sign is reversed | Read fitted coefficient names and factor levels. Check the stated numerator and denominator, contrast weights and any relevant interactions. Inspect model rows or a small known-direction example. |
| Extraction unexpectedly returns `NULL` or the wrong assay | Check `class()`, `names()` and a bounded `str()` for lists. Use supported assay, layer and metadata accessors for experiment objects. Confirm argument defaults, especially for which assay is returned and whether the result is a list or an object. |

A bounded alignment check for feature × cell counts and cell metadata can
inspect a reorder without changing either input.

```r
local({
  ids <- colnames(counts)
  meta_ids <- rownames(meta)
  stopifnot(!is.null(ids), !is.null(meta_ids), !anyNA(ids),
            !anyNA(meta_ids), !anyDuplicated(ids), !anyDuplicated(meta_ids))
  idx <- match(ids, meta_ids)
  stopifnot(!anyNA(idx), identical(ids, meta_ids[idx]))
  print(c(features = nrow(counts), cells = ncol(counts),
          metadata_reordered = !identical(idx, seq_along(ids))))
})
```

## Sources

- [R rowsum reference](https://stat.ethz.ch/R-manual/R-devel/library/base/html/rowsum.html)
- [Matrix reference manual](https://cran.r-project.org/web/packages/Matrix/Matrix.pdf)
- [DESeq2 vignette, non-full-rank models and contrasts](https://bioconductor.org/packages/release/bioc/vignettes/DESeq2/inst/doc/DESeq2.html)
- [Seurat AggregateExpression interface and return options](https://satijalab.org/seurat/reference/aggregateexpression)
