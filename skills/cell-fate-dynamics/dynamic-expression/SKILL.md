---
name: dynamic-expression
description: "Fit tradeSeq negative-binomial smoothers to raw counts and test expression association with pseudotime."
---

# dynamic expression

Run with the existing R execution tool. Examples use a run directory's archived Skill snapshot and inputs selected for the study.

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "dynamic-expression/scripts/dynamics.R"))

counts <- sc_matrix(obj, 'RNA', 'counts')
fit <- fit_dynamic_expression(counts, trajectory, chosen_genes, nknots = 5L)
dynamic_expression_results(fit)
z <- fit$table$gene[which(fit$table$converged)]
if (length(z)) save_sc_plot(plot_dynamic_expression(fit, z[1]), 'gene_dynamics')
```

Use raw counts for the exact cells in the fitted trajectory and select a subset of genes. Full counts supply library normalization. The output retains the GAM, tested genes, convergence flags, Wald statistics, association p-values and BH FDR. Missing significance marks invalid or failed tests. The association is conditional on the inferred trajectory and does not model independent donor replication.

[Method reference](https://www.bioconductor.org/packages/release/bioc/vignettes/tradeSeq/inst/doc/fitGAM.html)

## TDEseq and fitted-curve modules

TDEseq is for ordered sampling stages, with a mixed model available for repeated biological samples. tradeSeq remains the continuous lineage method. Dynamic modules cluster standardized fitted curves by average-linkage Euclidean distance. They use the shared lineage-time grid for tradeSeq or the native stage grid for TDEseq.

```r
source(file.path(skill_root, 'dynamic-expression/scripts/tde_modules.R'))
tde <- fit_tdeseq(counts, normalized, sample_data, chosen_genes, 'donor', 'stage')
tdeseq_results(tde)
tdeseq_curves(tde, genes_to_show)
save_sc_plot(plot_tdeseq_pattern(tde, genes_to_show), 'tdeseq')
modules <- fit_dynamic_modules(trade_seq_fit, converged_genes, modules = 3L)
dynamic_module_genes(modules)
save_sc_plot(plot_dynamic_modules(modules), 'trajectory_modules')
```

TDEseq expects matching raw and log-normalized features and cells, and numeric ordered stages. It emits its native statistics and fit object. Choose observed stages rather than passing ordinalized arbitrary pseudotime. Module IDs describe similarity of fitted shapes and carry no additional significance test. The retained `curves` table supports independent plots and module annotation. [Native TDEseq reference](https://fanyue322.github.io/TDEseq)
