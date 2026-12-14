---
name: pseudotime-analysis
description: "Order cells along putative lineages. Use Slingshot with an existing embedding and cluster labels, Monocle2 DDRTree with raw counts and ordering genes, or Monocle3 UMAP principal graphs with raw counts and partitions. Specify biological roots. Monocle2 requires DDRTree and a compatible igraph."
---

# pseudotime analysis

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

Slingshot returns cell × lineage matrices; read `pseudotime_cells()` for `cell_id`, `cluster`, `pseudotime` and `weight`. The Monocle fits in `monocle_trajectory.R` use `monocle_cells()`, which returns `cell_id`, `pseudotime`, `state`, `x`, `y`. Keep each fit with its matching query.

Start with `trajectory_overview()` for roots, branches, terminals and fitted coverage across all cells. A first page of single-cell rows can represent only one part of the trajectory.

[Inputs, return fields and result states](references/interfaces.md).

Choose an observed root cluster and optional observed terminal clusters. Input rows and cluster labels must identify the same cells. The output retains the Slingshot model, lineage assignments, weights and times. Missing display pseudotime indicates no assignment to that lineage. Pass the same result to dynamic-expression. Pseudotime is position along a fitted curve, not elapsed time.

[Method reference](https://bioconductor.org/packages/release/bioc/manuals/slingshot/man/slingshot.pdf)

## Monocle2 and Monocle3

Select native Monocle2 DDRTree for dimension reduction with a principal tree, or native Monocle3 for UMAP principal graphs and partition-aware ordering. Supply justified roots. The Monocle2 root cell identifies the fitted root state. Monocle3 roots apply directly to the graph and unreachable cells have missing pseudotime.

Both return indexed cell pseudotime, state or partition, 2D coordinates, and the native model. Join by `cell_id`. These trajectories retain their own geometry and do not provide Slingshot lineage weights to tradeSeq. Use the existing Slingshot entry for that integration.

Plot saved results with `plot_monocle_trajectory()`, `plot_pseudotime()`.
