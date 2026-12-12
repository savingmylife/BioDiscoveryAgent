---
name: gene-correlation
description: "Measure gene-pair association with Pearson or Spearman correlation, or explain a gene's expression with single- or multivariable linear regression and covariate adjustment. Use matched expression profiles and sample-aligned covariates, with independent biological observations for inference. Fits use base R."
---

# gene correlation

## Interface at a glance

Use a numeric gene × observation matrix. Both `gene_correlations()` and `gene_regression_terms()` return data frames directly. Pair results have `correlation`, `n` and `status`; regression results have `label`, `estimate`, `std_error` and `p_value`.

[Inputs, return fields and result states](references/interfaces.md).

Run with the existing R execution tool. Examples use a run directory's archived Skill snapshot and inputs selected for the study.

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "gene-correlation/scripts/correlation.R"))

genes <- rownames(sample_expression)
pairs <- data.frame(gene_x = genes[1], gene_y = genes[2:4])
fit <- run_gene_correlation(sample_expression, pairs, method = 'spearman')
pair_rows <- gene_correlations(fit)
pair_rows[, c("gene_x", "gene_y", "n", "correlation", "status", "FDR")]
save_sc_plot(plot_gene_correlation(fit, genes[1], genes[2]), 'gene_correlation')
```

Supply numeric gene-by-unit values and explicit pairs. n counts pairwise finite measurements. Constant genes and inadequate overlap have undefined correlations and p-values. BH correction covers the requested valid tests. Cell-level exploratory correlations have no donor dependence correction. Correlation does not establish causality.

## Linear models with covariate control

Use one measured gene response and one or more measured gene predictors. Supply covariates as a data frame indexed by the same independent observation IDs. The selected complete cases enter the native linear model. Rank deficiency and lack of residual degrees of freedom are errors.

```r
source(file.path(skill_root, 'gene-correlation/scripts/regression.R'))
fit <- fit_gene_regression(sample_expression, response = outcome_gene,
                           predictors = candidate_genes, covariates = sample_metadata)
term_rows <- gene_regression_terms(fit)
term_rows[, c("label", "estimate", "std_error", "p_value")]
save_sc_plot(plot_gene_regression(fit), 'regression_residuals')
```

Coefficient estimates reflect expression units and adjustment for the other included terms. The fitted object, diagnostics and omitted observation IDs are retained. The wrapper does not fit random effects or adjust across independently submitted fits. Its residual data can be reused for diagnostics.
