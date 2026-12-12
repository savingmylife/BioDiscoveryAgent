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
       model = model, eigengenes = model$MEs, expression = filtered, omitted_genes = colnames(x)[!usable$goodGenes],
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

wgcna_soft_threshold <- function(expression, powers, network = c("signed", "unsigned", "signed hybrid")) {
  sc_check_matrix_ids(expression)
  sc_numeric_matrix(expression, nonnegative = FALSE)
  network <- match.arg(network)
  if (!is.numeric(powers) || !length(powers) || any(!is.finite(powers) | powers <= 0)) {
    sc_input("Supply positive candidate soft powers.")
  }
  sc_require("WGCNA")
  data <- t(as.matrix(expression))
  good <- WGCNA::goodSamplesGenes(data, verbose = 0)
  if (sum(good$goodSamples) < 8L || sum(good$goodGenes) < 3L) sc_input("Too few usable profiles or genes.")
  native <- WGCNA::pickSoftThreshold(data[good$goodSamples, good$goodGenes, drop = FALSE],
                                     powerVector = sort(unique(powers)), networkType = network, verbose = 0)
  list(table = native$fitIndices, power_estimate = native$powerEstimate, network = network)
}

wgcna_network_data <- function(result, expression = NULL) {
  if (identical(result$method, "hdWGCNA")) {
    data <- hdWGCNA::GetDatExpr(result$model, wgcna_name = result$experiment)
    if (!identical(rownames(data), result$units)) sc_input("hdWGCNA expression units are misaligned.")
    return(data[, result$table$gene, drop = FALSE])
  }
  if (!identical(result$method, "WGCNA")) sc_input("Supply a WGCNA or hdWGCNA fit.")
  if (is.null(expression) && !is.null(result$expression)) return(result$expression)
  sc_check_matrix_ids(expression)
  if (!all(result$table$gene %in% rownames(expression)) ||
      !all(rownames(result$eigengenes) %in% colnames(expression))) {
    sc_input("Supply the original WGCNA expression with the fitted genes and profile IDs.")
  }
  t(as.matrix(expression[result$table$gene, rownames(result$eigengenes), drop = FALSE]))
}

wgcna_eigengene_matrix <- function(result) {
  if (identical(result$method, "WGCNA")) return(result$eigengenes)
  data <- wgcna_network_data(result)
  WGCNA::moduleEigengenes(data, colors = result$table$module, excludeGrey = TRUE)$eigengenes
}

wgcna_eigengenes <- function(result, modules = NULL, profiles = NULL, limit = 20L) {
  me <- wgcna_eigengene_matrix(result)
  if (!is.null(modules)) me <- me[, intersect(paste0("ME", modules), names(me)), drop = FALSE]
  if (!is.null(profiles)) me <- me[intersect(profiles, rownames(me)), , drop = FALSE]
  sc_top(data.frame(profile = rownames(me), me, check.names = FALSE), limit = limit)
}

wgcna_hubs <- function(result, modules, expression = NULL, limit = 20L) {
  if (!length(modules) || !all(modules %in% setdiff(result$table$module, "grey"))) {
    sc_input("Choose existing non-grey modules.")
  }
  data <- wgcna_network_data(result, expression)
  me <- wgcna_eigengene_matrix(result)
  type <- if (is.null(result$network)) "signed" else result$network
  rows <- do.call(rbind, lapply(unique(modules), function(m) {
    genes <- result$table$gene[result$table$module == m]
    x <- data[, genes, drop = FALSE]
    kme <- WGCNA::signedKME(x, me[, paste0("ME", m), drop = FALSE])[[1L]]
    connectivity <- WGCNA::intramodularConnectivity.fromExpr(
      x, colors = rep(m, length(genes)), power = result$power, networkType = type,
      getWholeNetworkConnectivity = FALSE)
    data.frame(gene = genes, module = m, kME = kme, kWithin = connectivity)
  }))
  score <- if (type == "unsigned") abs(rows$kME) else rows$kME
  sc_top(rows, order(-score, -rows$kWithin), limit)
}

wgcna_trait_association <- function(result, metadata, traits, unit_col, modules = NULL,
                                    method = c("pearson", "spearman"), limit = 20L) {
  method <- match.arg(method)
  if (!length(traits) || !sc_scalar(unit_col)) sc_input("Specify traits and a biological-unit column.")
  me <- wgcna_eigengene_matrix(result)
  md <- sc_query_metadata(rownames(me), metadata, unique(c(unit_col, traits)))
  if (!sc_strings(as.character(md[[unit_col]]))) sc_input("Use one profile per independent biological unit.")
  if (!all(vapply(md[traits], is.numeric, logical(1)))) sc_input("Specify numeric traits with an explicit encoding.")
  if (is.null(modules)) modules <- setdiff(sub("^ME", "", names(me)), "grey")
  if (!length(modules) || !all(paste0("ME", modules) %in% names(me))) sc_input("Choose fitted modules.")
  tab <- do.call(rbind, lapply(unique(modules), function(m) {
    do.call(rbind, lapply(unique(traits), function(trait) {
      x <- me[[paste0("ME", m)]]
      y <- md[[trait]]
      keep <- is.finite(x) & is.finite(y)
      fit <- if (sum(keep) >= 4L && length(unique(x[keep])) > 1L && length(unique(y[keep])) > 1L)
        stats::cor.test(x[keep], y[keep], method = method, exact = FALSE) else NULL
      data.frame(module = m, trait = trait, n = sum(keep),
                 correlation = if (is.null(fit)) NA_real_ else unname(fit$estimate),
                 p_value = if (is.null(fit)) NA_real_ else fit$p.value)
    }))
  }))
  tab$FDR <- stats::p.adjust(tab$p_value, "BH")
  sc_top(tab, order(tab$FDR, -abs(tab$correlation)), limit)
}

plot_wgcna_traits <- function(associations, family = sc_font()) {
  ggplot2::ggplot(associations, ggplot2::aes(trait, module, fill = correlation)) +
    ggplot2::geom_tile() + ggplot2::scale_fill_gradient2(limits = c(-1, 1)) +
    theme_sc_minimal(family = family)
}

plot_wgcna_soft_threshold <- function(result, family = sc_font()) {
  ggplot2::ggplot(result$table, ggplot2::aes(Power, SFT.R.sq)) +
    ggplot2::geom_point() + ggplot2::geom_line() +
    ggplot2::labs(y = "Scale-free topology fit (R²)") + theme_sc_minimal(family = family)
}
