fit_tdeseq <- function(counts, normalized = NULL, metadata, genes, sample, stage, covariates = character(),
                       fit_model = c("lmm", "lm"), min_cells = 3L, seed = 1L,
                       pct = 0.1, min_lfc = 0, fdr = 0.05) {
  sc_check_matrix_ids(counts)
  sc_numeric_matrix(counts, counts = TRUE)
  fit_model <- match.arg(fit_model)
  fields <- c(sample, stage, covariates)
  ids <- colnames(counts)
  if (!is.data.frame(metadata) || !setequal(ids, rownames(metadata)) ||
      !all(fields %in% names(metadata)) || anyDuplicated(fields) || anyNA(metadata[fields]) ||
      !is.numeric(metadata[[stage]]) || any(!is.finite(metadata[[stage]])) ||
      length(unique(metadata[[stage]])) < 3L || any(table(metadata[[stage]]) < min_cells) ||
      !sc_strings(genes) || !length(genes) || !all(genes %in% rownames(counts))) {
    sc_input("Use aligned counts, log-normalized values, valid genes and numeric stages with sufficient cells.")
  }
  metadata <- metadata[ids, fields, drop = FALSE]
  if (fit_model == "lmm" && length(unique(metadata[[sample]])) < 3L) {
    sc_input("The mixed-effects fit requires at least three biological samples.")
  }
  if (any(Matrix::colSums(counts) <= 0)) sc_input("Exclude zero-library cells before fitting.")
  sc_require("TDEseq")
  if (is.null(normalized)) normalized <- TDEseq::NormDataTDEseq(data = counts, verbose = FALSE)
  sc_check_matrix_ids(normalized)
  sc_numeric_matrix(normalized, nonnegative = FALSE)
  if (!setequal(rownames(counts), rownames(normalized)) || !setequal(ids, colnames(normalized))) {
    sc_input("Align normalized expression to counts by IDs.")
  }
  normalized <- normalized[rownames(counts), ids, drop = FALSE]
  stages <- sort(unique(metadata[[stage]]))
  stage_grid <- data.frame(stage_index = seq_along(stages) - 1L, stage = stages)
  # The native cell-based model uses consecutive ranks for its spline basis.
  # Pass the original labels so native ChangePoint is reported on the supplied grid.
  obj <- TDEseq::CreateTDEseqObject(counts = counts, data = normalized, meta.data = metadata)
  obj <- sc_with_seed(seed, TDEseq::tdeseq(obj, features = genes, num.core = 1L, verbose = FALSE,
    tde.param = list(sample.var = sample, stage.var = stage, cov.var = if (length(covariates)) covariates,
                     fit.model = fit_model, pct = pct, tde.thr = fdr, lfc = min_lfc, max.gcells = Inf,
                     min.tcells = min_cells, mod = "FastLMM")))
  native <- as.data.frame(TDEseq::GetTDEseqAssayData(obj, slot = "tde"))
  fitted <- TDEseq::GetTDEseqAssayData(obj, slot = "fit")
  if (length(fitted) && !identical(colnames(fitted), as.character(stage_grid$stage_index))) {
    sc_input("TDEseq returned an unexpected fitted stage index; cannot align it to sampling times.")
  }
  if (length(fitted)) colnames(fitted) <- as.character(stage_grid$stage)
  list(table = native, model = obj, fit_model = fit_model, stage = stage, sample = sample,
       seed = seed, method = "TDEseq", fitted = fitted, stage_grid = stage_grid,
       time_scale = "ordinal_stage")
}

tdeseq_results <- function(result, genes = NULL, limit = 20L, pattern = NULL, max_fdr = NULL) {
  tab <- result$table
  if (!is.null(genes)) {
    field <- intersect(c("gene", "feature", "features", "Gene"), names(tab))
    key <- if (length(field)) tab[[field[1]]] else rownames(tab)
    tab <- tab[key %in% genes, , drop = FALSE]
  }
  if (!is.null(pattern)) tab <- tab[tab$pattern %in% pattern, , drop = FALSE]
  if (!is.null(max_fdr)) tab <- tab[which(tab$padj <= max_fdr), , drop = FALSE]
  sc_top(tab, limit = limit)
}

