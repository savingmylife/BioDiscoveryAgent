pseudobulk_seurat <- function(object, unit_col, group_col, cell_type_col = NULL,
                              covariates = character(), assay = "RNA") {
  if (!exists("bda_pseudobulk", mode = "function")) {
    stop("Load the project pseudobulk aggregation helper before using pseudobulk_seurat().")
  }
  fields <- c(unit_col, group_col, cell_type_col, covariates)
  counts <- sc_matrix(object, assay, "counts")
  md <- sc_meta(object, fields, colnames(counts))
  if (!setequal(colnames(counts), colnames(object))) {
    sc_input("The counts layer does not cover all selected cells; subset the object explicitly.")
  }
  result <- bda_pseudobulk(counts, md, fields)
  result$feature_ids <- rownames(result$counts)
  result$aggregation <- list(group_by = fields, unit_col = unit_col, group_col = group_col,
                             cell_type_col = cell_type_col, covariates = covariates, assay = assay)
  result
}

pseudobulk_profiles <- function(aggregated, strata = NULL, genes = NULL,
                                scale = c("counts", "CPM", "logCPM"),
                                normalization = c("library_size", "TMM"), prior_count = 2) {
  scale <- match.arg(scale)
  normalization <- match.arg(normalization)
  counts <- aggregated$counts
  metadata <- aggregated$metadata
  cells <- aggregated$diagnostics$cells_per_aggregate
  sc_check_matrix_ids(counts)
  ids <- colnames(counts)
  if (!is.data.frame(metadata) || !sc_strings(names(metadata)) ||
      !setequal(rownames(metadata), ids) || !is.numeric(cells) ||
      !sc_strings(names(cells)) || !setequal(names(cells), ids) ||
      any(!is.finite(cells) | cells <= 0 | cells != floor(cells))) {
    sc_input("Use pseudobulk counts with matching aggregate IDs in metadata and cell counts.")
  }
  metadata <- metadata[ids, , drop = FALSE]
  ids <- ids[sc_select_cells(metadata, strata)]
  if (!length(ids)) sc_input("No aggregates match the requested strata.")
  if (is.null(genes)) genes <- rownames(counts)
  if (!length(genes) || !sc_strings(genes) || !all(genes %in% rownames(counts))) {
    sc_input("Choose unique gene IDs present in the aggregate counts.")
  }
  counts <- counts[, ids, drop = FALSE]
  values <- counts[genes, , drop = FALSE]
  library_sizes <- Matrix::colSums(counts)
  factors <- stats::setNames(rep(1, length(ids)), ids)
  if (scale != "counts") {
    sc_require("edgeR")
    if (any(!is.finite(library_sizes) | library_sizes <= 0)) {
      sc_input("CPM requires positive, finite library sizes in all selected aggregates.")
    }
    if (scale == "logCPM" && (!is.numeric(prior_count) || length(prior_count) != 1L ||
                              !is.finite(prior_count) || prior_count <= 0)) {
      sc_input("logCPM requires one finite, positive prior count.")
    }
    if (normalization == "TMM") {
      # Stabilize edgeR's reference choice when libraries are tied.
      ordered <- sort(ids, method = "radix")
      tmm <- edgeR::calcNormFactors(counts[, ordered, drop = FALSE], method = "TMM")
      factors <- stats::setNames(tmm, ordered)[ids]
    }
    values <- edgeR::cpm(as.matrix(values), lib.size = library_sizes * factors,
                         log = scale == "logCPM", prior.count = prior_count)
  }
  list(expression = values, feature_ids = rownames(values), metadata = metadata[ids, , drop = FALSE],
       cells_per_aggregate = cells[ids], aggregation = aggregated$aggregation, scale = scale,
       normalization = if (scale == "counts") "none" else normalization,
       library_sizes = library_sizes, normalization_factors = factors,
       prior_count = if (scale == "logCPM") prior_count else NULL)
}

