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

summarize_gene_set_scores <- function(result, set, metadata = NULL, group_col = NULL, unit_col = NULL,
                                      reference = NULL, target = NULL, limit = 20L, filters = NULL) {
  ids <- colnames(result$scores)
  if (!sc_scalar(set) || !set %in% rownames(result$scores)) sc_input("Choose a scored gene set.")
  if (!is.null(filters)) {
    md <- sc_query_metadata(ids, metadata, names(filters))
    ids <- ids[sc_select_cells(md, filters)]
  }
  if (!length(ids)) sc_input("No scored observations match the filters.")
  values <- as.numeric(result$scores[set, ids])
  out <- sc_profile_summary(values, ids, metadata, group_col, unit_col, reference, target)
  coverage <- result$coverage[result$coverage$set == set, , drop = FALSE]
  coverage$fraction <- coverage$mapped / coverage$requested
  out$unit_rows <- NROW(out$units)
  if (!is.null(out$units)) out$units <- sc_top(out$units, limit = limit)
  out$group_rows <- nrow(out$summary)
  out$summary <- sc_top(out$summary, limit = limit)
  out$coverage <- coverage
  out$method <- if (is.null(result$method)) "AUCell" else result$method
  out$scale <- switch(out$method,
    AUCell = "Recovery AUC within the ranked feature window",
    UCell = "Within-profile rank enrichment",
    GSVA = "GSVA enrichment on the supplied profile collection",
    ssGSEA = "Native single-profile rank enrichment",
    AddModuleScore = "Mean signature expression minus matched control expression",
    singscore = "Centered within-profile rank score")
  out$set <- set
  out
}

plot_gene_set_summary <- function(result, family = sc_font()) {
  ggplot2::ggplot(result$summary, ggplot2::aes(group, median)) +
    ggplot2::geom_linerange(ggplot2::aes(ymin = q25, ymax = q75)) + ggplot2::geom_point() +
    ggplot2::labs(x = NULL, y = paste(result$set, result$method, "score")) + theme_sc_minimal(family = family)
}