plot_tdeseq_pattern <- function(result, genes, family = sc_font()) {
  points <- tdeseq_curves(result, genes, limit = NULL)
  ggplot2::ggplot(points, ggplot2::aes(stage, fitted, colour = gene, group = gene)) +
    ggplot2::geom_line() + ggplot2::geom_point() +
    ggplot2::labs(x = "Sampling stage", y = "Fitted log expression") +
    theme_sc_minimal(family = family)
}

tdeseq_curves <- function(result, genes, limit = 20L) {
  fitted <- result$fitted
  if (!sc_strings(genes) || !length(genes) || !all(genes %in% rownames(fitted))) {
    sc_input("Choose genes with native TDEseq fitted values.")
  }
  time <- result$stage_grid$stage
  rows <- do.call(rbind, lapply(genes, function(gene) {
    data.frame(gene = gene, stage = time, fitted = as.numeric(fitted[gene, ]))
  }))
  sc_top(rows, limit = limit)
}

fit_dynamic_modules <- function(result, genes, modules = 3L, points = 60L) {
  if (!sc_strings(genes) || !length(genes) || modules < 2L || modules > length(genes) || points < 3L) {
    sc_input("Choose distinct genes, a valid module count and at least three grid points.")
  }
  long <- if (identical(result$method, "TDEseq")) {
    tab <- tdeseq_curves(result, genes, limit = NULL)
    data.frame(gene = tab$gene, lineage = "stages", time = tab$stage, value = tab$fitted)
  } else do.call(rbind, lapply(genes, function(gene) {
    d <- dynamic_expression_curve(result, gene, points)
    data.frame(gene = gene, lineage = d$lineage, time = d$time, value = d$yhat)
  }))
  curves <- split(long, factor(long$gene, levels = genes))
  grid <- curves[[1]][c("lineage", "time")]
  if (!all(vapply(curves, function(curve) isTRUE(all.equal(unname(as.matrix(curve[c("lineage","time")])),
                                                            unname(as.matrix(grid)))), logical(1)))) {
    sc_input("Fitted gene curves must share lineage and time grids.")
  }
  matrix <- do.call(rbind, lapply(curves, function(curve) curve$value))
  keep <- apply(matrix, 1L, function(values) all(is.finite(values)) && stats::sd(values) > 0)
  if (sum(keep) < modules) sc_input("Too few finite nonconstant fitted curves for the requested modules.")
  scaled <- t(scale(t(matrix[keep, , drop = FALSE])))
  tree <- stats::hclust(stats::dist(scaled), method = "average")
  membership <- stats::cutree(tree, k = modules)
  table <- data.frame(gene = names(membership), module = unname(membership))
  long <- long[long$gene %in% table$gene, , drop = FALSE]
  long$module <- membership[long$gene]
  long$scaled <- as.numeric(t(scaled))
  list(table = table, curves = long, tree = tree, omitted = genes[!keep], points = nrow(grid),
       axis = if (identical(result$method, "TDEseq")) "Stage" else "Pseudotime")
}

dynamic_module_genes <- function(result, modules = NULL, limit = 20L, module = NULL) {
  tab <- result$table
  if (!is.null(module)) {
    if (!is.null(modules)) sc_input("Supply only one of modules and module.")
    modules <- module
  }
  if (!is.null(modules)) tab <- tab[tab$module %in% modules, , drop = FALSE]
  sc_top(tab, order(tab$module, tab$gene), limit)
}

plot_dynamic_modules <- function(result, family = sc_font()) {
  p <- result$curves
  ggplot2::ggplot(p, ggplot2::aes(time, scaled, group = gene)) +
    ggplot2::geom_line(alpha = 0.5) + ggplot2::facet_grid(module ~ lineage, scales = "free_x") +
    ggplot2::labs(x = result$axis, y = "Standardized fitted expression") + theme_sc_minimal(family = family)
}
