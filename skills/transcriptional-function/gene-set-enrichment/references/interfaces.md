# gene-set-enrichment interfaces

`run_preranked_gsea(ranks, gene_sets, min_size = 10L, max_size = 500L, seed = 1L)` accepts a finite gene-named statistic vector with both signs and a named list of character gene sets in matching identifiers. Set sizes are evaluated after intersection with the ranked genes.

The result list contains `status`, native result `table`, named integer `coverage` (mapped membership counts), and sorted numeric `ranks`. When the engine was run it also retains `gene_sets`, `tied_statistics` and `seed`. `ok` means at least one result row, independent of FDR. `no_testable_sets` means no eligible sets or no result rows. Invalid inputs or engine errors raise conditions.

`gsea_results(result, pathways = NULL, max_fdr = NULL, limit = 20L)` returns a data frame, one row per pathway. Native columns include character `pathway`, numeric `pval`, `padj`, `log2err`, `ES`, `NES`, integer `size`, and list-column `leadingEdge` of gene IDs. Positive NES means enrichment toward the top of the provided ranking. Zero filtered rows can mean no significant results. `plot_gsea(result, pathway)` returns the curve as a ggplot.
