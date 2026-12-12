fit_pseudotime <- function(embedding, clusters, root, end=NULL) {
  sc_check_matrix_ids(embedding)
  if (!is.matrix(embedding) || ncol(embedding) < 2L || any(!is.finite(embedding)) ||
      !sc_strings(names(clusters)) || !setequal(names(clusters),rownames(embedding))) {
    sc_input("Use a finite cell-by-dimension matrix and cell-named cluster labels.")
  }
  ids <- rownames(embedding)
  clusters <- stats::setNames(sc_labels(clusters[ids],"clusters"),ids)
  if (length(root)!=1L || !root %in% clusters || !all(end %in% clusters) || root %in% end ||
      length(unique(clusters))<2L) sc_input("Choose an observed root and optional distinct observed terminal clusters.")
  sc_require("slingshot")
  fit <- slingshot::slingshot(embedding,clusterLabels=clusters,start.clus=root,end.clus=end)
  time <- slingshot::slingPseudotime(fit)
  weights <- slingshot::slingCurveWeights(fit)
  all_time <- slingshot::slingPseudotime(fit,na=FALSE)
  list(model=fit,embedding=embedding,clusters=clusters,pseudotime=time,model_time=all_time,
       weights=weights,lineages=slingshot::slingLineages(fit),root=root)
}
pseudotime_cells <- function(result, lineage, cells=NULL, limit=20L) {
  if (!lineage %in% colnames(result$pseudotime)) sc_input("Choose an inferred lineage name.")
  cells <- if (is.null(cells)) rownames(result$pseudotime) else intersect(cells,rownames(result$pseudotime))
  tab <- data.frame(cell_id=cells,cluster=unname(result$clusters[cells]),
                    pseudotime=unname(result$pseudotime[cells,lineage]),weight=unname(result$weights[cells,lineage]))
  sc_top(tab,order(tab$pseudotime),limit)
}
plot_pseudotime <- function(result, lineage, family=sc_font()) {
  tab <- pseudotime_cells(result,lineage,limit=NULL)
  tab$x <- result$embedding[tab$cell_id,1]
  tab$y <- result$embedding[tab$cell_id,2]
  curve <- slingshot::slingCurves(result$model)[[lineage]]
  path <- data.frame(x=curve$s[curve$ord,1],y=curve$s[curve$ord,2])
  ggplot2::ggplot(tab,ggplot2::aes(x,y,colour=pseudotime)) + ggplot2::geom_point() +
    ggplot2::geom_path(data=path,ggplot2::aes(x,y),inherit.aes=FALSE) +
    ggplot2::scale_colour_viridis_c(na.value="grey80") +
    ggplot2::labs(x=colnames(result$embedding)[1],y=colnames(result$embedding)[2],title=lineage) +
    theme_sc_minimal(family=family)
}
