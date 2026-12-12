---
name: gene-coexpression-network
description: "Build a thresholded correlation network and summarize weighted Walktrap modules over matched biological units."
---

# gene coexpression network

Run with the existing R execution tool. Examples use a run directory's archived Skill snapshot and inputs selected for the study.

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "gene-coexpression-network/scripts/coexpression.R"))

network <- fit_coexpression_network(sample_expression, min_correlation = 0.7, network = 'positive')
coexpression_genes(network)
save_sc_plot(plot_coexpression_modules(network), 'coexpression_modules')
```

Use a bounded gene subset before building the quadratic correlation matrix. Constant genes are omitted and reported. The default uses positive correlations; absolute admits strong negative correlations and preserves edge signs. Output retains the graph, membership and degrees. This is descriptive Walktrap clustering, without WGCNA soft-thresholding or an association test.

## WGCNA and hdWGCNA

Use native WGCNA on a gene-by-biological-unit expression matrix. Native hdWGCNA accepts separately normalized unit profiles or metacells constructed within user-specified cell type and biological sample strata. Supply an explicit evaluated soft threshold. The older thresholded Walktrap entry remains separate.

```r
source(file.path(skill_root, 'gene-coexpression-network/scripts/wgcna.R'))
fit <- fit_wgcna(sample_expression, power = chosen_power)
wgcna_modules(fit)
save_sc_plot(plot_wgcna_modules(fit), 'wgcna_modules')
hd <- fit_hdwgcna(obj, rownames(sample_expression), power = chosen_power,
                   unit_matrix = sample_expression)
```

Membership is keyed by original gene IDs. WGCNA retains native eigengenes and filtered units; hdWGCNA keeps the annotated Seurat object and native network. The grey module is unassigned. Module sizes are descriptive, and modules depend on sample design, filtering and the selected power.
