# All three families use the same local-GMT overrepresentation test.
run_batch_enrichment <- function(genes, universe, collections, species, id_type,
                                 min_size = 10L, max_size = 500L, p_cutoff = 0.05, q_cutoff = 0.2) {
  ids <- function(x, label) {
    if (!is.character(x)) sc_input(paste(label, "must be character IDs, including numeric-looking IDs."))
    unique(sc_labels(x, label))
  }
  sc_require("clusterProfiler")
  query <- ids(genes, "genes")
  universe <- ids(universe, "universe")
  sc_labels(species, "species")
  sc_labels(id_type, "ID type")
  if (length(species) != 1L || length(id_type) != 1L) sc_input("Specify one species and ID type.")
  if (any(!query %in% universe)) sc_input("Query genes must be a subset of the tested background.")
  if (!length(collections) || is.null(names(collections)) || anyDuplicated(names(collections)) ||
      any(!names(collections) %in% c("GO", "KEGG", "Reactome"))) sc_input("Name the collections GO, KEGG or Reactome.")
  if (!all(is.finite(c(min_size, max_size, p_cutoff, q_cutoff))) || min_size < 1 || min_size > max_size ||
      min(p_cutoff, q_cutoff) <= 0 || max(p_cutoff, q_cutoff) > 1) sc_input("Invalid gene-set size or significance thresholds.")
  collection_result <- function(item) {
    if (!identical(item$species, species) || !identical(item$id_type, id_type)) {
      return(list(status = "invalid_input", message = "Collection species or ID type differs from the query."))
    }
    tryCatch({
      t2g <- if (is.character(item$terms) && length(item$terms) == 1L && file.exists(item$terms)) {
        clusterProfiler::read.gmt(item$terms)
      } else item$terms
      if (!is.data.frame(t2g) || ncol(t2g) != 2L || !nrow(t2g)) sc_input("Expected a local GMT or two-column TERM2GENE table.")
      t2g <- unique(data.frame(term = sc_labels(t2g[[1]], "term"), gene = ids_column(t2g[[2]])))
      mapped_universe <- intersect(universe, t2g$gene)
      mapped_query <- intersect(query, mapped_universe)
      if (!length(mapped_query)) sc_input("No query IDs match the collection and background. Check ID type and species.")
      fit <- clusterProfiler::enricher(query, universe = universe, TERM2GENE = t2g,
                                       minGSSize = min_size, maxGSSize = max_size, pAdjustMethod = "BH",
                                       pvalueCutoff = p_cutoff, qvalueCutoff = q_cutoff)
      if (is.null(fit)) {
        size <- table(t2g$term[t2g$gene %in% mapped_universe])
        if (!any(size >= min_size & size <= max_size)) sc_input("No mapped gene sets pass the size bounds.")
      }
      tab <- if (is.null(fit)) data.frame() else as.data.frame(fit)
      list(status = if (nrow(tab)) "ok" else "no_significant_results", table = tab,
           model = fit, coverage = c(query = length(query), mapped_query = length(mapped_query),
                        universe = length(universe), mapped_universe = length(mapped_universe)),
           unmapped_query = setdiff(query, mapped_query))
    }, skill_input_error = function(error) list(status = "invalid_input", message = conditionMessage(error)),
       error = function(error) list(status = "failed", message = conditionMessage(error)))
  }
  ids_column <- function(x) {
    if (!is.character(x)) sc_input("TERM2GENE gene IDs must be character.")
    sc_labels(x, "TERM2GENE gene")
  }
  results <- lapply(collections, collection_result)
  for (family in names(results)) results[[family]]$collection <- family
  list(species = species, id_type = id_type, results = results)
}

