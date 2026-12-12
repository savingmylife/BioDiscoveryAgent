fit_dynamic_expression <- function(counts, trajectory, genes, nknots=6L, seed=1L) {
  sc_check_matrix_ids(counts)
  sc_numeric_matrix(counts,counts=TRUE)
  genes <- sc_labels(genes,"genes")
  if (!length(genes) || anyDuplicated(genes) || !all(genes %in% rownames(counts)) ||
      !setequal(colnames(counts),rownames(trajectory$model_time)) ||
      !identical(dimnames(trajectory$model_time),dimnames(trajectory$weights)) ||
      length(nknots)!=1L || !is.finite(nknots) || nknots<3L || nknots!=floor(nknots)) {
    sc_input("Align raw counts to trajectory cells and choose distinct tested genes and at least three knots.")
  }
  ids <- rownames(trajectory$model_time)
  counts <- counts[,ids,drop=FALSE]
  keep <- rowSums(trajectory$weights)>0
  if (any(Matrix::colSums(counts[,keep,drop=FALSE])==0)) sc_input("A modeled cell has zero total counts.")
  if (sum(keep) <= nknots || any(!is.finite(trajectory$model_time[keep,,drop=FALSE]))) {
    sc_input("Insufficient cells with finite model pseudotime and positive lineage weight.")
  }
  sc_require("tradeSeq")
  model <- sc_with_seed(seed,tradeSeq::fitGAM(counts=counts[,keep,drop=FALSE],genes=match(genes,rownames(counts)),
    pseudotime=trajectory$model_time[keep,,drop=FALSE],cellWeights=trajectory$weights[keep,,drop=FALSE],
    nknots=nknots,verbose=FALSE,parallel=FALSE))
  tests <- as.data.frame(tradeSeq::associationTest(model))
  convergence <- SummarizedExperiment::rowData(model)$tradeSeq$converged
  ids <- rownames(model)
  tests <- tests[match(genes,rownames(tests)),,drop=FALSE]
  converged <- convergence[match(genes,ids)]
  tests$pvalue[which(is.na(converged) | !converged)] <- NA_real_
  table <- data.frame(gene=genes,converged=converged,tests,row.names=NULL)
  table$FDR <- stats::p.adjust(table$pvalue,"BH")
  list(table=table,model=model,cells=colnames(counts)[keep],nknots=nknots,seed=seed)
}
dynamic_expression_results <- function(result, genes=NULL, max_fdr=NULL, limit=20L) {
  tab <- result$table
  if (!is.null(genes)) tab <- tab[tab$gene %in% genes,,drop=FALSE]
  if (!is.null(max_fdr)) tab <- tab[which(tab$FDR <= max_fdr),,drop=FALSE]
  sc_top(tab,order(tab$FDR,-tab$waldStat),limit)
}
dynamic_expression_curve <- function(result, gene, points=60L) {
  if (!isTRUE(result$table$converged[match(gene,result$table$gene)])) sc_input("Choose a converged gene.")
  as.data.frame(tradeSeq::predictSmooth(result$model,gene=gene,nPoints=points,tidy=TRUE))
}
plot_dynamic_expression <- function(result, gene, family=sc_font()) {
  tab <- dynamic_expression_curve(result,gene)
  ggplot2::ggplot(tab,ggplot2::aes(time,yhat,colour=factor(lineage))) +
    ggplot2::geom_line() + ggplot2::labs(title=gene,x="Pseudotime",y="Fitted expression",colour="Lineage") +
    theme_sc_minimal(family=family)
}

