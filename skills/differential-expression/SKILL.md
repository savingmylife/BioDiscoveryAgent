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

de <- run_pairwise_de_by_celltype(obj, design$group_field,
  target = design$target, reference = design$reference, cell_type_col = annotation)
markers <- run_pairwise_de_by_celltype(clustered, "seurat_clusters",
  target = chosen_cluster, mode = "cluster_markers")
```

Each requested cell type has cell counts, the returned marker table and its significance-filtered subset. Missing/small groups are `invalid_input`, computation errors are `failed`, and a completed test without discoveries is `no_significant_results`. Significant genes may feed functional-enrichment once the actual tested gene universe is established.
