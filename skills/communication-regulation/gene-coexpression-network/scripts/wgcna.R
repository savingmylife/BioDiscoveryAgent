fit_wgcna <- function(expression, power, min_module_size = 30L, merge_cut_height = 0.25,
                       network = c("signed", "unsigned", "signed hybrid"), seed = 1L) {
  sc_check_matrix_ids(expression)
  sc_numeric_matrix(expression, nonnegative = FALSE)
  network <- match.arg(network)
  if (ncol(expression) < 8L || nrow(expression) < min_module_size || min_module_size < 2L ||
      length(power) != 1L || !is.finite(power) || power <= 0) {
    sc_input("Provide replicated profiles, enough features, and an explicit WGCNA soft power.")
  }
  sc_require("WGCNA")
  if (!"package:WGCNA" %in% search()) {
    suppressPackageStartupMessages(library(WGCNA))
    on.exit(detach("package:WGCNA"), add = TRUE)
  }
  x <- t(as.matrix(expression))
  usable <- WGCNA::goodSamplesGenes(x, verbose = 0)
  if (sum(usable$goodSamples) < 8L || sum(usable$goodGenes) < min_module_size) {
    sc_input("Too few samples or genes survive native WGCNA input checks.")
  }
  filtered <- x[usable$goodSamples, usable$goodGenes, drop = FALSE]
  model <- WGCNA::blockwiseModules(filtered, power = power, networkType = network,
    TOMType = if (network == "unsigned") "unsigned" else "signed", minModuleSize = min_module_size,
    mergeCutHeight = merge_cut_height, numericLabels = FALSE, randomSeed = seed, verbose = 0, nThreads = 1L)
  list(table = data.frame(gene = colnames(filtered), module = unname(model$colors)),
       model = model, eigengenes = model$MEs, omitted_genes = colnames(x)[!usable$goodGenes],
       omitted_samples = rownames(x)[!usable$goodSamples], power = power, network = network, method = "WGCNA")
}

fit_hdwgcna <- function(object, features, power, unit_matrix = NULL, group = NULL,
                         group_col = NULL, replicate_col = NULL, reduction = "pca",
                         assay = "RNA", metacell_k = 25L, max_shared = 15L, min_cells = 50L,
                         min_module_size = 30L, experiment = "bda", tom_dir = NULL, seed = 1L) {
  sc_require("hdWGCNA", "WGCNA")
  if (!inherits(object, "Seurat") || !sc_strings(features) || length(features) < min_module_size ||
      !all(features %in% rownames(object[[assay]])) || !is.finite(power) || power <= 0 ||
      !sc_scalar(experiment) || !grepl("^[A-Za-z0-9_-]+$", experiment) || experiment %in% names(object@misc)) {
    sc_input("Use a Seurat object, valid feature names, explicit soft power and an unused experiment name.")
  }
  if (!"package:WGCNA" %in% search()) {
    suppressPackageStartupMessages(library(WGCNA))
    on.exit(detach("package:WGCNA"), add = TRUE)
  }
  if (is.null(tom_dir)) tom_dir <- tempfile("hdwgcna-")
  object <- hdWGCNA::SetupForWGCNA(object, wgcna_name = experiment, features = features)
  if (is.null(unit_matrix)) {
    sc_meta(object, c(group_col, replicate_col))
    if (!sc_scalar(group) || !sc_scalar(group_col) || !sc_scalar(replicate_col) ||
        identical(group_col, replicate_col) || !reduction %in% SeuratObject::Reductions(object) ||
        max_shared < 0L || max_shared >= metacell_k || min_cells < metacell_k) {
      sc_input("For metacells supply the target group, grouping field, biological-sample field and an existing reduction.")
    }
    object <- sc_with_seed(seed, hdWGCNA::MetacellsByGroups(object, group.by = c(group_col, replicate_col),
      ident.group = group_col, reduction = reduction, assay = assay, k = metacell_k,
      max_shared = max_shared, min_cells = min_cells, wgcna_name = experiment))
    object <- hdWGCNA::NormalizeMetacells(object, wgcna_name = experiment, verbose = FALSE)
    object <- hdWGCNA::SetDatExpr(object, group_name = group, group.by = group_col,
                                  assay = assay, layer = "data", wgcna_name = experiment)
  } else {
    sc_check_matrix_ids(unit_matrix)
    sc_numeric_matrix(unit_matrix, nonnegative = FALSE)
    if (!all(features %in% rownames(unit_matrix))) sc_input("Explicit unit matrix does not contain all network features.")
    object <- hdWGCNA::SetDatExpr(object, group_name = "sample-matrix", assay = assay,
      mat = t(as.matrix(unit_matrix[features, , drop = FALSE])), wgcna_name = experiment)
  }
  dat <- hdWGCNA::GetDatExpr(object, wgcna_name = experiment)
  if (nrow(dat) < 8L || ncol(dat) < min_module_size) sc_input("Too few usable profile units or features for hdWGCNA.")
  object <- hdWGCNA::ConstructNetwork(object, soft_power = power, minModuleSize = min_module_size,
    tom_outdir = tom_dir, wgcna_name = experiment, randomSeed = seed, useDiskCache = FALSE,
    saveConsensusTOMs = TRUE, store_tom_in_seurat = TRUE, nThreads = 1L, verbose = 0)
  native <- as.data.frame(hdWGCNA::GetModules(object, wgcna_name = experiment))
  list(table = data.frame(gene = as.character(native$gene_name), module = as.character(native$module)),
       native = native, model = object, units = rownames(dat), power = power, method = "hdWGCNA",
       experiment = experiment)
}

wgcna_modules <- function(result, modules = NULL, genes = NULL, limit = 20L) {
  tab <- result$table
  if (!is.null(modules)) tab <- tab[tab$module %in% modules, , drop = FALSE]
  if (!is.null(genes)) tab <- tab[tab$gene %in% genes, , drop = FALSE]
  sc_top(tab, order(tab$module, tab$gene), limit)
}

plot_wgcna_modules <- function(result, family = sc_font()) {
  tab <- as.data.frame(table(module = result$table$module))
  ggplot2::ggplot(tab, ggplot2::aes(module, Freq)) + ggplot2::geom_col() +
    ggplot2::labs(title = result$method, x = "Module", y = "Genes") + theme_sc_minimal(family = family)
}