dynamic_gene_overview <- function(result, genes = NULL, max_fdr = NULL, limit = 10L, points = 60L) {
  tde <- identical(result$method, "TDEseq")
  tests <- if (tde) tdeseq_results(result, genes, limit = NULL, max_fdr = max_fdr) else
    dynamic_expression_results(result, genes, max_fdr, limit = NULL)
  selected <- sc_top(tests, limit = limit)
  curves <- lapply(selected$gene, function(gene) {
    if (tde) {
      if (!gene %in% rownames(result$fitted)) return(NULL)
      d <- tdeseq_curves(result, gene, limit = NULL)
      return(data.frame(gene = gene, lineage = "stages", time = d$stage, value = d$fitted))
    }
    if (!isTRUE(result$table$converged[match(gene, result$table$gene)])) return(NULL)
    d <- dynamic_expression_curve(result, gene, points)
    data.frame(gene = gene, lineage = d$lineage, time = d$time, value = d$yhat)
  })
  profiles <- do.call(rbind, lapply(curves, function(d) {
    if (is.null(d)) return(NULL)
    do.call(rbind, lapply(split(d, d$lineage), function(x) {
      x <- x[is.finite(x$value) & is.finite(x$time), ]
      if (!nrow(x)) return(NULL)
      x <- x[order(x$time), ]
      peak <- which.max(x$value)
      data.frame(gene = x$gene[1], lineage = x$lineage[1], start = x$value[1],
                 end = tail(x$value, 1), end_minus_start = tail(x$value, 1) - x$value[1],
                 amplitude = diff(range(x$value)), peak_time = x$time[peak], peak_value = x$value[peak])
    }))
  }))
  selected$curve_available <- selected$gene %in% profiles$gene
  branch_spread <- if (!is.null(profiles) && length(unique(profiles$lineage)) > 1L) {
    out <- stats::aggregate(end ~ gene, profiles, function(x) if (length(x) > 1L) diff(range(x)) else NA_real_)
    names(out)[2L] <- "endpoint_spread"
    out
  }
  list(tests = selected, profiles = profiles, matched = nrow(tests),
       branch_endpoints = branch_spread,
       fit_status = if (tde) table(result$table$SignificantDE, useNA = "ifany") else
         table(result$table$converged, useNA = "ifany"),
       scale = if (tde) "fitted log expression" else "tradeSeq predicted expression",
       time_scale = if (tde) result$time_scale else "lineage pseudotime")
}

dynamic_modules_overview <- function(result, modules = NULL, representatives = 3L, limit = 20L) {
  curves <- result$curves
  selected <- unique(curves$module)
  if (!is.null(modules)) selected <- intersect(selected, modules)
  selected <- sc_top(data.frame(module = selected), limit = limit)$module
  curves <- curves[curves$module %in% selected, , drop = FALSE]
  if (!nrow(curves)) sc_input("Choose an existing fitted module.")
  trends <- stats::aggregate(scaled ~ module + lineage + time, data = curves, FUN = mean)
  split_module <- split(curves, curves$module)
  candidates <- do.call(rbind, lapply(split_module, function(rows) {
    by_gene <- split(rows, rows$gene)
    centroid <- trends[trends$module == rows$module[1], ]
    key <- paste(centroid$lineage, centroid$time)
    fit <- vapply(by_gene, function(x) {
      center <- centroid$scaled[match(paste(x$lineage, x$time), key)]
      sqrt(mean((x$scaled - center)^2))
    }, numeric(1))
    sc_top(data.frame(module = rows$module[1], gene = names(fit), rmse_to_centroid = unname(fit)),
           order(fit, names(fit)), representatives)
  }))
  list(trends = trends, representatives = candidates,
       sizes = data.frame(module = names(split_module), genes = vapply(split_module, function(x)
         length(unique(x$gene)), integer(1))), axis = result$axis)
}

plot_dynamic_module_trends <- function(overview, family = sc_font()) {
  ggplot2::ggplot(overview$trends, ggplot2::aes(time, scaled, colour = factor(module))) +
    ggplot2::geom_line() + ggplot2::facet_wrap(~lineage) +
    ggplot2::labs(x = overview$axis, y = "Mean standardized fitted expression", colour = "Module") +
    theme_sc_minimal(family = family)
}
