---
name: single-cell-pseudobulk
description: "Test sample- or donor-level differential expression by summing raw Seurat counts by biological unit and optional cell type. Fit edgeR quasi-likelihood target-versus-reference contrasts with biological replication, optional covariates and paired or independent units. 适用于供者水平差异分析和伪批量分析。"
---

# Single-cell experimental design and pseudobulk

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

Use `pseudobulk_profiles()` with verified `strata` and `scale = "logCPM"` to reuse existing aggregates in TF activity, WGCNA, or association analysis. Its `expression` is gene × aggregate and its `metadata` rows and `cells_per_aggregate` names match the expression columns exactly.

`pseudobulk_seurat()` returns a list with gene × aggregate `counts`, aggregate `metadata`, `diagnostics` and `feature_ids` (the full character vector of row names in `counts`, in matrix order). Join `pb$diagnostics$cells_per_aggregate` to `pb$metadata` by aggregate ID. `pseudobulk_genes()` returns a data frame directly. `pseudobulk_expression()` returns a list with a long-format `table`.

[Inputs, return fields and result states](references/interfaces.md).

Pseudobulk is an option for comparing expression within a cell type across
conditions in a multi-sample study. Sum raw RNA counts across cells belonging to
each analysis sample and cell type, then use a model that reflects the actual
replication and dependence. A sample-level or cell-level model that accounts
for the experimental design can also be appropriate. Cell-type abundance and
cluster-marker discovery address different questions.

- Identify where treatment or exposure varies independently. More cells
  improve measurement of a sample and cannot create independent biological
  replicates. Keep donor, specimen, condition, time and batch distinct.
- Select aggregation units from the design. Preserve within-donor contrasts
  across conditions or time. Pool technical splits only when justified.
- Match assay columns to metadata by identifier. Use raw counts appropriate to
  the count-based model and retain the link between aggregates and source cells.
- Interpret effect sizes and uncertainty for the stated contrast. Without
  biological replication, present descriptive differences and their limits.

Read only the reference relevant to the current question.

- [Experimental design](references/experimental-design.md) covers replication,
  pairing, confounding and model identifiability.
- [Aggregation](references/aggregation.md) covers count layers, grouping,
  alignment and checks using existing R tools.
- [Statistical inference](references/statistical-inference.md) covers model
  options, contrasts, effect thresholds and sensitivity analyses.
- [Troubleshooting](references/troubleshooting.md) covers object, matrix and
  model diagnostics.

Method overview and benchmarking sources are available in
[Single-cell Best Practices](https://www.sc-best-practices.org/conditions/differential-gene-expression/)
and [Crowell et al. (2020)](https://doi.org/10.1038/s41467-020-19894-4).

## Aggregation, edgeR and results

Aggregation preserves raw counts and returns `counts`, `metadata` keyed by the same
aggregate IDs, and `diagnostics`. The separate edgeR entry fits one contrast at a
time. It uses filterByExpr, TMM normalization and a quasi-likelihood F-test. Set
`paired = TRUE` only for complete within-unit pairs. Supply any intended covariates
to both steps. Invalid designs raise an error before fitting.

Use the declared biological unit for both aggregation and fitting. For a condition contrast
such as tumor versus normal within one subtype, aggregate by donor, condition and subtype,
then fix the subtype in `strata` and contrast the condition column. For a within-condition
comparison, use the same aggregates, fix the condition (for example `strata = list(region = "border")`),
set `group_col = "Cell_subtype"` and `paired = TRUE`, and contrast states such as
`SPP1+B` versus `Anti-inflammatory`. Check that each included donor has one aggregate
per state. Use all tested genes for ranking and follow up with `gene-set-enrichment`
or `transcription-factor-activity` while retaining the donor and condition labels.

The fit keeps its design, metadata, fitted/test objects, tested-gene universe
and complete results. Positive `logFC` means target above reference. `logCPM`
is average log2 counts per million; `PValue` and BH `FDR` belong to the specified
contrast. The statuses distinguish no testable features from no results meeting
the FDR cutoff. `limit = NULL` returns all matching rows. Use `tested_genes` as
the enrichment background with a consistent identifier mapping.

`pseudobulk_expression()` returns named gene-by-aggregate CPM rows using the
fit's library normalization, with biological unit and group labels. With
`log = TRUE` it reports edgeR log2 CPM. Missing or untested features are listed
in `missing_genes`.

## Reuse existing aggregates

Pass the existing aggregate reference to `pseudobulk_profiles()`. Filter by recorded metadata fields and observed labels.

An existing edgeR fit stores its contrast design in `fit$design` and corresponding metadata in `fit$metadata`. The aggregate metadata retains the observed labels, so a profile ID never needs to be parsed. For WGCNA, select one profile per independent biological unit in an appropriate stratum and choose the features and explicit soft power before fitting. For paired designs, retain the pairing fields when interpreting downstream results.

See [normalization, design, and reuse](references/interfaces.md).

Use `pseudobulk_ranks(fit)` to pass all tested genes into `run_preranked_gsea()`.
It returns a named numeric vector sorted by signed square root of the edgeR QL
F statistic, with positive values indicating higher expression in the target.
Use gene sets with matching identifiers. An empty vector indicates that no
features passed filtering. With structured calls, pass the rank object's ID
directly as the `ranks` argument.

Plot saved results with `plot_pseudobulk_effects()`.
