---
name: single-cell-reclustering
description: "Find finer populations within a selected Seurat subset by log normalization or SCTransform, then PCA, neighbor clustering and UMAP. Also build an embedding from an already scaled assay. Optional Harmony correction requires the harmony R package and a defined batch field."
---

# Single-cell reclustering

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

Both reclustering functions return a Seurat object. Use `recluster_overview()` for a count data frame with `cluster`, `Freq`, and optional `group`. Use `SeuratObject::Idents()` for the named cluster assignments and `reduction_plot_data()` for coordinates.

[Inputs, return fields and result states](references/interfaces.md).

Use an explicit annotation column and observed cell-type labels. Alternatively, call `cluster_sc_object` on a Seurat object with scaled variable features from preprocessing. Pick PCA dimensions and neighborhood sizes below the subset size.

[method notes](references/method.md)

The result is a Seurat object carrying PCA, a neighbor graph, cluster assignments and UMAP. Harmony adds its own reduction when requested. Invalid dimensions or missing labels raise input errors. A single cluster is valid; use its size and stability to interpret the result. The reduction can feed single-cell-visualization, and clusters can feed Marker or composition analysis.

Use an annotated population with more cells and scaled features than the
specified PCA and neighbor counts. The compute call returns a Seurat object,
and `recluster_overview()` returns cluster cell counts, optionally by one
metadata column. `Freq` is a count, and missing optional group annotations
remain visible. Cluster IDs are labels specific to this computation.
