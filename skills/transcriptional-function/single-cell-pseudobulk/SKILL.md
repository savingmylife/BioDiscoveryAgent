---
name: single-cell-pseudobulk
description: "Use for single-cell differential expression, experimental design, donor replication, paired samples, or pseudoreplication. Pseudobulk sums raw counts per sample and cell type while preserving the experimental unit for inference. 单细胞差异表达、实验设计、供者重复、生物学重复、配对设计、伪重复、伪批量、拟批量。"
---

# Single-cell experimental design and pseudobulk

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
fit <- fit_pseudobulk_edger(pb, "unit", "condition", target = "target-group",
                            reference = "reference group", strata = list(celltype = "Alpha"))
pseudobulk_overview(fit)
top <- pseudobulk_genes(fit, max_fdr = 0.05)
if (nrow(top)) pseudobulk_expression(fit, head(top$gene, 2))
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
