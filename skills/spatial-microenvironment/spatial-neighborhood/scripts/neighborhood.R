spatial_neighbor_edges <- function(coordinates, k, blocks) {
  sc_check_matrix_ids(coordinates)
  if (!is.matrix(coordinates) || ncol(coordinates)<2L || any(!is.finite(coordinates)) ||
      length(k)!=1L || !is.finite(k) || k<1L || k!=floor(k)) {
    sc_input("Use finite spot-by-coordinate data and a valid k.")
  }
  spot <- rownames(coordinates)
  if (is.null(blocks)) blocks <- stats::setNames(rep("all",length(spot)),spot)
  if (!sc_strings(names(blocks)) || !setequal(spot,names(blocks))) sc_input("Block labels must be named by every spot.")
  slices <- split(seq_along(spot),sc_labels(blocks[spot],"block"))
  if (any(lengths(slices)<=k)) sc_input("Each block must have more spots than k.")
  sc_require("FNN")
  edges <- do.call(rbind,lapply(slices,function(ids) {
    nn <- FNN::get.knn(coordinates[ids,,drop=FALSE],k=k)$nn.index
    data.frame(from=rep(ids,each=k),to=ids[as.vector(t(nn))])
  }))
  list(edges=edges, slices=slices, blocks=blocks[spot])
}

fit_spatial_neighborhood <- function(coordinates, labels, k=6L, blocks=NULL, permutations=199L, seed=1L) {
  spot <- rownames(coordinates)
  if (length(permutations)!=1L || !is.finite(permutations) || permutations<1L || permutations!=floor(permutations) ||
      !sc_strings(names(labels)) || !setequal(spot,names(labels))) {
    sc_input("Use matching spot type labels and a valid permutation count.")
  }
  label <- factor(sc_labels(labels[spot],"spot type"))
  graph <- spatial_neighbor_edges(coordinates,k,blocks)
  edges <- graph$edges
  slices <- graph$slices
  n <- nlevels(label)
  count <- function(categories) {
    tabulate(categories[edges$from]+n*(categories[edges$to]-1L),nbins=n*n)
  }
  observed <- count(as.integer(label))
  result <- sc_with_seed(seed,{
    total <- numeric(n*n); upper <- integer(n*n)
    for (i in seq_len(permutations)) {
      perm <- as.integer(label)
      for (ids in slices) perm[ids] <- perm[ids][sample.int(length(ids))]
      value <- count(perm)
      total <- total+value
      upper <- upper+(value>=observed)
    }
    list(expected=total/permutations,p=(upper+1)/(permutations+1))
  })
  tab <- expand.grid(source=levels(label),target=levels(label),stringsAsFactors=FALSE)
  tab$observed <- observed
  tab$expected <- result$expected
  tab$excess <- tab$observed-tab$expected
  tab$p_enrichment <- result$p
  tab$FDR <- stats::p.adjust(result$p,"BH")
  list(table=tab,edges=data.frame(source=spot[edges$from],target=spot[edges$to]),
       blocks=graph$blocks,k=k,permutations=permutations,seed=seed)
}

