fit_coexpression_network <- function(expression, min_correlation=0.7, method=c("pearson","spearman"),
                                     network=c("positive","absolute")) {
  sc_check_matrix_ids(expression)
  sc_numeric_matrix(expression,nonnegative=FALSE)
  method <- match.arg(method)
  network <- match.arg(network)
  if (ncol(expression)<5L || nrow(expression)<2L || length(min_correlation)!=1L ||
      !is.finite(min_correlation) || min_correlation<=0 || min_correlation>1) {
    sc_input("Use at least five observations, two genes and a correlation threshold in (0,1].")
  }
  sc_require("igraph")
  x <- as.matrix(expression)
  variable <- apply(x,1,stats::sd)>0
  if (sum(variable)<2L) sc_input("Use at least two nonconstant genes.")
  associations <- stats::cor(t(x[variable,,drop=FALSE]),method=method)
  strength <- if (network=="absolute") abs(associations) else associations
  ix <- which(upper.tri(strength) & strength>=min_correlation,arr.ind=TRUE)
  edges <- data.frame(from=rownames(associations)[ix[,1]],to=colnames(associations)[ix[,2]],
                      correlation=associations[ix],weight=strength[ix])
  graph <- igraph::graph_from_data_frame(edges,directed=FALSE,vertices=data.frame(name=rownames(x)[variable]))
  modules <- if (nrow(edges)) igraph::membership(igraph::cluster_walktrap(graph,weights=igraph::E(graph)$weight)) else
    stats::setNames(seq_len(igraph::vcount(graph)),igraph::V(graph)$name)
  degree <- igraph::degree(graph)
  vertices <- data.frame(gene=names(modules),module=unname(modules),degree=unname(degree[names(modules)]))
  list(status=if (nrow(edges)) "ok" else "no_edges",table=vertices,edges=edges,graph=graph,
       omitted_constant=rownames(x)[!variable],method=method,network=network,min_correlation=min_correlation)
}
coexpression_genes <- function(result, modules=NULL, genes=NULL, limit=20L) {
  tab <- result$table
  if (!is.null(modules)) tab <- tab[tab$module %in% modules,,drop=FALSE]
  if (!is.null(genes)) tab <- tab[tab$gene %in% genes,,drop=FALSE]
  sc_top(tab,order(-tab$degree,tab$gene),limit)
}
plot_coexpression_modules <- function(result, family=sc_font()) {
  tab <- as.data.frame(table(module=result$table$module))
  ggplot2::ggplot(tab,ggplot2::aes(module,Freq)) + ggplot2::geom_col() +
    ggplot2::labs(x="Walktrap module",y="Genes") + theme_sc_minimal(family=family)
}
