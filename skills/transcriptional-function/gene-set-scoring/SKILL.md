---
name: gene-set-scoring
description: "Measure predefined signatures across cells or expression profiles. Use AUCell or UCell for cell-level rank scores, GSVA for multi-profile pathway variation, and ssGSEA or singscore for per-profile ranks. Seurat AddModuleScore compares signatures with control genes on normalized data. Each method requires its R package."
---

# gene set scoring

## Interface at a glance

Scores are numeric matrices with gene sets in rows and cells or profiles in columns. `gene_set_scores()` returns `cell_id` and `AUC`. `modules_scores()` returns `sample`, `set` and `score`. Check `status` before selecting a scored set.

Use `summarize_gene_set_scores()` for coverage, score distributions, and biological-unit summaries. For a condition comparison, specify a unit such as donor and optionally filter to the chosen cell type.

[Inputs, return fields and result states](references/interfaces.md).

Run with the existing R execution tool. Examples use a run directory's archived Skill snapshot and inputs selected for the study.

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "gene-set-scoring/scripts/scoring.R"))

expr <- sc_matrix(obj, 'RNA', 'data')
scored <- score_gene_sets(expr, gene_sets, seed = 1L)
if (scored$status == 'ok') {
  set <- rownames(scored$scores)[1]
  auc_rows <- gene_set_scores(scored, set)
  print(auc_rows[, c("cell_id", "AUC")])
  groups <- setNames(as.character(obj$condition), colnames(obj))
  save_sc_plot(plot_gene_set_scores(scored, set, groups), 'cell_scores')
}
```

Supply nonnegative gene-by-cell expression and a named list of sets. Scores are set-by-cell AUC. Coverage counts requested and matched genes. A set with no matches has no score row. Ties are handled under the recorded seed. Donor-level inference requires a separate biological-unit analysis.

[Method reference](https://bioconductor.org/packages/release/bioc/manuals/AUCell/man/AUCell.pdf)

## Native scoring engines

UCell ranks each profile. GSVA estimates enrichment relative to a cohort, while ssGSEA scores the within-profile gene ranking through the GSVA package. AddModuleScore requires a normalized Seurat assay and a suitable feature pool. singscore uses rankGenes and simpleScore for an explicitly up-directed set. The selected engine is recorded with its parameters. Scores from different engines have different scales.

```r
source(file.path(skill_root, 'gene-set-scoring/scripts/native_scoring.R'))
fit <- score_gene_sets_native(sc_matrix(obj, 'RNA', 'data'), gene_sets, method = 'UCell')
if (fit$status == "ok") {
  set <- rownames(fit$scores)[1]
  score_rows <- modules_scores(fit, set)
  print(score_rows[, c("sample", "set", "score")])
  save_sc_plot(plot_module_scores(fit, set), "ucell")
}
```

`scores` is set by profile. `coverage` distinguishes requested, mapped, and scored sets. `modules_scores()` returns `sample`, `set`, and `score`. The same result is reusable for plots, metadata joins, or sample-level summaries. Keep the biological-unit design when comparing scores. For Seurat module scores use `method = 'AddModuleScore'` with `obj` itself. The original AUCell interface is unchanged.

## Reuse signature scores for association

The score matrix has signatures in rows and observation IDs in columns. For an association of two signatures with covariate adjustment, use the existing regression function from the gene-correlation Skill. Here `observation_metadata` is the original sample metadata for sample-level scores, or cell metadata for cell-level scores.

```r
scores <- scored$scores
stopifnot(all(colnames(scores) %in% rownames(observation_metadata)))
covariates <- observation_metadata[colnames(scores), covariate_columns, drop = FALSE]
association <- fit_gene_regression(scores, response = response_set,
                                   predictors = predictor_sets, covariates = covariates)
gene_regression_terms(association)
```

Inference with that regression requires independent observations. Cell-level scores from one donor can support descriptive associations, while tests about donors need profiles or summaries at the appropriate biological-unit level. Keep the scoring scale and observation unit with the result.

## Summarize a program across samples

```r
summary <- summarize_gene_set_scores(scored, set = chosen_set, metadata = cell_metadata,
    filters = setNames(list(selected_cell_type), cell_type_col),
    group_col = condition_col, unit_col = donor_col, reference = reference, target = target)
summary$summary
summary$coverage
summary$contrast
save_sc_plot(plot_gene_set_summary(summary), "signature_distribution")
```
