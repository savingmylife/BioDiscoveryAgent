monocle_inputs <- function(counts, cell_metadata, root_cells) {
  sc_check_matrix_ids(counts)
  sc_numeric_matrix(counts, counts = TRUE)
  if (!is.data.frame(cell_metadata) || !sc_strings(rownames(cell_metadata)) ||
      !setequal(rownames(cell_metadata), colnames(counts))) {
    sc_input("Align cell metadata row names to the unique count matrix column names.")
  }
  if (!is.character(root_cells) || !length(root_cells) || anyDuplicated(root_cells) ||
      !all(root_cells %in% colnames(counts))) {
    sc_input("Supply observed cell IDs for the noninteractive trajectory root.")
  }
  if (any(Matrix::colSums(counts) <= 0)) sc_input("Exclude zero-library cells before fitting.")
  cell_metadata[colnames(counts), , drop = FALSE]
}

fit_monocle2 <- function(counts, cell_metadata, ordering_genes, root_cell, ncenter = NULL, seed = 1L) {
  metadata <- monocle_inputs(counts, cell_metadata, root_cell)
  if (length(root_cell) != 1L || !is.character(ordering_genes) || length(ordering_genes) < 3L ||
      anyDuplicated(ordering_genes) || !all(ordering_genes %in% rownames(counts))) {
    sc_input("Supply one root cell and at least three distinct observed ordering genes.")
  }
  sc_require("monocle", "DDRTree", "VGAM", "Biobase", "BiocGenerics")
  # The native DDRTree extension resolves functions from the attached package environment.
  if (!"package:DDRTree" %in% search()) {
    suppressPackageStartupMessages(library("DDRTree", character.only = TRUE))
    on.exit(detach("package:DDRTree", unload = FALSE, character.only = TRUE), add = TRUE)
  }
  feature <- data.frame(gene_short_name = rownames(counts), row.names = rownames(counts))
  cds <- monocle::newCellDataSet(counts, phenoData = Biobase::AnnotatedDataFrame(metadata),
    featureData = Biobase::AnnotatedDataFrame(feature), expressionFamily = VGAM::negbinomial.size())
  cds <- BiocGenerics::estimateSizeFactors(cds)
  cds <- monocle::setOrderingFilter(cds, ordering_genes)
  cds <- sc_with_seed(seed, {
    args <- list(cds = cds, reduction_method = "DDRTree", max_components = 2L)
    if (!is.null(ncenter)) args$ncenter <- ncenter
    cds <- do.call(monocle::reduceDimension, args)
    cds <- monocle::orderCells(cds)
    state <- as.integer(as.character(Biobase::pData(cds)[root_cell, "State"]))
    if (is.na(state)) sc_input("The root cell has no inferred Monocle2 state.")
    monocle::orderCells(cds, root_state = state)
  })
  ordered <- Biobase::pData(cds)
  cells <- data.frame(cell_id = rownames(ordered), pseudotime = ordered$Pseudotime,
    state = ordered$State, row.names = NULL)
  list(method = "Monocle2", model = cds, cells = cells, root_cells = root_cell,
    root_state = ordered[root_cell, "State"], ordering_genes = ordering_genes, seed = seed,
    versions = c(monocle = as.character(utils::packageVersion("monocle")),
      igraph = as.character(utils::packageVersion("igraph"))))
}

fit_monocle3 <- function(counts, cell_metadata, root_cells, num_dim = 30L, k = 20L,
                         use_partition = TRUE, close_loop = TRUE, seed = 1L) {
  metadata <- monocle_inputs(counts, cell_metadata, root_cells)
  if (length(num_dim) != 1L || !is.finite(num_dim) || num_dim != floor(num_dim) ||
      num_dim < 2L || num_dim >= min(dim(counts)) ||
      length(k) != 1L || !is.finite(k) || k != floor(k) || k < 2L || k >= ncol(counts)) {
    sc_input("Use num_dim below the matrix dimensions and k between 2 and the number of cells minus one.")
  }
  sc_require("monocle3")
  features <- data.frame(gene_short_name = rownames(counts), row.names = rownames(counts))
  cds <- sc_with_seed(seed, {
    cds <- monocle3::new_cell_data_set(counts, cell_metadata = metadata, gene_metadata = features)
    cds <- monocle3::preprocess_cds(cds, num_dim = num_dim)
    cds <- monocle3::reduce_dimension(cds, reduction_method = "UMAP", cores = 1)
    cds <- monocle3::cluster_cells(cds, reduction_method = "UMAP", k = k, random_seed = seed)
    cds <- monocle3::learn_graph(cds, use_partition = use_partition, close_loop = close_loop)
    monocle3::order_cells(cds, root_cells = root_cells)
  })
  ids <- colnames(cds)
  time <- monocle3::pseudotime(cds)[ids]
  time[!is.finite(time)] <- NA_real_
  cells <- data.frame(cell_id = ids, pseudotime = unname(time),
    cluster = unname(monocle3::clusters(cds)[ids]), partition = unname(monocle3::partitions(cds)[ids]))
  list(method = "Monocle3", model = cds, cells = cells, root_cells = root_cells, seed = seed,
    versions = c(monocle3 = as.character(utils::packageVersion("monocle3"))))
}

monocle_pseudotime_cells <- function(result, cells = NULL, limit = 20L) {
  tab <- result$cells
  if (!is.null(cells)) tab <- tab[tab$cell_id %in% cells, , drop = FALSE]
  sc_top(tab, order(tab$pseudotime, tab$cell_id), limit)
}

plot_monocle_pseudotime <- function(result) {
  if (identical(result$method, "Monocle2")) {
    return(monocle::plot_cell_trajectory(result$model, color_by = "Pseudotime"))
  }
  if (identical(result$method, "Monocle3")) {
    return(monocle3::plot_cells(result$model, color_cells_by = "pseudotime",
      label_cell_groups = FALSE, label_branch_points = FALSE, label_leaves = FALSE))
  }
  sc_input("Supply a fitted Monocle2 or Monocle3 trajectory.")
}
