fit_propeller <- function(composition, reference, target, paired = FALSE,
                          transform = c("logit", "asin"), robust = TRUE) {
  transform <- match.arg(transform)
  sc_require("speckle")
  input <- abundance_inputs(composition, reference, target, paired)
  if (!"n" %in% names(input$table) || any(!is.finite(input$table$n) | input$table$n < 0 |
                                        input$table$n != floor(input$table$n))) {
    sc_input("Propeller requires observed cell counts in the composition result.")
  }
  counts <- input$proportions
  counts[input$coordinates] <- input$table$n
  if (any(colSums(counts) <= 0L)) sc_input("Each sample must contribute positive total counts.")
  if (any(abs(sweep(counts, 2, colSums(counts), "/") - input$proportions) > 1e-8)) {
    sc_input("Composition counts disagree with the reported sample proportions.")
  }
  samples <- input$samples
  design <- stats::model.matrix(if (paired) ~ 0 + condition + unit else ~ 0 + condition, samples)
  contrast <- setNames(rep(0, ncol(design)), colnames(design))
  contrast[c("conditionreference", "conditiontarget")] <- c(-1, 1)
  props <- speckle::convertDataToList(counts, data.type = "counts", transform = transform)
  if (!identical(colnames(props$TransformedProps), rownames(design))) {
    stop("Propeller proportions do not align with sample design IDs.")
  }
  native <- speckle::propeller.ttest(props, design, contrasts = contrast, robust = robust, trend = FALSE, sort = FALSE)
  table <- data.frame(cell_type = rownames(native), native, row.names = NULL)
  list(table = table, counts = counts, proportions = input$proportions, samples = samples, design = design,
       reference = reference, target = target, paired = paired, transform = transform, method = "propeller")
}

propeller_results <- function(result, cell_types = NULL, max_fdr = NULL, limit = 20L) {
  tab <- result$table
  if (!is.null(cell_types)) tab <- tab[tab$cell_type %in% cell_types, , drop = FALSE]
  if (!is.null(max_fdr)) tab <- tab[which(tab$FDR <= max_fdr), , drop = FALSE]
  sc_top(tab, order(tab$FDR, -abs(tab$Tstatistic)), limit)
}

fit_milo_abundance <- function(sce, sample_col, group_col, reference, target,
                               reduction = "PCA", k = 20L, d = 10L, prop = 0.2, seed = 1L,
                               covariates = character(), sample_metadata = NULL, robust = TRUE) {
  sc_require("miloR", "SingleCellExperiment")
  if (!inherits(sce, "SingleCellExperiment") || !sc_strings(colnames(sce)) ||
      length(reference) != 1L || length(target) != 1L || anyNA(c(reference,target)) || identical(reference,target)) {
    sc_input("Supply an indexed SingleCellExperiment and distinct reference and target labels.")
  }
  cell_data <- as.data.frame(SummarizedExperiment::colData(sce))
  if (!all(c(sample_col, group_col) %in% names(cell_data)) || anyNA(cell_data[c(sample_col, group_col)])) {
    sc_input("Supply complete sample and group metadata on every cell.")
  }
  select <- cell_data[[group_col]] %in% c(reference, target)
  sce <- sce[, select]
  cell_data <- cell_data[select, , drop = FALSE]
  samples <- sc_labels(cell_data[[sample_col]], "biological sample")
  cell_data[[sample_col]] <- samples
  group <- factor(cell_data[[group_col]], levels = c(reference, target))
  design_data <- unique(data.frame(sample = samples, condition = group))
  if (anyDuplicated(design_data$sample) || any(table(design_data$condition) < 2L)) {
    sc_input("Each biological sample must belong to exactly one condition, with replication in both groups.")
  }
  rownames(design_data) <- design_data$sample
  if (length(covariates)) {
    if (!is.data.frame(sample_metadata) || !all(rownames(design_data) %in% rownames(sample_metadata)) ||
        !all(covariates %in% names(sample_metadata)) || anyDuplicated(covariates) ||
        !identical(covariates, make.names(covariates)) || any(covariates %in% c("sample","condition"))) {
      sc_input("Milo covariates must be fields in the sample-indexed metadata.")
    }
    design_data <- cbind(design_data, sample_metadata[rownames(design_data), covariates, drop = FALSE])
    if (anyNA(design_data)) sc_input("Milo sample covariates cannot be missing.")
  }
  embedding <- SingleCellExperiment::reducedDim(sce, reduction)
  if (any(!is.finite(embedding)) || k < 2L || k >= nrow(embedding) || d < 2L || d > ncol(embedding) ||
      !is.finite(prop) || prop <= 0 || prop > 1) sc_input("Choose valid Milo embedding, graph and sampling dimensions.")
  formula <- stats::reformulate(c(covariates, "condition"))
  design <- stats::model.matrix(formula, design_data)
  if (qr(design)$rank != ncol(design) || nrow(design) <= ncol(design)) sc_input("Milo sample design is not estimable.")
  milo <- miloR::buildGraph(miloR::Milo(sce), k = k, d = d, reduced.dim = reduction, transposed = TRUE)
  milo <- sc_with_seed(seed, miloR::makeNhoods(milo, k = k, d = d, prop = prop, refined = TRUE, reduced_dims = reduction))
  milo <- miloR::countCells(milo, samples = sample_col, meta.data = cell_data)
  milo <- miloR::calcNhoodDistance(milo, d = d, reduced.dim = reduction)
  design_data <- design_data[colnames(miloR::nhoodCounts(milo)), , drop = FALSE]
  tab <- miloR::testNhoods(milo, design = formula, design.df = design_data, robust = robust)
  list(table = tab, model = milo, design = design_data, formula = formula, reduction = reduction,
       reference = reference, target = target, k = k, d = d, prop = prop, seed = seed, method = "miloR")
}

