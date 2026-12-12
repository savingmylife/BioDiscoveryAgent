score_gene_sets_native <- function(expression, gene_sets,
                                  method = c("UCell", "GSVA", "ssGSEA", "AddModuleScore", "singscore"),
                                  assay = "RNA", max_rank = 1500L, kcdf = "auto", seed = 1L,
                                  bins = 24L, controls = 100L, min_size = 1L) {
  method <- match.arg(method)
  object <- expression
  if (identical(method, "AddModuleScore")) {
    if (!inherits(object, "Seurat")) sc_input("AddModuleScore expects a normalized Seurat object.")
    object <- sc_layer_object(object, assay, "data")
    expression <- sc_matrix(object, assay, "data")
    if (!identical(colnames(expression), colnames(object))) {
      sc_input("The normalized layer must cover the Seurat object cells.")
    }
  }
  sc_check_matrix_ids(expression)
  sc_numeric_matrix(expression, nonnegative = identical(method, "singscore"))
  sets <- sc_gene_sets(gene_sets)
  mapped <- lapply(sets, intersect, rownames(expression))
  coverage <- data.frame(set = names(sets), requested = lengths(sets), mapped = lengths(mapped), row.names = NULL)
  if (length(min_size) != 1L || is.na(min_size) || min_size < 1L || min_size != floor(min_size)) {
    sc_input("min_size must be a positive integer.")
  }
  eligible <- mapped[lengths(mapped) >= min_size]
  if (!length(eligible)) return(list(status = "no_mapped_sets", scores = NULL, method = method, coverage = coverage))
  scores <- switch(method, UCell = {
    sc_require("UCell")
    if (length(max_rank) != 1L || is.na(max_rank) || max_rank < 1L || max_rank != floor(max_rank)) {
      sc_input("max_rank must be a positive integer.")
    }
    values <- UCell::ScoreSignatures_UCell(expression, features = eligible,
                                          maxRank = min(max_rank, nrow(expression)), name = "", ncores = 1)
    t(as.matrix(values))
  }, GSVA = , ssGSEA = {
    sc_require("GSVA", "BiocParallel")
    param <- if (method == "GSVA") {
      GSVA::gsvaParam(expression, eligible, minSize = min_size, kcdf = kcdf, verbose = FALSE)
    } else GSVA::ssgseaParam(expression, eligible, minSize = min_size)
    GSVA::gsva(param, verbose = FALSE, BPPARAM = BiocParallel::SerialParam())
  }, AddModuleScore = {
    sc_require("Seurat")
    prefix <- "bda_module_score_"
    while (any(startsWith(names(object[[]]), prefix))) prefix <- paste0(prefix, "_")
    scored <- sc_with_seed(seed, Seurat::AddModuleScore(object, features = eligible, assay = assay,
                                          nbin = bins, ctrl = controls, name = prefix, seed = seed))
    values <- t(as.matrix(scored[[]][, paste0(prefix, seq_along(eligible)), drop = FALSE]))
    rownames(values) <- names(eligible)
    values
  }, singscore = {
    sc_require("singscore")
    rankings <- singscore::rankGenes(as.matrix(expression))
    values <- lapply(eligible, function(genes) {
      scored <- singscore::simpleScore(rankings, upSet = genes, centerScore = TRUE)
      stats::setNames(scored$TotalScore, rownames(scored))[colnames(expression)]
    })
    do.call(rbind, values)
  })
  result <- as.matrix(scores)
  if (!all(rownames(result) %in% names(eligible)) || !setequal(colnames(result), colnames(expression))) {
    stop("The native scoring engine returned misaligned score identifiers.")
  }
  coverage$scored <- coverage$set %in% rownames(result)
  list(status = if (nrow(result)) "ok" else "no_scored_sets",
       scores = result[, colnames(expression), drop = FALSE], coverage = coverage, method = method,
       settings = list(min_size = min_size, kcdf = kcdf, max_rank = max_rank, seed = seed,
                       bins = bins, controls = controls))
}

modules_scores <- function(result, set, samples = NULL, limit = 20L) {
  if (!set %in% rownames(result$scores)) sc_input("Choose a scored set.")
  samples <- if (is.null(samples)) colnames(result$scores) else intersect(samples, colnames(result$scores))
  tab <- data.frame(sample = samples, set = set, score = unname(result$scores[set, samples]))
  sc_top(tab, order(-tab$score), limit)
}

plot_module_scores <- function(result, set, groups = NULL, family = sc_font()) {
  tab <- modules_scores(result, set, limit = NULL)
  if (!is.null(groups) && (!sc_strings(names(groups)) || !all(tab$sample %in% names(groups)))) {
    sc_input("Supply sample-named groups aligned to the scores.")
  }
  tab$group <- if (is.null(groups)) "All" else as.character(groups[tab$sample])
  ggplot2::ggplot(tab, ggplot2::aes(group, score)) + ggplot2::geom_boxplot() +
    ggplot2::labs(title = set, x = NULL, y = result$method) + theme_sc_minimal(family = family)
}