fit_pseudobulk_edger <- function(aggregated, unit_col, group_col, target, reference,
                                  strata = list(), paired = FALSE, covariates = character(),
                                  fdr = 0.05, robust = FALSE) {
  counts <- aggregated$counts
  md <- aggregated$metadata
  sc_check_matrix_ids(counts)
  if (!is.data.frame(md) || !setequal(rownames(md), colnames(counts))) {
    sc_input("Use aggregate metadata row names matching the count column IDs.")
  }
  md <- md[colnames(counts), , drop = FALSE]
  fields <- c(unit_col, group_col, covariates)
  missing_fields <- setdiff(c(fields, names(strata)), names(md))
  if (length(missing_fields)) {
    sc_input(paste0("Missing aggregate metadata columns: ", paste(missing_fields, collapse = ", "),
                    ". Available columns: ", paste(names(md), collapse = ", "),
                    ". Pass the required covariates to pseudobulk_seurat() before fitting."))
  }
  if (anyDuplicated(fields) ||
      !is.list(strata) || (length(strata) && is.null(names(strata))) ||
      anyDuplicated(names(strata)) || !is.logical(paired) || length(paired) != 1L || is.na(paired) ||
      !is.logical(robust) || length(robust) != 1L || is.na(robust) ||
      length(target) != 1L || length(reference) != 1L || anyNA(c(target, reference)) ||
      identical(target, reference) || length(fdr) != 1L || !is.finite(fdr) || fdr <= 0 || fdr > 1) {
    sc_input("Supply distinct group labels, valid metadata fields and an FDR in (0, 1].")
  }
  selected <- md[[group_col]] %in% c(reference, target)
  for (field in names(strata)) selected <- selected & md[[field]] %in% strata[[field]]
  md <- md[selected, , drop = FALSE]
  counts <- counts[, rownames(md), drop = FALSE]
  if (!nrow(md)) sc_input("No aggregates match the comparison and strata.")
  unit <- sc_labels(md[[unit_col]], unit_col)
  condition <- factor(ifelse(md[[group_col]] == target, "target", "reference"),
                      levels = c("reference", "target"))
  reps <- table(unit, condition)
  if (any(colSums(reps > 0) < 2L)) sc_input("At least two biological units per group are required.")
  if (paired && any(reps != 1L)) sc_input("Paired analysis requires exactly one aggregate per unit in each group.")
  if (!paired && any(rowSums(reps) != 1L)) {
    sc_input("Unpaired analysis requires one aggregate per biological unit. Select one stratum or explicitly choose paired analysis.")
  }
  sc_numeric_matrix(counts, counts = TRUE)
  if (any(Matrix::colSums(counts) == 0)) sc_input("A selected aggregate has a zero library size.")
  design_data <- data.frame(condition = condition, unit = factor(unit), row.names = rownames(md))
  if (length(covariates)) {
    extra <- md[, covariates, drop = FALSE]
    if (anyNA(extra) || any(vapply(extra, function(x) length(unique(x)) < 2L, logical(1)))) {
      sc_input("Model covariates must have no missing values and must vary among aggregates.")
    }
    names(extra) <- paste0("covariate", seq_along(covariates))
    design_data <- cbind(design_data, extra)
  }
  design <- stats::model.matrix(stats::reformulate(c(if (paired) "unit", names(design_data)[-(1:2)], "condition")),
                                design_data)
  if (!identical(rownames(design), colnames(counts)) || qr(design)$rank != ncol(design) ||
      nrow(design) <= ncol(design)) {
    sc_input("The requested edgeR design is not identifiable or has no residual degrees of freedom.")
  }
  sc_require("edgeR")
  dge <- edgeR::DGEList(counts = counts, samples = md)
  keep <- edgeR::filterByExpr(dge, design = design)
  stats <- data.frame(gene = character(), logFC = numeric(), logCPM = numeric(), F = numeric(),
                      PValue = numeric(), FDR = numeric())
  result <- list(status = "no_testable_features", table = stats, tested_genes = rownames(counts)[keep],
                 metadata = md, design = design, target = target, reference = reference, paired = paired,
                 covariates = covariates, fdr = fdr, input_features = nrow(counts),
                 units = colSums(reps > 0), unit_col = unit_col, group_col = group_col, dge = dge)
  if (!any(keep)) return(result)
  dge <- edgeR::calcNormFactors(dge[keep, , keep.lib.sizes = FALSE])
  dge <- edgeR::estimateDisp(dge, design, robust = robust)
  fit <- edgeR::glmQLFit(dge, design, robust = robust)
  test <- edgeR::glmQLFTest(fit, coef = match("conditiontarget", colnames(design)))
  tab <- edgeR::topTags(test, n = Inf, sort.by = "PValue")$table
  result$table <- data.frame(gene = rownames(tab), tab, row.names = NULL)
  result$status <- if (any(result$table$FDR <= fdr, na.rm = TRUE)) "ok" else "no_significant_results"
  result$dge <- dge
  result$fit <- fit
  result$test <- test
  result
}