milo_abundance_results <- function(result, max_fdr = NULL, limit = 20L) {
  tab <- result$table
  if (!is.null(max_fdr)) tab <- tab[which(tab$SpatialFDR <= max_fdr), , drop = FALSE]
  sc_top(tab, order(tab$SpatialFDR, -abs(tab$logFC)), limit)
}

plot_milo_abundance <- function(result, family = sc_font()) {
  tab <- result$table
  ggplot2::ggplot(tab, ggplot2::aes(logCPM, logFC, colour = SpatialFDR <= 0.1)) +
    ggplot2::geom_point() + ggplot2::geom_hline(yintercept = 0, linetype = 2) +
    ggplot2::labs(x = "Neighborhood log CPM", y = paste(result$target, "−", result$reference),
                  colour = "Spatial FDR ≤ 0.1") + theme_sc_minimal(family = family)
}

milo_neighborhood_overview <- function(result, cell_type_col = NULL, neighborhoods = NULL,
                                       max_fdr = NULL, limit = 12L, include_sample_counts = FALSE,
                                       sample_limit = 60L) {
  model <- result$model
  table <- milo_abundance_results(result, max_fdr, limit = NULL)
  if (!is.null(neighborhoods)) table <- table[table$Nhood %in% neighborhoods, , drop = FALSE]
  matched <- nrow(table)
  table <- sc_top(table, limit = limit)
  membership <- miloR::nhoods(model)
  counts <- miloR::nhoodCounts(model)
  index <- as.integer(as.character(table$Nhood))
  if (ncol(membership) != nrow(counts) || anyNA(index) || any(!index %in% seq_len(nrow(counts)))) {
    sc_input("Neighborhood IDs do not align with native Milo membership and sample counts.")
  }
  selected_counts <- counts[index, , drop = FALSE]
  design <- result$design[colnames(counts), , drop = FALSE]
  xy <- SingleCellExperiment::reducedDim(model, result$reduction)[, 1:2, drop = FALSE]
  md <- as.data.frame(SummarizedExperiment::colData(model))
  if (!is.null(cell_type_col) && (!sc_scalar(cell_type_col) || !cell_type_col %in% names(md))) {
    sc_input("Choose a cell annotation field from the fitted Milo object.")
  }
  cells <- lapply(index, function(i) which(membership[, i] != 0))
  centers <- lapply(cells, function(i) colMeans(xy[i, , drop = FALSE]))
  table$x <- vapply(centers, "[", numeric(1), 1L)
  table$y <- vapply(centers, "[", numeric(1), 2L)
  table$cells <- lengths(cells)
  table$reference_samples <- Matrix::rowSums(selected_counts[, design$condition == result$reference, drop = FALSE] > 0)
  table$target_samples <- Matrix::rowSums(selected_counts[, design$condition == result$target, drop = FALSE] > 0)
  composition <- if (!is.null(cell_type_col)) do.call(rbind, lapply(seq_along(cells), function(j) {
    n <- as.data.frame(table(cell_type = md[cells[[j]], cell_type_col], useNA = "ifany"))
    data.frame(Nhood = table$Nhood[j], cell_type = n$cell_type, cells = n$Freq, fraction = n$Freq / sum(n$Freq))
  })) else NULL
  sample_counts <- if (include_sample_counts) sc_top(data.frame(
    Nhood = rep(table$Nhood, times = ncol(counts)), sample = rep(colnames(counts), each = nrow(table)),
    condition = rep(design$condition, each = nrow(table)), cells = as.numeric(selected_counts)),
    limit = sample_limit)
  list(table = table, composition = composition, sample_counts = sample_counts, matched = matched,
       sample_count_rows = length(selected_counts),
       reduction = result$reduction, reference = result$reference, target = result$target)
}

plot_milo_neighborhoods <- function(overview, family = sc_font()) {
  ggplot2::ggplot(overview$table, ggplot2::aes(x, y, size = cells, colour = logFC)) +
    ggplot2::geom_point() + ggplot2::scale_colour_gradient2() +
    ggplot2::labs(x = paste(overview$reduction, "1"), y = paste(overview$reduction, "2"),
                  colour = paste(overview$target, "−", overview$reference)) + theme_sc_minimal(family = family)
}
