fit_tdeseq <- function(counts, cell_metadata, sample_col, stage_col, genes = rownames(counts),
                       normalized = NULL, fit_model = c("lmm", "lm"), covariates = NULL,
                       min_cells = 3L, pct = 0.1, min_lfc = 0, fdr = 0.05, seed = 1L) {
  fit_model <- match.arg(fit_model)
  sc_check_matrix_ids(counts)
  sc_numeric_matrix(counts, counts = TRUE)
  columns <- c(sample_col, stage_col, covariates)
  if (!is.data.frame(cell_metadata) || !sc_strings(rownames(cell_metadata)) ||
      !setequal(rownames(cell_metadata), colnames(counts)) || !all(columns %in% names(cell_metadata)) ||
      length(sample_col) != 1L || length(stage_col) != 1L || anyDuplicated(columns) ||
      !is.character(genes) || length(genes) < 2L || anyDuplicated(genes) || !all(genes %in% rownames(counts))) {
    sc_input("Align count columns with cell metadata and choose sample, stage, and at least two tested genes.")
  }
  metadata <- cell_metadata[colnames(counts), , drop = FALSE]
  sample <- sc_labels(metadata[[sample_col]], "samples")
  stage <- metadata[[stage_col]]
  if (!is.numeric(stage) || any(!is.finite(stage)) || length(unique(stage)) < 4L ||
      length(min_cells) != 1L || !is.finite(min_cells) || min_cells < 2L || min_cells != floor(min_cells) ||
      any(table(stage) < min_cells)) {
    sc_input("Supply at least four distinct numeric stages with min_cells or more cells in each.")
  }
  if (fit_model == "lmm" && length(unique(sample)) < 2L) sc_input("The mixed model needs replicated samples.")
  if (length(covariates) && !all(vapply(metadata[covariates],
      function(x) is.numeric(x) && all(is.finite(x)), logical(1)))) {
    sc_input("TDEseq covariates must be finite numeric metadata columns.")
  }
  if (any(Matrix::colSums(counts) <= 0)) sc_input("Exclude zero-library cells before fitting.")
  sc_require("TDEseq", "pbmcapply")
  if (is.null(normalized)) normalized <- TDEseq::NormDataTDEseq(data = counts, verbose = FALSE)
  sc_check_matrix_ids(normalized)
  sc_numeric_matrix(normalized)
  if (!setequal(rownames(normalized), rownames(counts)) ||
      !setequal(colnames(normalized), colnames(counts))) sc_input("Align normalized expression to counts by IDs.")
  native <- TDEseq::CreateTDEseqObject(counts = counts,
    data = normalized[rownames(counts), colnames(counts), drop = FALSE], meta.data = metadata)
  params <- list(sample.var = sample_col, stage.var = stage_col, cov.var = covariates,
    fit.model = fit_model, pct = pct, tde.thr = fdr, lfc = min_lfc,
    max.gcells = Inf, min.tcells = min_cells)
  model <- sc_with_seed(seed,
    TDEseq::tdeseq(native, features = genes, tde.method = "cell", tde.param = params, num.core = 1,
      verbose = FALSE))
  tab <- TDEseq::GetTDEseqAssayData(model, slot = "tde")
  fits <- TDEseq::GetTDEseqAssayData(model, slot = "fit")
  stages <- sort(unique(stage))
  if (length(fits) && !identical(as.numeric(colnames(fits)), seq_along(stages) - 1)) {
    sc_input("TDEseq returned a fitted stage grid that does not match the input.")
  }
  if (ncol(fits)) colnames(fits) <- as.character(stages)
  list(method = "TDEseq", model = model, table = tab, fitted = fits, stages = stages,
    sample_col = sample_col, stage_col = stage_col, model_type = fit_model, seed = seed)
}