pseudobulk_overview <- function(result) {
  if (is.null(result$design)) {
    return(data.frame(aggregates = ncol(result$counts), genes = nrow(result$counts),
                      cells = result$diagnostics$input_cells,
                      min_cells = min(result$diagnostics$cells_per_aggregate),
                      max_cells = max(result$diagnostics$cells_per_aggregate)))
  }
  data.frame(status = result$status, reference = result$reference, target = result$target,
             paired = result$paired, reference_n = unname(result$units["reference"]),
             target_n = unname(result$units["target"]), tested = nrow(result$table),
             up = sum(result$table$FDR <= result$fdr & result$table$logFC > 0, na.rm = TRUE),
             down = sum(result$table$FDR <= result$fdr & result$table$logFC < 0, na.rm = TRUE))
}

pseudobulk_genes <- function(result, genes = NULL, max_fdr = NULL, limit = 20L) {
  tab <- result$table
  if (!is.null(genes)) tab <- tab[tab$gene %in% genes, , drop = FALSE]
  if (!is.null(max_fdr)) tab <- tab[which(tab$FDR <= max_fdr), , drop = FALSE]
  sc_top(tab, order(tab$FDR, -abs(tab$logFC)), limit)
}

pseudobulk_expression <- function(result, genes, log = FALSE) {
  genes <- unique(sc_labels(genes, "gene IDs"))
  available <- intersect(genes, result$tested_genes)
  tab <- data.frame(gene = character(), aggregate_id = character(), unit = character(),
                    group = character(), value = numeric())
  if (length(available)) {
    values <- edgeR::cpm(result$dge[available, , keep.lib.sizes = TRUE], log = log)
    md <- result$metadata[colnames(values), , drop = FALSE]
    tab <- data.frame(gene = rep(rownames(values), ncol(values)),
                      aggregate_id = rep(colnames(values), each = nrow(values)),
                      unit = rep(as.character(md[[result$unit_col]]), each = nrow(values)),
                      group = rep(as.character(md[[result$group_col]]), each = nrow(values)),
                      value = as.numeric(values))
  }
  list(table = tab, missing_genes = setdiff(genes, available), scale = if (log) "log2 CPM" else "CPM")
}

plot_pseudobulk_effects <- function(result, family = sc_font()) {
  tab <- result$table
  if (!nrow(tab)) sc_input("No edgeR-tested features are available to plot.")
  ggplot2::ggplot(tab, ggplot2::aes(logCPM, logFC, colour = FDR <= result$fdr)) +
    ggplot2::geom_point(alpha = 0.65) + ggplot2::geom_hline(yintercept = 0, linetype = 2) +
    ggplot2::labs(x = "Average log2 CPM", y = paste(result$target, "−", result$reference),
                  colour = paste("FDR ≤", result$fdr)) + theme_sc_minimal(family = family)
}


pseudobulk_ranks <- function(result) {
  tab <- result$table
  if (!is.data.frame(tab) || !all(c("gene", "logFC", "F") %in% names(tab)) ||
      !is.numeric(tab$logFC) || !is.numeric(tab$F) || anyNA(tab$gene) ||
      anyDuplicated(tab$gene) || length(tab$gene) != length(result$tested_genes) ||
      !setequal(tab$gene, result$tested_genes)) {
    sc_input("Supply an edgeR result containing all tested genes and numeric QL statistics.")
  }
  keep <- is.finite(tab$logFC) & is.finite(tab$F) & tab$F >= 0
  if (!any(keep)) sc_input("No genes have usable finite QL statistics.")
  if (any(!keep)) warning(sum(!keep), " genes excluded from ranking due to non-finite or invalid QL statistics.",
                         call. = FALSE)
  tab <- tab[keep, , drop = FALSE]
  sort(stats::setNames(sign(tab$logFC) * sqrt(tab$F), tab$gene), decreasing = TRUE)
}
