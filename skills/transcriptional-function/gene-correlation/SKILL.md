---
name: gene-correlation
description: "Measure gene-pair association with Pearson or Spearman correlation, or explain a gene's expression with single- or multivariable linear regression and covariate adjustment. Use matched expression profiles and sample-aligned covariates, with independent biological observations for inference. Fits use base R."
---

# gene correlation

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

Use a numeric gene × observation matrix. Both `gene_correlations()` and `gene_regression_terms()` return data frames directly. Pair results have `correlation`, `n` and `status`; regression results have `label`, `estimate`, `std_error` and `p_value`.

[Inputs, return fields and result states](references/interfaces.md).

Supply numeric gene-by-unit values and explicit pairs. n counts pairwise finite measurements. Constant genes and inadequate overlap have undefined correlations and p-values. BH correction covers the requested valid tests. Cell-level exploratory correlations have no donor dependence correction. Correlation does not establish causality.

## Linear models with covariate control

Use one measured gene response and one or more measured gene predictors. Supply covariates as a data frame indexed by the same independent observation IDs. The selected complete cases enter the native linear model. Rank deficiency and lack of residual degrees of freedom are errors.

Coefficient estimates reflect expression units and adjustment for the other included terms. The fitted object, diagnostics and omitted observation IDs are retained. The wrapper does not fit random effects or adjust across independently submitted fits. Its residual data can be reused for diagnostics.

Plot saved results with `plot_gene_correlation()`, `plot_gene_regression()`.
