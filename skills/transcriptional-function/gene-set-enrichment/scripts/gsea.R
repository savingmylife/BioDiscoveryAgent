run_preranked_gsea <- function(ranks, gene_sets, min_size=10L, max_size=500L, seed=1L) {
  rank_bundle <- is.list(ranks) && !is.null(ranks$ranks) && !is.null(ranks$id_type)
  set_bundle <- is.list(gene_sets) && is.list(gene_sets$gene_sets) && !is.null(gene_sets$id_type)
  if (rank_bundle && set_bundle &&
      (!identical(ranks$id_type, gene_sets$id_type) || !identical(ranks$species, gene_sets$species))) {
    sc_input("Rank and gene set bundles must share species and identifier type.")
  }
  if (rank_bundle) ranks <- ranks$ranks
  if (set_bundle) gene_sets <- gene_sets$gene_sets
  if (!is.numeric(ranks) || !length(ranks) || !sc_strings(names(ranks)) || length(names(ranks)) != length(ranks) ||
      any(!is.finite(ranks)) || length(unique(ranks)) < 2L || !any(ranks > 0) || !any(ranks < 0)) {
    sc_input("Use a named numeric vector of unique genes and finite, signed, varying statistics.")
  }
  if (min_size < 1 || max_size < min_size) sc_input("Invalid tested gene-set sizes.")
  gene_sets <- sc_gene_sets(gene_sets)
  ranks <- sort(ranks,decreasing=TRUE)
  coverage <- lengths(lapply(gene_sets,intersect,names(ranks)))
  keep <- coverage >= min_size & coverage <= max_size
  if (!any(keep)) return(list(status="no_testable_sets",table=data.frame(),coverage=coverage,ranks=ranks))
  sc_require("fgsea")
  table <- sc_with_seed(seed,as.data.frame(fgsea::fgseaMultilevel(gene_sets[keep],ranks,
    minSize=min_size,maxSize=max_size,nproc=1)))
  list(status=if (nrow(table)) "ok" else "no_testable_sets",table=table,ranks=ranks,coverage=coverage,
       tied_statistics=sum(duplicated(ranks)),gene_sets=gene_sets[keep],seed=seed)
}
gsea_results <- function(result, pathways=NULL, max_fdr=NULL, limit=20L) {
  tab <- result$table
  if (!nrow(tab)) return(tab)
  if (!is.null(pathways)) tab <- tab[tab$pathway %in% pathways,,drop=FALSE]
  if (!is.null(max_fdr)) tab <- tab[which(tab$padj <= max_fdr),,drop=FALSE]
  sc_top(tab,order(tab$padj,-abs(tab$NES)),limit)
}
plot_gsea <- function(result, pathway, family=sc_font()) {
  if (!pathway %in% result$table$pathway) sc_input("Select a tested pathway.")
  fgsea::plotEnrichment(result$gene_sets[[pathway]],result$ranks) +
    ggplot2::labs(title=pathway) + theme_sc_minimal(family=family)
}
