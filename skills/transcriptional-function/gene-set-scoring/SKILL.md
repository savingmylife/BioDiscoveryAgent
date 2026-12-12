---
name: gene-set-scoring
description: "Score predefined sets in each cell with AUCell rank enrichment."
---

# gene set scoring

Run with the existing R execution tool. Examples use a run directory's archived Skill snapshot and inputs selected for the study.

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "gene-set-scoring/scripts/scoring.R"))

expr <- sc_matrix(obj, 'RNA', 'data')
scored <- score_gene_sets(expr, gene_sets, seed = 1L)
if (scored$status == 'ok') {
  set <- rownames(scored$scores)[1]
  gene_set_scores(scored, set)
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
modules_scores(fit, rownames(fit$scores)[1])
save_sc_plot(plot_module_scores(fit, rownames(fit$scores)[1]), 'ucell')
```

`scores` is set by profile. `coverage` distinguishes requested, mapped, and scored sets. `modules_scores()` returns `sample`, `set`, and `score`. The same result is reusable for plots, metadata joins, or sample-level summaries. Keep the biological-unit design when comparing scores. For Seurat module scores use `method = 'AddModuleScore'` with `obj` itself. The original AUCell interface is unchanged.
