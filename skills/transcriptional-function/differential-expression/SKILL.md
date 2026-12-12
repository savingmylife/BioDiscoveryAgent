---
name: differential-expression
description: "Discover Seurat cluster markers or compare target and reference cells within annotated cell types using FindMarkers. Wilcoxon is the default. The wrapper uses a joinable RNA assay and selects normalized data or raw counts according to the chosen test."
---

# Differential expression and markers

## Interface at a glance

`de_overview()` returns a data frame with available strata and their statuses. `de_genes()` returns a list with `status` and `table` (data frame or `NULL`). Read the returned `$table` for gene rows and use target versus reference fold change.

[Inputs, return fields and result states](references/interfaces.md).

Specify the RNA assay, group column, direction and comparison mode. Default Wilcoxon uses normalized data. Count-based Seurat methods select raw counts. Specify `cell_type_col` for separate within-type cell-level contrasts.

After `load_skill`, run the example with `execute_r`. The isolated R Kernel mounts the run's Skill scripts at `/skills`. Source the shared helper first, once per R session. The relative default `skills` also works when replaying from the run directory with its snapshot. In reviewed mode, use `read_skill_resource` if the scripts are unavailable locally.

Use [scripts/differential_expression.R](scripts/differential_expression.R) and the [method notes](references/method.md).

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "differential-expression/scripts/differential_expression.R"))

de <- run_pairwise_de_by_celltype(obj, "condition", target = "target-group",
                                  reference = "reference group", cell_type_col = "celltype")
de_overview(de)
alpha <- de_genes(de, "Alpha", significant = TRUE)
if (NROW(alpha$table)) print(alpha$table[, c("gene", "avg_log2FC", "p_val_adj")])
if (NROW(de$results$Alpha$table)) save_sc_plot(plot_de_effects(de, "Alpha"), "cell_level_de")
```

Each requested cell type has cell counts, the returned marker table and its significance-filtered subset. Missing/small groups are `invalid_input`, computation errors are `failed`, and a completed test without discoveries is `no_significant_results`. Significant genes may feed functional-enrichment once the actual tested gene universe is established.

Use a normalized RNA layer and existing `condition` and `celltype` values.
`de_genes()` returns `status` and `table`. A `NULL` table means the stratum was
invalid or failed; an empty table can be a normal result. `reported` is the
number of rows returned by Seurat under the chosen filters. Effects compare
target with reference and follow the column provided by Seurat. These summaries
do not change the statistical unit of the original computation.
