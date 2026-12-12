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

trajectory_overview <- function(result, metadata = NULL, group_by = character(), lineages = NULL, limit = 20L) {
  slingshot <- !is.null(result$pseudotime)
  if (slingshot) {
    ids <- rownames(result$pseudotime)
    paths <- result$lineages
    chosen <- if (is.null(lineages)) names(paths) else lineages
    if (!length(chosen) || !all(chosen %in% names(paths))) sc_input("Choose observed lineage names.")
    time <- result$pseudotime[, chosen, drop = FALSE]
    topology <- do.call(rbind, lapply(names(paths), function(name) {
      path <- paths[[name]]
      data.frame(lineage = name, from = head(path, -1), to = tail(path, -1))
    }))
    graph_edges <- unique(topology[c("from", "to")])
    branches <- names(which(table(graph_edges$from) > 1L))
    terminals <- data.frame(lineage = names(paths), terminal = vapply(paths, tail, character(1), n = 1))
    root <- result$root
    root_cells <- NULL
    method <- "Slingshot"
  } else {
    tab <- result$table
    method <- result$method
    if (!method %in% c("monocle2", "monocle3")) sc_input("Supply a Slingshot or canonical Monocle fit.")
    ids <- tab$cell_id
    if (!is.null(lineages)) sc_input("Monocle graphs do not provide Slingshot lineage assignments.")
    time <- matrix(tab$pseudotime, dimnames = list(ids, "graph"))
    if (method == "monocle2") {
      graph <- monocle::minSpanningTree(result$model)
      root <- result$root_state
      root_cells <- result$root_cell
    } else {
      graph <- monocle3::principal_graph(result$model)[["UMAP"]]
      root <- monocle3::principal_graph_aux(result$model)[["UMAP"]]$root_pr_nodes
      root_cells <- result$root_cells
    }
    topology <- igraph::as_data_frame(graph, what = "edges")[c("from", "to")]
    degree <- igraph::degree(graph)
    branches <- names(degree[degree > 2L])
    terminals <- data.frame(vertex = names(degree[degree == 1L]))
    if (!length(group_by)) {
      metadata <- data.frame(state = tab$state, row.names = ids)
      group_by <- "state"
    }
  }
  md <- sc_query_metadata(ids, metadata, group_by)
  groups <- sc_groups(md, group_by)
  distributions <- do.call(rbind, lapply(colnames(time), function(name) {
    do.call(rbind, lapply(groups, function(i) {
      d <- sc_distribution(time[i, name])
      d$lineage <- name
      d$unassigned <- d$n - d$observed
      d$assigned_fraction <- d$observed / d$n
      total <- sum(is.finite(time[, name]))
      d$share_of_lineage <- if (total) d$observed / total else NA_real_
      cbind(md[i[1], , drop = FALSE], d, row.names = NULL)
    }))
  }))
  coverage <- do.call(rbind, lapply(colnames(time), function(name) {
    cbind(lineage = name, sc_distribution(time[, name]))
  }))
  list(method = method, root = root, root_cells = root_cells,
       lineage_count = if (slingshot) length(paths) else NA_integer_,
       branches = branches, terminals = sc_top(terminals, limit = limit),
       topology = sc_top(topology, limit = limit), topology_edges = nrow(topology),
       unassigned_all = sum(rowSums(is.finite(time)) == 0L), coverage = coverage,
       distributions = sc_top(distributions, limit = limit), distribution_rows = nrow(distributions))
}

plot_trajectory_overview <- function(result, lineages = names(result$lineages), family = sc_font()) {
  if (is.null(result$lineages)) return(plot_monocle_trajectory(result, family))
  if (!length(lineages) || !all(lineages %in% names(result$lineages))) sc_input("Choose observed lineages.")
  fit <- slingshot::slingCurves(result$model)
  paths <- do.call(rbind, lapply(lineages, function(name) {
    curve <- fit[[name]]
    data.frame(lineage = name, x = curve$s[curve$ord, 1], y = curve$s[curve$ord, 2])
  }))
  cells <- data.frame(x = result$embedding[, 1], y = result$embedding[, 2], cluster = unname(result$clusters))
  ggplot2::ggplot(cells, ggplot2::aes(x, y)) +
    ggplot2::geom_point(colour = "grey65", alpha = .45) +
    ggplot2::geom_path(data = paths, ggplot2::aes(colour = lineage), linewidth = .7) +
    theme_sc_minimal(family = family)
}
