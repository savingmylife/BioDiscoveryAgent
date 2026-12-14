---
name: gene-set-scoring
description: "Measure predefined signatures across cells or expression profiles. Use AUCell or UCell for cell-level rank scores, GSVA for multi-profile pathway variation, and ssGSEA or singscore for per-profile ranks. Seurat AddModuleScore compares signatures with control genes on normalized data. Each method requires its R package."
---

# gene set scoring

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

Scores are numeric matrices with gene sets in rows and cells or profiles in columns. `gene_set_scores()` returns `cell_id` and `AUC`. `modules_scores()` returns `sample`, `set` and `score`. Check `status` before selecting a scored set.

Use `summarize_gene_set_scores()` for coverage, score distributions, and biological-unit summaries. For a condition comparison, specify a unit such as donor and optionally filter to the chosen cell type.

[Inputs, return fields and result states](references/interfaces.md).

Supply nonnegative gene-by-cell expression and a named list of sets. Scores are set-by-cell AUC. Coverage counts requested and matched genes. A set with no matches has no score row. Ties are handled under the recorded seed. Donor-level inference requires a separate biological-unit analysis.

[Method reference](https://bioconductor.org/packages/release/bioc/manuals/AUCell/man/AUCell.pdf)

## Native scoring engines

UCell ranks each profile. GSVA estimates enrichment relative to a cohort, while ssGSEA scores the within-profile gene ranking through the GSVA package. AddModuleScore requires a normalized Seurat assay and a suitable feature pool. singscore uses rankGenes and simpleScore for an explicitly up-directed set. The selected engine is recorded with its parameters. Scores from different engines have different scales.

`scores` is set by profile. `coverage` distinguishes requested, mapped, and scored sets. `modules_scores()` returns `sample`, `set`, and `score`. The same result is reusable for plots, metadata joins, or sample-level summaries. Keep the biological-unit design when comparing scores. For Seurat module scores use `method = 'AddModuleScore'` with `obj` itself. The original AUCell interface is unchanged.

## Reuse signature scores for association

The score matrix has signatures in rows and observation IDs in columns. For an association of two signatures with covariate adjustment, use the existing regression function from the gene-correlation Skill. Here `observation_metadata` is the original sample metadata for sample-level scores, or cell metadata for cell-level scores.

Inference with that regression requires independent observations. Cell-level scores from one donor can support descriptive associations, while tests about donors need profiles or summaries at the appropriate biological-unit level. Keep the scoring scale and observation unit with the result.

Plot saved results with `plot_module_scores()`, `plot_gene_set_scores()`, `plot_gene_set_summary()`.