summarize_spatial_abundance <- function(coordinates, abundance, k = 6L, blocks = NULL) {
  sc_check_matrix_ids(abundance)
  sc_numeric_matrix(abundance)
  if (!sc_strings(rownames(coordinates)) || !setequal(rownames(coordinates), rownames(abundance))) {
    sc_input("Coordinate and abundance rows must have the same unique spot IDs.")
  }
  # Keep nearest-neighbor tie handling stable under row permutations.
  spots <- sort(rownames(coordinates), method = "radix")
  graph <- spatial_neighbor_edges(coordinates[spots, , drop = FALSE], k, blocks)
  values <- as.matrix(abundance[spots, , drop = FALSE])
  edges <- graph$edges
  products <- crossprod(values[edges$from, , drop = FALSE], values[edges$to, , drop = FALSE])
  table <- expand.grid(source = colnames(values), target = colnames(values), stringsAsFactors = FALSE)
  table$mean_product <- as.numeric(products) / nrow(edges)
  list(table = table, edges = data.frame(source = spots[edges$from], target = spots[edges$to]),
       blocks = graph$blocks, k = k)
}
spatial_neighbors <- function(result, sources=NULL, targets=NULL, limit=20L) {
  tab <- result$table
  if (!is.null(sources)) tab <- tab[tab$source %in% sources,,drop=FALSE]
  if (!is.null(targets)) tab <- tab[tab$target %in% targets,,drop=FALSE]
  sc_top(tab,order(tab$FDR,-tab$excess),limit)
}
plot_spatial_neighbors <- function(result, family=sc_font()) {
  ggplot2::ggplot(result$table,ggplot2::aes(source,target,fill=excess)) +
    ggplot2::geom_tile() + ggplot2::scale_fill_gradient2(low="#2166AC",mid="white",high="#B2182B") +
    ggplot2::labs(x="Source spot type",y="Neighbor spot type",fill="Observed − expected") +
    theme_sc_minimal(family=family)
}

spatial_neighbor_composition <- function(result, labels, sources = NULL, limit = 20L) {
  edges <- result$edges
  ids <- unique(c(edges$source, edges$target))
  if (!sc_strings(names(labels)) || !all(ids %in% names(labels))) {
    sc_input("Supply spot-named observed labels for the fitted graph.")
  }
  if (!is.null(sources)) edges <- edges[edges$source %in% sources, , drop = FALSE]
  if (!nrow(edges)) return(data.frame())
  source <- sc_labels(labels[edges$source], "source label")
  target <- sc_labels(labels[edges$target], "neighbor label")
  block <- result$blocks[edges$source]
  if (anyNA(block) || !all(block == result$blocks[edges$target])) sc_input("Edges cross recorded blocks.")
  rows <- stats::aggregate(list(edges = rep(1L, nrow(edges))),
                           list(block = block, source = source, target = target), sum)
  rows$fraction <- rows$edges / ave(rows$edges, rows$block, rows$source, FUN = sum)
  sc_top(rows, order(rows$block, rows$source, -rows$fraction), limit)
}

spatial_abundance_colocation <- function(result, abundance, cell_types, limit = 20L) {
  sc_check_matrix_ids(abundance)
  sc_numeric_matrix(abundance)
  if (!length(cell_types) || !sc_strings(cell_types) || !all(cell_types %in% colnames(abundance))) {
    sc_input("Choose measured cell types.")
  }
  edges <- result$edges
  if (!all(c(edges$source, edges$target) %in% rownames(abundance))) sc_input("Spot weights do not match the graph.")
  block <- result$blocks[edges$source]
  if (anyNA(block) || !all(block == result$blocks[edges$target])) sc_input("Edges cross recorded blocks.")
  tab <- do.call(rbind, lapply(split(edges, block), function(e) {
    from <- as.matrix(abundance[e$source, cell_types, drop = FALSE])
    to <- as.matrix(abundance[e$target, cell_types, drop = FALSE])
    out <- expand.grid(source = cell_types, target = cell_types, stringsAsFactors = FALSE)
    out$block <- unname(result$blocks[e$source[1L]])
    out$edges <- nrow(e)
    out$mean_product <- as.numeric(crossprod(from, to)) / nrow(e)
    out$endpoint_product <- as.numeric(outer(colMeans(from), colMeans(to)))
    out$centered_product <- out$mean_product - out$endpoint_product
    out
  }))
  sc_top(tab, order(tab$block, -abs(tab$centered_product)), limit)
}

plot_spatial_colocation <- function(rows, family = sc_font()) {
  ggplot2::ggplot(rows, ggplot2::aes(source, target, fill = centered_product)) +
    ggplot2::geom_tile() + ggplot2::facet_wrap(~block) + ggplot2::scale_fill_gradient2() +
    ggplot2::labs(fill = "Centered edge product") + theme_sc_minimal(family = family)
}
