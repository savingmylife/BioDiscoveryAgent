fit_dynamic_expression <- function(counts, trajectory, genes, nknots=6L, seed=1L) {
  sc_check_matrix_ids(counts)
  sc_numeric_matrix(counts,counts=TRUE)
  genes <- sc_labels(genes,"genes")
  if (!length(genes) || anyDuplicated(genes) || !all(genes %in% rownames(counts)) ||
      !setequal(colnames(counts),rownames(trajectory$model_time)) ||
      !identical(dimnames(trajectory$model_time),dimnames(trajectory$weights)) ||
      length(nknots)!=1L || !is.finite(nknots) || nknots<3L || nknots!=floor(nknots)) {
    sc_input("Align raw counts to trajectory cells and choose distinct tested genes and at least three knots.")
  }
  ids <- rownames(trajectory$model_time)
  counts <- counts[,ids,drop=FALSE]
  keep <- rowSums(trajectory$weights)>0
  if (any(Matrix::colSums(counts[,keep,drop=FALSE])==0)) sc_input("A modeled cell has zero total counts.")
  if (sum(keep) <= nknots || any(!is.finite(trajectory$model_time[keep,,drop=FALSE]))) {
    sc_input("Insufficient cells with finite model pseudotime and positive lineage weight.")
  }
  sc_require("tradeSeq")
  model <- sc_with_seed(seed,tradeSeq::fitGAM(counts=counts[,keep,drop=FALSE],genes=match(genes,rownames(counts)),
    pseudotime=trajectory$model_time[keep,,drop=FALSE],cellWeights=trajectory$weights[keep,,drop=FALSE],
    nknots=nknots,verbose=FALSE,parallel=FALSE))
  tests <- as.data.frame(tradeSeq::associationTest(model))
  convergence <- SummarizedExperiment::rowData(model)$tradeSeq$converged
  ids <- rownames(model)
  tests <- tests[match(genes,rownames(tests)),,drop=FALSE]
  converged <- convergence[match(genes,ids)]
  tests$pvalue[which(is.na(converged) | !converged)] <- NA_real_
  table <- data.frame(gene=genes,converged=converged,tests,row.names=NULL)
  table$FDR <- stats::p.adjust(table$pvalue,"BH")
  list(table=table,model=model,cells=colnames(counts)[keep],nknots=nknots,seed=seed)
}
dynamic_expression_results <- function(result, genes=NULL, max_fdr=NULL, limit=20L) {
  tab <- result$table
  if (!is.null(genes)) tab <- tab[tab$gene %in% genes,,drop=FALSE]
  if (!is.null(max_fdr)) tab <- tab[which(tab$FDR <= max_fdr),,drop=FALSE]
  sc_top(tab,order(tab$FDR,-tab$waldStat),limit)
}
dynamic_expression_curve <- function(result, gene, points=60L) {
  if (!isTRUE(result$table$converged[match(gene,result$table$gene)])) sc_input("Choose a converged gene.")
  as.data.frame(tradeSeq::predictSmooth(result$model,gene=gene,nPoints=points,tidy=TRUE))
}
plot_dynamic_expression <- function(result, gene, family=sc_font()) {
  tab <- dynamic_expression_curve(result,gene)
  ggplot2::ggplot(tab,ggplot2::aes(time,yhat,colour=factor(lineage))) +
    ggplot2::geom_line() + ggplot2::labs(title=gene,x="Pseudotime",y="Fitted expression",colour="Lineage") +
    theme_sc_minimal(family=family)
}
