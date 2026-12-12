# Optional single-lineage Ward.D2 clustering. Source tde_modules.R for TDEseq fits and the shared queries.
tdeseq_curve <- function(result, gene) {
  if (!sc_scalar(gene)) sc_input("Choose one fitted gene.")
  rows <- tdeseq_curves(result, gene, limit = NULL)
  data.frame(gene = rows$gene, time = rows$stage, yhat = rows$fitted, lineage = "stage")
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
  curves <- data.frame(gene = rep(genes, each = length(time)),
    lineage = rep(unique(series[[1]]$lineage), length(genes) * length(time)),
    time = rep(time, length(genes)), scaled = as.numeric(t(scaled)),
    module = rep(unname(membership[genes]), each = length(time)))
  list(method = "Ward.D2 on standardized fitted curves", tree = tree, table = table,
    time = time, fitted = values, scaled = scaled, lineage = lineage, curves = curves,
    axis = if (identical(result$method, "TDEseq")) "Stage" else "Pseudotime")
}
