---
name: gene-set-enrichment
description: "Test enrichment using fgseaMultilevel on a signed gene ranking and local gene sets."
---

# gene set enrichment

Run with the existing R execution tool. Examples use a run directory's archived Skill snapshot and inputs selected for the study.

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "gene-set-enrichment/scripts/gsea.R"))

ranks <- setNames(de_fit$table$logFC, de_fit$table$gene)
gsea <- run_preranked_gsea(ranks, gene_sets, min_size = 10L)
top <- gsea_results(gsea)
if (nrow(top)) save_sc_plot(plot_gsea(gsea, top$pathway[1]), 'rank_enrichment')
```

Use the full tested ranking, a named list of sets in the same identifier namespace, and one finite signed statistic per gene. Positive NES favors the positive end of the ranking. The result retains ES, NES, p-values, adjusted p-values, leading-edge genes and coverage. No testable sets means none meet size bounds. Resolve ties deliberately.

[Method reference](https://www.bioconductor.org/packages/release/bioc/manuals/fgsea/man/fgsea.pdf)
