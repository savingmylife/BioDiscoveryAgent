---
name: gene-coexpression-network
description: "Discover modules of coexpressed genes. Use thresholded Pearson or Spearman correlations with Walktrap for exploratory networks, WGCNA for replicated expression profiles, or hdWGCNA for Seurat with supplied profiles or replicate-stratified metacells. WGCNA engines require explicit soft power and at least eight usable profiles."
---

# gene coexpression network

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

Use `coexpression_genes()` for a Walktrap data frame with `gene`, `module`, `degree`. Use `wgcna_modules()` for WGCNA or hdWGCNA and read `gene`, `module`. Only the WGCNA wrapper exposes eigengenes directly at `$eigengenes`.

Use `wgcna_soft_threshold()` to compare candidate powers, `wgcna_eigengenes()` to read profile scores, and `wgcna_hubs()` for kME and within-module connectivity.

[Inputs, return fields and result states](references/interfaces.md).

Use a bounded gene subset before building the quadratic correlation matrix. Constant genes are omitted and reported. The default uses positive correlations; absolute admits strong negative correlations and preserves edge signs. Output retains the graph, membership and degrees. This is descriptive Walktrap clustering, without WGCNA soft-thresholding or an association test.

## WGCNA and hdWGCNA

Use native WGCNA on a gene-by-biological-unit expression matrix. Native hdWGCNA accepts separately normalized unit profiles or metacells constructed within user-specified cell type and biological sample strata. Supply an explicit evaluated soft threshold. The older thresholded Walktrap entry remains separate.

Membership is keyed by original gene IDs. WGCNA retains native eigengenes and filtered units; hdWGCNA keeps the annotated Seurat object and native network. The grey module is unassigned. Module sizes are descriptive, and modules depend on sample design, filtering and the selected power.

## Reuse biological replicate expression

Use `pseudobulk_profiles()` to select one stratum of normalized gene × aggregate profiles. Use the declared replicate field, an explicit feature set and an evaluated soft power.

WGCNA may omit poor-quality samples. Join retained eigengene rows by aggregate ID. Multiple cell types or repeated conditions from one donor remain measurements from the same donor.

Plot saved results with `plot_coexpression_modules()`, `plot_wgcna_modules()`, `plot_wgcna_traits()`, `plot_wgcna_soft_threshold()`.
