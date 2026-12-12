score_gene_sets <- function(expression, gene_sets, auc_max_rank=ceiling(0.05*nrow(expression)), seed=1L) {
  sc_check_matrix_ids(expression)
  sc_numeric_matrix(expression)
  sets <- sc_gene_sets(gene_sets)
  mapped <- lapply(sets,intersect,rownames(expression))
  if (length(auc_max_rank) != 1L || !is.finite(auc_max_rank) || auc_max_rank != floor(auc_max_rank) ||
      auc_max_rank < 2L || auc_max_rank > nrow(expression)) sc_input("Choose auc_max_rank between two and the number of features.")
  coverage <- data.frame(set=names(sets),requested=lengths(sets),mapped=lengths(mapped),row.names=NULL)
  keep <- lengths(mapped)>0L
  if (!any(keep)) return(list(status="no_mapped_sets",scores=NULL,coverage=coverage))
  sc_require("AUCell", "BiocParallel")
  auc <- sc_with_seed(seed,{
    ranks <- AUCell::AUCell_buildRankings(expression,plotStats=FALSE,verbose=FALSE,
                                          BPPARAM=BiocParallel::SerialParam())
    AUCell::AUCell_calcAUC(mapped[keep],ranks,aucMaxRank=auc_max_rank,verbose=FALSE)
  })
  list(status="ok",scores=AUCell::getAUC(auc),coverage=coverage,model=auc,auc_max_rank=auc_max_rank,seed=seed)
}
gene_set_scores <- function(result, set, cells=NULL, limit=20L) {
  if (!set %in% rownames(result$scores)) sc_input("Select a set with computed scores.")
  cells <- if (is.null(cells)) colnames(result$scores) else intersect(cells,colnames(result$scores))
  tab <- data.frame(cell_id=cells,AUC=unname(result$scores[set,cells]))
  sc_top(tab,order(-tab$AUC),limit)
}
plot_gene_set_scores <- function(result, set, groups=NULL, family=sc_font()) {
  tab <- gene_set_scores(result,set,limit=NULL)
  if (is.null(groups)) groups <- stats::setNames(rep("All",nrow(tab)),tab$cell_id)
  if (!sc_strings(names(groups)) || !all(tab$cell_id %in% names(groups))) sc_input("Use cell-named group labels matching scores.")
  tab$group <- as.character(groups[tab$cell_id])
  ggplot2::ggplot(tab,ggplot2::aes(group,AUC)) + ggplot2::geom_boxplot() +
    ggplot2::labs(title=set,x=NULL) + theme_sc_minimal(family=family)
}
