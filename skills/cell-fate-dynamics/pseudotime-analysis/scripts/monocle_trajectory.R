monocle_inputs <- function(counts, cell_metadata, root_cells) {
  sc_check_matrix_ids(counts)
  sc_numeric_matrix(counts, counts = TRUE)
  ids <- colnames(counts)
  if (!sc_strings(root_cells) || !length(root_cells) || !all(root_cells %in% ids) ||
      any(Matrix::colSums(counts) == 0)) {
    sc_input("Supply observed root cells and positive cell libraries.")
  }
  if (is.null(cell_metadata)) return(data.frame(row.names = ids))
  if (!is.data.frame(cell_metadata) || !setequal(rownames(cell_metadata), ids)) {
    sc_input("Align cell metadata row names to the count matrix column IDs.")
  }
  cell_metadata[ids, , drop = FALSE]
}

fit_monocle2 <- function(counts, ordering_genes, root_cell, seed = 1L, centers = NULL,
                         cell_metadata = NULL) {
  metadata <- monocle_inputs(counts, cell_metadata, root_cell)
  if (!sc_strings(ordering_genes) || length(ordering_genes) < 3L ||
      !all(ordering_genes %in% rownames(counts)) || length(root_cell) != 1L) {
    sc_input("Supply raw counts, at least three ordering genes and one observed root cell.")
  }
  sc_require("monocle", "DDRTree", "Biobase", "VGAM")
  if (!"package:DDRTree" %in% search()) {
    suppressPackageStartupMessages(library(DDRTree))
    on.exit(detach("package:DDRTree"), add = TRUE)
  }
  cds <- monocle::newCellDataSet(counts,
    phenoData = Biobase::AnnotatedDataFrame(metadata),
    featureData = Biobase::AnnotatedDataFrame(data.frame(gene_short_name = rownames(counts), row.names = rownames(counts))),
    expressionFamily = VGAM::negbinomial.size())
  cds <- monocle::setOrderingFilter(BiocGenerics::estimateSizeFactors(cds), ordering_genes)
  extra <- if (is.null(centers)) list() else list(ncenter = centers)
  cds <- sc_with_seed(seed, do.call(monocle::reduceDimension,
    c(list(cds = cds, reduction_method = "DDRTree", max_components = 2L), extra)))
  cds <- monocle::orderCells(cds)
  state <- Biobase::pData(cds)[root_cell, "State"]
  cds <- monocle::orderCells(cds, root_state = as.integer(as.character(state)))
  pd <- Biobase::pData(cds)
  coordinates <- t(monocle::reducedDimS(cds))
  coordinates <- coordinates[rownames(pd), , drop = FALSE]
  vertices <- t(monocle::reducedDimK(cds))
  edges <- igraph::as_data_frame(monocle::minSpanningTree(cds), what = "edges")
  tree <- data.frame(x = vertices[edges$from, 1], y = vertices[edges$from, 2],
                     xend = vertices[edges$to, 1], yend = vertices[edges$to, 2])
  list(method = "monocle2", model = cds, root_cell = root_cell, root_state = state, seed = seed,
       tree = tree,
       table = data.frame(cell_id = rownames(pd), pseudotime = pd$Pseudotime, state = pd$State,
                          x = coordinates[,1], y = coordinates[,2], row.names = NULL))
}

fit_monocle3 <- function(counts, root_cells, num_dim = 20L, neighbors = 15L, seed = 1L,
                         use_partition = TRUE, close_loop = TRUE, cell_metadata = NULL) {
  metadata <- monocle_inputs(counts, cell_metadata, root_cells)
  if (length(num_dim) != 1L || !is.finite(num_dim) || num_dim != floor(num_dim) ||
      length(neighbors) != 1L || !is.finite(neighbors) || neighbors != floor(neighbors) ||
      num_dim < 2L || num_dim >= min(dim(counts)) ||
      neighbors < 2L || neighbors >= ncol(counts)) {
    sc_input("Supply observed root cells, positive cell libraries and valid Monocle3 dimensions.")
  }
  sc_require("monocle3")
  cds <- monocle3::new_cell_data_set(counts,
    cell_metadata = metadata,
    gene_metadata = data.frame(gene_short_name = rownames(counts), row.names = rownames(counts)))
  cds <- sc_with_seed(seed, {
    preprocessed <- monocle3::preprocess_cds(cds, num_dim = num_dim)
    embedded <- monocle3::reduce_dimension(preprocessed, umap.n_neighbors = neighbors, cores = 1)
    clustered <- monocle3::cluster_cells(embedded, k = neighbors, random_seed = seed)
    monocle3::learn_graph(clustered, use_partition = use_partition, close_loop = close_loop)
  })
  cds <- monocle3::order_cells(cds, root_cells = root_cells)
  cell_ids <- colnames(cds)
  time <- monocle3::pseudotime(cds)[cell_ids]
  coords <- SingleCellExperiment::reducedDim(cds, "UMAP")[cell_ids, , drop = FALSE]
  list(method = "monocle3", model = cds, root_cells = root_cells, seed = seed,
       table = data.frame(cell_id = cell_ids, pseudotime = ifelse(is.finite(time), time, NA_real_),
                          state = unname(monocle3::partitions(cds)[cell_ids]), x = coords[,1], y = coords[,2]))
}

monocle_cells <- function(result, cells = NULL, states = NULL, limit = 20L) {
  tab <- result$table
  if (!is.null(cells)) tab <- tab[tab$cell_id %in% cells, , drop = FALSE]
  if (!is.null(states)) tab <- tab[tab$state %in% states, , drop = FALSE]
  sc_top(tab, order(tab$pseudotime), limit)
}

plot_monocle_trajectory <- function(result, family = sc_font()) {
  plot <- if (result$method == "monocle2") {
    ggplot2::ggplot(result$table, ggplot2::aes(x, y)) +
      ggplot2::geom_segment(data = result$tree, ggplot2::aes(x, y, xend = xend, yend = yend)) +
      ggplot2::geom_point(ggplot2::aes(colour = pseudotime)) +
      ggplot2::scale_colour_viridis_c() + ggplot2::labs(x = "DDRTree 1", y = "DDRTree 2") +
      theme_sc_minimal(family = family)
  } else {
    monocle3::plot_cells(result$model, color_cells_by = "pseudotime", label_cell_groups = FALSE,
                          label_leaves = FALSE, label_branch_points = FALSE)
  }
  plot + ggplot2::theme(text = ggplot2::element_text(family = family))
}