tdeseq_results <- function(result, genes = NULL, pattern = NULL, max_fdr = NULL, limit = 20L) {
  tab <- result$table
  if (!is.null(genes)) tab <- tab[tab$gene %in% genes, , drop = FALSE]
  if (!is.null(pattern)) tab <- tab[tab$pattern %in% pattern, , drop = FALSE]
  if (!is.null(max_fdr)) tab <- tab[which(tab$padj <= max_fdr), , drop = FALSE]
  sc_top(tab, order(tab$padj, tab$gene), limit)
}

tdeseq_curve <- function(result, gene) {
  if (length(gene) != 1L || !gene %in% rownames(result$fitted)) {
    sc_input("Choose a gene with a TDEseq fitted curve. The native package retains fits for significant genes.")
  }
  data.frame(gene = gene, time = result$stages, yhat = as.numeric(result$fitted[gene, ]), lineage = "stage")
}

plot_tdeseq_curve <- function(result, gene, family = sc_font()) {
  points <- tdeseq_curve(result, gene)
  ggplot2::ggplot(points, ggplot2::aes(time, yhat)) + ggplot2::geom_line() +
    ggplot2::geom_point() + ggplot2::labs(title = gene, x = "Stage", y = "Fitted log expression") +
    theme_sc_minimal(family = family)
}

cluster_dynamic_curves <- function(result, genes, modules = 3L, lineage = NULL, points = 60L) {
  if (!is.character(genes) || length(genes) < 2L || anyDuplicated(genes) || anyNA(genes) ||
      length(modules) != 1L || !is.finite(modules) || modules < 2L || modules != floor(modules) ||
      modules > length(genes)) sc_input("Choose distinct fitted genes and 2 to length(genes) modules.")
  series <- lapply(genes, function(gene) {
    if (identical(result$method, "TDEseq")) return(tdeseq_curve(result, gene))
    fit <- dynamic_expression_curve(result, gene, points = points)
    if (is.null(lineage) && length(unique(fit$lineage)) > 1L) {
      sc_input("Choose one lineage when clustering fitted trajectories.")
    }
    if (!is.null(lineage)) fit <- fit[fit$lineage %in% lineage, , drop = FALSE]
    fit[order(fit$time), , drop = FALSE]
  })
  time <- series[[1]]$time
  if (length(time) < 2L || anyDuplicated(time) ||
      !all(vapply(series, function(x) identical(x$time, time) && all(is.finite(x$yhat)), logical(1)))) {
    sc_input("Fitted gene curves must share one finite time grid with no duplicate points.")
  }
  values <- do.call(rbind, lapply(series, function(x) x$yhat))
  rownames(values) <- genes
  if (any(apply(values, 1L, stats::sd) == 0)) sc_input("Constant fitted curves do not have a scalable shape.")
  scaled <- t(scale(t(values)))
  tree <- stats::hclust(stats::dist(scaled), method = "ward.D2")
  membership <- stats::cutree(tree, k = modules)
  table <- data.frame(gene = names(membership), module = unname(membership), row.names = NULL)
  list(method = "Ward.D2 on standardized fitted curves", tree = tree, table = table,
    time = time, fitted = values, scaled = scaled, lineage = lineage)
}

dynamic_module_genes <- function(result, module = NULL, limit = 20L) {
  tab <- result$table
  if (!is.null(module)) tab <- tab[tab$module %in% module, , drop = FALSE]
  sc_top(tab, order(tab$module, tab$gene), limit)
}

plot_dynamic_modules <- function(result, family = sc_font()) {
  tab <- data.frame(gene = rep(result$table$gene, each = length(result$time)),
    module = rep(result$table$module, each = length(result$time)),
    time = rep(result$time, times = nrow(result$table)), scaled = as.numeric(t(result$scaled)))
  ggplot2::ggplot(tab, ggplot2::aes(time, scaled, group = gene)) + ggplot2::geom_line(alpha = 0.5) +
    ggplot2::facet_wrap(~module) + ggplot2::labs(x = "Stage or pseudotime", y = "Fitted expression (gene z-score)") +
    theme_sc_minimal(family = family)
}
