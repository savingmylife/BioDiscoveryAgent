---
name: gene-set-enrichment
description: "Find pathways concentrated near either end of a signed gene ranking using fgseaMultilevel. Use scores for all tested genes and local gene sets with matching identifiers. Inspect enrichment direction and leading-edge genes. Requires fgsea."
---

# gene set enrichment

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

`run_preranked_gsea()` takes a named signed numeric ranking and a named list of gene sets. `gsea_results()` returns a data frame directly. Use `pathway`, `NES`, `padj` and list-column `leadingEdge` to interpret the results.

[Inputs, return fields and result states](references/interfaces.md).

Use the full tested ranking, a named list of sets in the same identifier namespace, and one finite signed statistic per gene. Positive NES favors the positive end of the ranking. The result retains ES, NES, p-values, adjusted p-values, leading-edge genes and coverage. No testable sets means none meet size bounds. Resolve ties deliberately.

[Method reference](https://www.bioconductor.org/packages/release/bioc/manuals/fgsea/man/fgsea.pdf)

For the complete edgeR contrast, rank by signed log2 fold change. With the existing one-coefficient quasi-likelihood test, `sign(tested$logFC) * sqrt(tested$F)` is another signed choice when the desired ranking reflects test strength. Use one row per tested gene, both directions, and a consistent gene ID space. Do not apply an FDR cutoff or query page limit before ranking.

For a Seurat contrast, use `de_genes(de, selected_stratum, limit = NULL)$table` from a **two-sided, unfiltered** fit. For the standard RNA Wilcoxon call, obtain that fit with `min_pct = 0, logfc_threshold = 0, only_pos = FALSE`. Use the finite `avg_log2FC` values of rows with finite `p_val`. Verify coverage against the measured assay or an explicitly defined feature universe. A prefiltered or positive-only result cannot recover the omitted scores. Positive estimates favor target in both contrasts.
