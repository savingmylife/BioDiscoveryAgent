---
name: dynamic-expression
description: "Find genes that change along a lineage or across sampled stages. Use tradeSeq negative-binomial smoothers with raw counts and Slingshot lineage weights, or TDEseq linear or mixed models with numeric stages and sample metadata. Plot expression curves and cluster similar patterns. Requires the chosen R engine."
---

# dynamic expression

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

`dynamic_expression_results()` and `tdeseq_results()` return data frames. Use `gene`, `converged`, `pvalue`, `FDR` for tradeSeq, and `gene`, `pattern`, `padj` for TDEseq. Curves and module membership use separate queries. The TDEseq implementation is in `tde_modules.R`.

Use `dynamic_gene_overview()` for test outcomes, direction, amplitude and peak per fitted lineage. `dynamic_modules_overview()` returns module trends and representative genes.

[Inputs, return fields and result states](references/interfaces.md).

Use raw counts for the exact cells in the fitted trajectory and select a subset of genes. Full counts supply library normalization. The output retains the GAM, tested genes, convergence flags, Wald statistics, association p-values and BH FDR. Missing significance marks invalid or failed tests. The association is conditional on the inferred trajectory and does not model independent donor replication.

[Method reference](https://www.bioconductor.org/packages/release/bioc/vignettes/tradeSeq/inst/doc/fitGAM.html)

## TDEseq and fitted-curve modules

TDEseq is for ordered sampling stages, with a mixed model available for repeated biological samples. tradeSeq remains the continuous lineage method. Dynamic modules cluster standardized fitted curves by average-linkage Euclidean distance. They use the shared lineage-time grid for tradeSeq or equal-weight ordered stages for TDEseq. Use `cluster_dynamic_curves()` for the explicit single-lineage Ward.D2 alternative.

TDEseq expects matching raw and log-normalized features and cells, and numeric ordered stages. Native TDEseq fits equally spaced stage ranks, so sampling at 0, 3, 5 and 7 is fitted at 0, 1, 2 and 3. Curves display the supplied sampling times, while fitted shapes and p-values retain their ordinal interpretation. Native change points already use the input stage labels. Choose observed stages rather than passing ordinalized arbitrary pseudotime. Module IDs describe similarity of fitted shapes and carry no additional significance test. The retained `curves` table supports independent plots and module annotation. [Native TDEseq reference](https://fanyue322.github.io/TDEseq)

## Reuse Slingshot cell identities

Pass the existing `fit_pseudotime()` result directly to `fit_dynamic_expression()`. The fit aligns raw count columns to the exact row IDs of `trajectory$model_time`, with the same cell × lineage axes as `trajectory$weights`. To reuse a trajectory on a subset, first take the raw count columns of its cells by ID.

The display query `pseudotime_cells()` returns one lineage and can be paged. Use the full native Slingshot fit for tradeSeq, including lineage weights. Monocle state labels and pseudotime have their own meanings and do not provide those weights.

Plot saved results with `plot_dynamic_expression()`, `plot_dynamic_module_trends()`, `plot_tdeseq_pattern()`, `plot_dynamic_modules()`.
