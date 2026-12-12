run_gene_correlation <- function(expression, pairs, method=c("spearman","pearson"), min_pairs=4L) {
  sc_check_matrix_ids(expression)
  if (!is.numeric(expression[1,1])) sc_input("Use numeric expression values.")
  method <- match.arg(method)
  if (!is.data.frame(pairs) || !all(c("gene_x","gene_y") %in% names(pairs)) || !nrow(pairs) ||
      anyDuplicated(pairs[c("gene_x","gene_y")]) || anyNA(pairs[c("gene_x","gene_y")]) ||
      any(pairs$gene_x == pairs$gene_y) || !all(c(pairs$gene_x,pairs$gene_y) %in% rownames(expression)) ||
      min_pairs < 4L) sc_input("Supply unique, distinct, existing gene pairs and at least four complete observations.")
  data <- expression[unique(c(pairs$gene_x,pairs$gene_y)),,drop=FALSE]
  stats <- lapply(seq_len(nrow(pairs)),function(i) {
    x <- as.numeric(data[pairs$gene_x[i],]); y <- as.numeric(data[pairs$gene_y[i],])
    keep <- is.finite(x) & is.finite(y)
    n <- sum(keep)
    if (n < min_pairs) return(data.frame(n=n,correlation=NA_real_,p_value=NA_real_,status="insufficient_pairs"))
    if (length(unique(x[keep]))<2L || length(unique(y[keep]))<2L) {
      return(data.frame(n=n,correlation=NA_real_,p_value=NA_real_,status="constant_feature"))
    }
    test <- stats::cor.test(x[keep],y[keep],method=method,exact=FALSE)
    data.frame(n=n,correlation=unname(test$estimate),p_value=test$p.value,status="ok")
  })
  tab <- cbind(pairs[c("gene_x","gene_y")],do.call(rbind,stats))
  tab$FDR <- stats::p.adjust(tab$p_value,"BH")
  list(table=tab,expression=data,method=method)
}
gene_correlations <- function(result, genes=NULL, limit=20L) {
  tab <- result$table
  if (!is.null(genes)) tab <- tab[tab$gene_x %in% genes | tab$gene_y %in% genes,,drop=FALSE]
  sc_top(tab,order(tab$FDR,-abs(tab$correlation)),limit)
}
plot_gene_correlation <- function(result, gene_x, gene_y, family=sc_font()) {
  if (!any((result$table$gene_x==gene_x & result$table$gene_y==gene_y) |
           (result$table$gene_x==gene_y & result$table$gene_y==gene_x))) sc_input("Select a tested gene pair.")
  tab <- data.frame(observation=colnames(result$expression),x=as.numeric(result$expression[gene_x,]),
                    y=as.numeric(result$expression[gene_y,]))
  ggplot2::ggplot(tab[is.finite(tab$x)&is.finite(tab$y),],ggplot2::aes(x,y)) + ggplot2::geom_point() +
    ggplot2::labs(x=gene_x,y=gene_y,title=result$method) + theme_sc_minimal(family=family)
}
