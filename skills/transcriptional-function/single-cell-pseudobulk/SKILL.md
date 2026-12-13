---
name: single-cell-pseudobulk
description: "Test sample- or donor-level differential expression by summing raw Seurat counts by biological unit and optional cell type. Fit edgeR quasi-likelihood target-versus-reference contrasts with biological replication, optional covariates and paired or independent units. 适用于供者水平差异分析和伪批量分析。"
---

# Single-cell experimental design and pseudobulk

## Interface at a glance

Use `pseudobulk_profiles(pb, strata = list(celltype = selected_type), scale = "logCPM")` to reuse existing aggregates in TF activity, WGCNA, or association analysis. Its `expression` is gene × aggregate and its `metadata` rows and `cells_per_aggregate` names match the expression columns exactly.

`pseudobulk_seurat()` returns a list with gene × aggregate `counts`, aggregate `metadata` and `diagnostics`. Join `pb$diagnostics$cells_per_aggregate` to `pb$metadata` by aggregate ID. `pseudobulk_genes()` returns a data frame directly. `pseudobulk_expression()` returns a list with a long-format `table`.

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

The example assumes raw RNA counts and metadata columns `unit`, `condition`,
and `celltype`. Replace the literal group and cell-type labels with observed labels.

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "single-cell-pseudobulk/scripts/pseudobulk.R"))
# The R Kernel already provides bda_pseudobulk(). Outside the Agent, source
# biodiscovery/core/pseudobulk.R from the repository before aggregating.
pb <- pseudobulk_seurat(obj, "unit", "condition", "celltype")
pseudobulk_overview(pb)
aggregate_ids <- rownames(pb$metadata)
aggregate_cells <- data.frame(
  aggregate_id = aggregate_ids,
  cells = unname(pb$diagnostics$cells_per_aggregate[aggregate_ids])
)
head(aggregate_cells)
fit <- fit_pseudobulk_edger(pb, "unit", "condition", target = "target-group",
                            reference = "reference group", strata = list(celltype = "Alpha"))
pseudobulk_overview(fit)
top <- pseudobulk_genes(fit, max_fdr = 0.05)
if (nrow(top)) {
  head(pseudobulk_expression(fit, head(top$gene, 2))$table)
}
if (nrow(fit$table)) save_sc_plot(plot_pseudobulk_effects(fit), "pseudobulk_ma")
```

Aggregation preserves raw counts and returns `counts`, `metadata` keyed by the same
aggregate IDs, and `diagnostics`. The separate edgeR entry fits one contrast at a
time. It uses filterByExpr, TMM normalization and a quasi-likelihood F-test. Set
`paired = TRUE` only for complete within-unit pairs. Supply any intended covariates
to both steps. Invalid designs raise an error before fitting.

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

To keep the model beyond the R session, use `saveRDS(fit, "fit.rds")` and
include `fit.rds` in the same `execute_r` call's `files` list.

## Reuse existing aggregates

Use the existing aggregate object `pb`. The example assumes metadata fields `celltype`, `condition`, and `unit`. Use the recorded labels and pass only the filters the research question requires.

```r
raw <- pseudobulk_profiles(pb, strata = list(celltype = selected_type,
                                             condition = conditions_to_keep))
profiles <- pseudobulk_profiles(pb, strata = list(celltype = selected_type),
                                scale = "logCPM", normalization = "TMM")
stopifnot(identical(colnames(profiles$expression), rownames(profiles$metadata)),
          identical(colnames(profiles$expression), names(profiles$cells_per_aggregate)))
head(profiles$metadata)
head(profiles$cells_per_aggregate)

# Pass the full normalized matrix to decoupleR, which matches regulon targets by gene ID.
tf <- run_decoupler_tf(profiles$expression, network = matched_regulon)
tf_rows <- decoupler_tf_results(tf)
if (nrow(tf_rows)) {
  tf_rows$study_group <- profiles$metadata[tf_rows$condition, "condition"]
  tf_rows$donor <- profiles$metadata[tf_rows$condition, "unit"]
}
```

An existing edgeR fit stores its contrast design in `fit$design` and corresponding metadata in `fit$metadata`. The aggregate metadata retains the observed labels, so a profile ID never needs to be parsed. For WGCNA, select one profile per independent biological unit in an appropriate stratum and choose the features and explicit soft power before fitting. For paired designs, retain the pairing fields when interpreting downstream results.

See [normalization, design, and reuse](references/interfaces.md).

Use `pseudobulk_ranks(fit)` to pass all tested genes into `run_preranked_gsea()`.
It returns a named numeric vector sorted by signed square root of the edgeR QL
F statistic, with positive values indicating higher expression in the target.
Use gene sets with matching identifiers. An empty vector indicates that no
features passed filtering. With structured calls, pass the rank object's ID
directly as the `ranks` argument.