plot_enrichment_terms <- function(result, top_n = 10L, metric = c("p.adjust", "pvalue"), family = sc_font()) {
  metric <- match.arg(metric)
  tab <- result$table
  if (!identical(result$status, "ok") || !nrow(tab)) sc_input("No significant enrichment terms to plot.")
  tab <- head(tab[order(tab[[metric]]), , drop = FALSE], top_n)
  term <- gsub("_", " ", sub("^GO(BP|CC|MF)_", "", tab$Description))
  term <- vapply(term, function(x) paste(strwrap(x, width = 35), collapse = "\n"), character(1))
  tab$term <- factor(make.unique(term), levels = rev(make.unique(term)))
  tab$score <- -log10(pmax(tab[[metric]], .Machine$double.xmin))
  colors <- c(GO = "#3288BD", KEGG = "#C3CB8D", Reactome = "#BC3C29")
  ggplot2::ggplot(tab, ggplot2::aes(x = score, y = term)) +
    ggplot2::geom_col(fill = unname(colors[result$collection]), colour = "black", width = 0.9, linewidth = 0.25) +
    ggplot2::scale_x_continuous(expand = ggplot2::expansion(mult = c(0, 0.3))) +
    ggplot2::labs(x = paste0("-log10(", metric, ")"), y = NULL) + theme_sc_minimal(15, family) +
    ggplot2::theme(panel.grid.major.x = ggplot2::element_line(colour = "grey80", linetype = 2))
}

plot_cluster_enrichment_heatmap <- function(expression, marker_groups, enrichments = list(),
                                            top_terms = 3L, family = sc_font()) {
  sc_require("ComplexHeatmap", "circlize")
  if (!is.matrix(expression) || !is.numeric(expression) || !length(expression) ||
      any(!is.finite(expression)) || is.null(rownames(expression)) || anyDuplicated(rownames(expression)) ||
      is.null(names(marker_groups)) || !all(rownames(expression) %in% names(marker_groups))) {
    sc_input("Supply a finite feature × group matrix and named marker groups.")
  }
  groups <- factor(sc_labels(marker_groups[rownames(expression)], "marker groups"),
                   levels = unique(as.character(marker_groups[rownames(expression)])))
  scaled <- t(scale(t(expression)))
  scaled[is.na(scaled)] <- 0
  annotations <- vapply(levels(groups), function(group) {
    entry <- enrichments[[group]]
    if (is.null(entry) || !identical(entry$status, "ok")) return("")
    tab <- entry$table
    paste(head(tab$Description[order(tab$p.adjust)], top_terms), collapse = "\n")
  }, character(1))
  grid::grid.grabExpr({
    label_layer <- ComplexHeatmap::rowAnnotation(
      Enrichment = ComplexHeatmap::anno_block(labels = annotations, gp = grid::gpar(fill = NA, col = NA),
                                              labels_gp = grid::gpar(fontfamily = family, fontsize = 9),
                                              width = grid::unit(6, "cm")))
    ht <- ComplexHeatmap::Heatmap(
      scaled, name = "Z-score", col = circlize::colorRamp2(c(-2, 0, 2), c("#2166AC", "white", "#B2182B")),
      row_split = groups, cluster_rows = FALSE, cluster_row_slices = FALSE,
      show_row_names = FALSE, cluster_columns = ncol(expression) > 1L, column_names_rot = 45,
      row_title_gp = grid::gpar(fontfamily = family), column_names_gp = grid::gpar(fontfamily = family),
      right_annotation = label_layer)
    ComplexHeatmap::draw(ht)
  })
}


enrichment_overview <- function(result) {
  do.call(rbind, lapply(result$results, function(fit) {
    cov <- if (is.null(fit$coverage)) setNames(rep(NA_integer_, 4),
                                            c("query", "mapped_query", "universe", "mapped_universe")) else fit$coverage
    data.frame(collection = fit$collection, status = fit$status, terms = NROW(fit$table),
               query = unname(cov["query"]),
               mapped_query = unname(cov["mapped_query"]),
               universe = unname(cov["universe"]),
               mapped_universe = unname(cov["mapped_universe"]))
  }))
}

enrichment_terms <- function(result, term_ids = NULL, max_fdr = NULL, limit = 20L) {
  tab <- result$table
  if (is.null(tab) || !nrow(tab)) return(data.frame())
  if (!is.null(term_ids)) tab <- tab[tab$ID %in% term_ids, , drop = FALSE]
  if (!is.null(max_fdr)) tab <- tab[which(tab$p.adjust <= max_fdr), , drop = FALSE]
  sc_top(tab, order(tab$p.adjust, tab$pvalue), limit)
}
