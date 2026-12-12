---
name: gene-coexpression-network
description: "Discover modules of coexpressed genes. Use thresholded Pearson or Spearman correlations with Walktrap for exploratory networks, WGCNA for replicated expression profiles, or hdWGCNA for Seurat with supplied profiles or replicate-stratified metacells. WGCNA engines require explicit soft power and at least eight usable profiles."
---

# gene coexpression network

## Interface at a glance

Use `coexpression_genes()` for a Walktrap data frame with `gene`, `module`, `degree`. Use `wgcna_modules()` for WGCNA or hdWGCNA and read `gene`, `module`. Only the WGCNA wrapper exposes eigengenes directly at `$eigengenes`.

Use `wgcna_soft_threshold()` to compare candidate powers, `wgcna_eigengenes()` to read profile scores, and `wgcna_hubs()` for kME and within-module connectivity.

[Inputs, return fields and result states](references/interfaces.md).

Run with the existing R execution tool. Examples use a run directory's archived Skill snapshot and inputs selected for the study.

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "gene-coexpression-network/scripts/coexpression.R"))

network <- fit_coexpression_network(sample_expression, min_correlation = 0.7, network = 'positive')
members <- coexpression_genes(network)
members[, c("gene", "module", "degree")]
save_sc_plot(plot_coexpression_modules(network), 'coexpression_modules')
```

Use a bounded gene subset before building the quadratic correlation matrix. Constant genes are omitted and reported. The default uses positive correlations; absolute admits strong negative correlations and preserves edge signs. Output retains the graph, membership and degrees. This is descriptive Walktrap clustering, without WGCNA soft-thresholding or an association test.

## WGCNA and hdWGCNA

Use native WGCNA on a gene-by-biological-unit expression matrix. Native hdWGCNA accepts separately normalized unit profiles or metacells constructed within user-specified cell type and biological sample strata. Supply an explicit evaluated soft threshold. The older thresholded Walktrap entry remains separate.

```r
source(file.path(skill_root, 'gene-coexpression-network/scripts/wgcna.R'))
fit <- fit_wgcna(sample_expression, power = chosen_power)
members <- wgcna_modules(fit)
members[, c("gene", "module")]
save_sc_plot(plot_wgcna_modules(fit), 'wgcna_modules')
hd <- fit_hdwgcna(obj, rownames(sample_expression), power = chosen_power,
                   unit_matrix = sample_expression)
```

Membership is keyed by original gene IDs. WGCNA retains native eigengenes and filtered units; hdWGCNA keeps the annotated Seurat object and native network. The grey module is unassigned. Module sizes are descriptive, and modules depend on sample design, filtering and the selected power.

## Reuse biological replicate expression

Use the pseudobulk Skill's `pseudobulk_profiles()` to select one suitable stratum and obtain normalized gene × aggregate profiles. In this example `unit` names the biological replicate, and `features_for_network` and `chosen_power` are chosen for the study.

```r
profiles <- pseudobulk_profiles(pb, strata = list(celltype = selected_type),
                                genes = features_for_network,
                                scale = "logCPM", normalization = "TMM")
stopifnot(!anyDuplicated(profiles$metadata$unit))
network <- fit_wgcna(profiles$expression, power = chosen_power)
eigengenes <- network$eigengenes
eigengene_design <- profiles$metadata[rownames(eigengenes), , drop = FALSE]
```

WGCNA may omit poor-quality samples. Join retained eigengene rows by aggregate ID. Multiple cell types or repeated conditions from one donor remain measurements from the same donor.

## Inspect modules and experimental traits

```r
threshold <- wgcna_soft_threshold(profiles$expression, powers = candidate_powers)
save_sc_plot(plot_wgcna_soft_threshold(threshold), "soft_threshold")
hubs <- wgcna_hubs(network, modules = chosen_modules)
traits <- wgcna_trait_association(network, sample_metadata, traits = quantitative_traits,
                                  unit_col = donor_col, modules = chosen_modules)
save_sc_plot(plot_wgcna_traits(traits), "module_traits")
```
