---
name: pseudotime-analysis
description: "Order cells along putative lineages. Use Slingshot with an existing embedding and cluster labels, Monocle2 DDRTree with raw counts and ordering genes, or Monocle3 UMAP principal graphs with raw counts and partitions. Specify biological roots. Monocle2 requires DDRTree and a compatible igraph."
---

# pseudotime analysis

## Interface at a glance

Slingshot returns cell × lineage matrices; read `pseudotime_cells()` for `cell_id`, `cluster`, `pseudotime` and `weight`. The Monocle example sources the canonical fit definitions in `monocle_trajectory.R` and uses `monocle_cells()`, which returns `cell_id`, `pseudotime`, `state`, `x`, `y`. Keep each fit with its matching query.

Start with `trajectory_overview()` for roots, branches, terminals and fitted coverage across all cells. A first page of single-cell rows can represent only one part of the trajectory.

[Inputs, return fields and result states](references/interfaces.md).

Run with the existing R execution tool. Examples use a run directory's archived Skill snapshot and inputs selected for the study.

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "pseudotime-analysis/scripts/pseudotime.R"))

embedding <- SeuratObject::Embeddings(obj[['pca']])[, 1:3, drop = FALSE]
clusters <- setNames(as.character(obj$seurat_clusters), colnames(obj))
trajectory <- fit_pseudotime(embedding, clusters, root = root_cluster)
lineage <- colnames(trajectory$pseudotime)[1]
rows <- pseudotime_cells(trajectory, lineage)
rows[, c("cell_id", "cluster", "pseudotime", "weight")]
save_sc_plot(plot_pseudotime(trajectory, lineage), 'trajectory')
```

Choose an observed root cluster and optional observed terminal clusters. Input rows and cluster labels must identify the same cells. The output retains the Slingshot model, lineage assignments, weights and times. Missing display pseudotime indicates no assignment to that lineage. Pass the same result to dynamic-expression. Pseudotime is position along a fitted curve, not elapsed time.

[Method reference](https://bioconductor.org/packages/release/bioc/manuals/slingshot/man/slingshot.pdf)

## Monocle2 and Monocle3

Select native Monocle2 DDRTree for dimension reduction with a principal tree, or native Monocle3 for UMAP principal graphs and partition-aware ordering. Supply justified roots. The Monocle2 root cell identifies the fitted root state. Monocle3 roots apply directly to the graph and unreachable cells have missing pseudotime.

```r
source(file.path(skill_root, 'pseudotime-analysis/scripts/monocle_trajectory.R'))
counts <- sc_matrix(obj, 'RNA', 'counts')
fit2 <- fit_monocle2(counts, ordering_genes, root_cell = root_cells[1])
# Example for cells expected to follow one connected trajectory without loops.
fit3 <- fit_monocle3(counts, root_cells, num_dim = 10L, neighbors = 12L,
                     use_partition = FALSE, close_loop = FALSE)
rows3 <- monocle_cells(fit3)
rows3[, c("cell_id", "pseudotime", "state")]
save_sc_plot(plot_monocle_trajectory(fit3), 'monocle3')
```

Both return indexed cell pseudotime, state or partition, 2D coordinates, and the native model. Join by `cell_id`. These trajectories retain their own geometry and do not provide Slingshot lineage weights to tradeSeq. Use the existing Slingshot entry for that integration.

## Read the topology and coverage

```r
overview <- trajectory_overview(trajectory, metadata = obj[[]],
                                group_by = c(cell_type_col, condition_col, sample_col, time_col))
overview$coverage
overview$distributions
save_sc_plot(plot_trajectory_overview(trajectory), "full_trajectory")
```
