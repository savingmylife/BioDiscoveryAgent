---
name: single-cell-reclustering
description: "Find finer populations within a selected Seurat subset by log normalization or SCTransform, then PCA, neighbor clustering and UMAP. Also build an embedding from an already scaled assay. Optional Harmony correction requires the harmony R package and a defined batch field."
---

# Single-cell reclustering

## Interface at a glance

Both reclustering functions return a Seurat object. Use `recluster_overview()` for a count data frame with `cluster`, `Freq`, and optional `group`. Use `SeuratObject::Idents()` for the named cluster assignments and `reduction_plot_data()` for coordinates.

[Inputs, return fields and result states](references/interfaces.md).

Use an explicit annotation column and observed cell-type labels. Alternatively, call `cluster_sc_object` on a Seurat object with scaled variable features from preprocessing. Pick PCA dimensions and neighborhood sizes below the subset size.

After `load_skill`, run the example with `execute_r`. The isolated R Kernel mounts the run's Skill scripts at `/skills`. Source the shared helper first, once per R session. The relative default `skills` also works when replaying from the run directory with its snapshot. In reviewed mode, use `read_skill_resource` if the scripts are unavailable locally.

Use [scripts/recluster.R](scripts/recluster.R) and the [method notes](references/method.md).

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "single-cell-reclustering/scripts/recluster.R"))

population <- unique(as.character(stats::na.omit(obj$celltype)))[1]
clustered <- recluster_seurat_subset(obj, population, "celltype", nfeatures = 80,
                                      n_pcs = 8, dims = 1:6, k = 8, umap_neighbors = 10)
counts_by_cluster <- recluster_overview(clustered, "condition")
counts_by_cluster[, c("cluster", "group", "Freq")]
save_sc_plot(plot_recluster_counts(clustered), "cluster_counts")
source(file.path(skill_root, "single-cell-visualization/scripts/visualization.R"))
embedding <- reduction_plot_data(clustered, group_col = "seurat_clusters")
save_sc_plot(plot_dimensional_reduction(embedding), "reclustering")
```

The result is a Seurat object carrying PCA, a neighbor graph, cluster assignments and UMAP. Harmony adds its own reduction when requested. Invalid dimensions or missing labels raise input errors. A single cluster is valid; use its size and stability to interpret the result. The reduction can feed single-cell-visualization, and clusters can feed Marker or composition analysis.

Use an annotated population with more cells and scaled features than the
specified PCA and neighbor counts. The compute call returns a Seurat object,
and `recluster_overview()` returns cluster cell counts, optionally by one
metadata column. `Freq` is a count, and missing optional group annotations
remain visible. Cluster IDs are labels specific to this computation.
