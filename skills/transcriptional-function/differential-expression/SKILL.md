---
name: differential-expression
description: "Run Seurat FindMarkers for descriptive cell-level contrasts or cluster marker discovery. Route sample- or donor-level inference to single-cell-pseudobulk."
---

# Differential expression and markers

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
top <- de_genes(de, "Alpha", significant = TRUE)
if (NROW(de$results$Alpha$table)) save_sc_plot(plot_de_effects(de, "Alpha"), "cell_level_de")
```

Each requested cell type has cell counts, the returned marker table and its significance-filtered subset. Missing/small groups are `invalid_input`, computation errors are `failed`, and a completed test without discoveries is `no_significant_results`. Significant genes may feed functional-enrichment once the actual tested gene universe is established.

Use a normalized RNA layer and existing `condition` and `celltype` values.
`de_genes()` returns `status` and `table`. A `NULL` table means the stratum was
invalid or failed; an empty table can be a normal result. `reported` is the
number of rows returned by Seurat under the chosen filters. Effects compare
target with reference and follow the column provided by Seurat. These summaries
do not change the statistical unit of the original computation.
