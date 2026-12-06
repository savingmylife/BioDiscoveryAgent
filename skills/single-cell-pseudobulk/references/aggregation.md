# Aggregating counts by sample and cell type

## Input and grouping

Use untransformed RNA read or UMI counts for summed pseudobulk and standard
count-based models. Seurat's normalized `data`, scaled values, residuals and
integrated representations use different units. Verify the assay and the
provenance of its counts. In Seurat versions with multiple layers, identify
the relevant count layers and their cell coverage from the installed
SeuratObject documentation. Do not assume that an object's default assay or
a single count layer includes all intended cells.

A feature × cell count matrix needs one metadata record per retained column.
Check that cell IDs are present and unique on both sides and explicitly
reorder metadata by matrix column ID. Cell barcodes reused across libraries
need a unique study-level identifier. Form groups from the real specimen or
analysis-sample ID and the cell type. Keep separate samples from the same donor
when they represent distinct conditions, times, tissues or other contrasts.
Merge verified technical splits when they measure the same specimen without
double-counting molecules. A single donor can contribute multiple dependent
aggregates. Model that dependence where applicable.

Keep a mapping from each aggregate column to its sample, donor, condition
and cell type, alongside cell counts and library sizes. Check that attributes
expected to be constant within a group are constant. A sample with no
observed cells of a given type has no expression aggregate for that type.
Inserting an all-zero library changes the question.

## Existing R interfaces

In a `SingleCellExperiment` with a compatible installed scuttle version,
`aggregateAcrossCells()` can sum a named assay using a multi-column
`S4Vectors::DataFrame` of grouping keys. Its result is an experiment object.
Inspect `colData()` for the grouping columns and `assayNames()` for the
assay to extract. The scuttle 1.24.0 manual marks this helper as deprecated
and points to `scrapper::aggregateAcrossCells.se()`. Check installed help
before selecting either interface.

In Seurat, `AggregateExpression()` supports grouping by several metadata
columns. With `return.seurat = FALSE`, inspect the named list of matrices and
select the RNA assay explicitly. With `return.seurat = TRUE`, summed counts
are put in the counts layer and Seurat also computes transformed values.
Check grouping labels against a source metadata map, because the package can
alter generated labels. The following example uses the list interface with
an existing Seurat object and valid `sample_id` and `cell_type` metadata.

```r
local({
  agg <- Seurat::AggregateExpression(
    obj, assays = "RNA", group.by = c("sample_id", "cell_type"),
    return.seurat = FALSE, verbose = FALSE
  )
  str(agg, max.level = 1)
  print(dim(agg[["RNA"]]))
})
```

Preserve sparse input when possible with sparse-aware operations. A package
may return a dense aggregate. Inspect the class and dimensions before any
further coercion. Compare per-feature totals across the same retained
features and cells before downstream filtering or normalization. Once the
aggregate and feature mapping are verified, and every retained cell belongs
to exactly one aggregate, check conservation as follows.

```r
local({
  stopifnot(identical(rownames(counts), rownames(pb_counts)))
  stopifnot(isTRUE(all.equal(
    Matrix::rowSums(counts), Matrix::rowSums(pb_counts),
    tolerance = 0, check.attributes = FALSE
  )))
})
```

Also spot-check group-level totals against the original cell memberships.
Global conservation cannot detect assignment to the wrong sample.

## Sources

- [scuttle reference manual, aggregateAcrossCells and version-specific lifecycle notes](https://bioconductor.org/packages/release/bioc/manuals/scuttle/man/scuttle.pdf)
- [Seurat AggregateExpression reference](https://satijalab.org/seurat/reference/aggregateexpression)
- [SeuratObject layer accessors](https://satijalab.github.io/seurat-object/reference/Layers.html)
- [Matrix reference manual, sparse matrices and row or column summaries](https://cran.r-project.org/web/packages/Matrix/Matrix.pdf)
