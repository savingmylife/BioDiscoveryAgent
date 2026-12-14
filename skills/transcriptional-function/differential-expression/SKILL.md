---
name: differential-expression
description: "Discover Seurat cluster markers or compare target and reference cells within annotated cell types using FindMarkers. Wilcoxon is the default. The wrapper uses a joinable RNA assay and selects normalized data or raw counts according to the chosen test."
---

# Differential expression and markers

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

`de_overview()` returns a data frame with available strata and their statuses. `de_genes()` returns a list with `status` and `table` (data frame or `NULL`). Read the returned `$table` for gene rows and use target versus reference fold change.

[Inputs, return fields and result states](references/interfaces.md).

Specify the RNA assay, group column, direction and comparison mode. Default Wilcoxon uses normalized data. Count-based Seurat methods select raw counts. Specify `cell_type_col` for separate within-type cell-level contrasts.

[method notes](references/method.md)

Each requested cell type has cell counts, the returned marker table and its significance-filtered subset. Missing/small groups are `invalid_input`, computation errors are `failed`, and a completed test without discoveries is `no_significant_results`. Significant genes may feed functional-enrichment once the actual tested gene universe is established.

Use the verified condition and cell-type columns with the RNA layer required by the test.
`de_genes()` returns `status` and `table`. A `NULL` table means the stratum was
invalid or failed; an empty table can be a normal result. `reported` is the
number of rows returned by Seurat under the chosen filters. Effects compare
target with reference and follow the column provided by Seurat. These summaries
do not change the statistical unit of the original computation.
