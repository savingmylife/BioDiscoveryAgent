# Optional QC, per-sample cleanup and normalization from run_seurat_workflow.
run_seurat_workflow <- function(seurat_obj, method = c("standard", "SCT"), assay = "RNA",
                                species = c("human", "mouse"), sample_col = NULL,
                                ncount_rna_min = 150, ncount_rna_max = 99999,
                                nfeature_rna_min = 150, nfeature_rna_max = 99999,
                                percent_mt_max = 5, decontX_threshold = NULL,
                                doublet_rate = NULL, cell_cycle_genes = NULL,
                                vars_to_regress = NULL, nfeatures = NULL, feature_symbols = NULL,
                                verbose = FALSE) {
  method <- match.arg(method)
  species <- match.arg(species)
  if (is.null(nfeatures)) nfeatures <- if (method == "SCT") 3000L else 2000L
  if (any(!is.finite(c(ncount_rna_min, ncount_rna_max, nfeature_rna_min, nfeature_rna_max, percent_mt_max,
                       nfeatures))) || ncount_rna_min >= ncount_rna_max || nfeature_rna_min >= nfeature_rna_max ||
      (!is.null(percent_mt_max) && (length(percent_mt_max) != 1L || percent_mt_max <= 0)) ||
      nfeatures < 1) sc_input("Invalid QC or variable feature thresholds.")
  if (!is.null(decontX_threshold) && (length(decontX_threshold) != 1L || !is.finite(decontX_threshold) ||
                                     decontX_threshold <= 0 || decontX_threshold > 1)) sc_input("Invalid DecontX threshold.")
  if (!is.null(doublet_rate) && (length(doublet_rate) != 1L || !is.finite(doublet_rate) ||
                                 doublet_rate <= 0 || doublet_rate >= 1)) sc_input("Invalid expected doublet rate.")
  md <- sc_meta(seurat_obj, sample_col)
  if ((!is.null(decontX_threshold) || !is.null(doublet_rate)) && is.null(sample_col)) {
    sc_input("Supply the capture/sample column for ambient RNA or doublet processing.")
  }
  if (!is.null(decontX_threshold)) sc_require("decontX")
  if (!is.null(doublet_rate)) sc_require("scDblFinder", "SingleCellExperiment")
  counts <- sc_matrix(seurat_obj, assay, "counts")
  sc_numeric_matrix(counts, counts = TRUE)
  if (!setequal(colnames(counts), rownames(md))) sc_input("Counts do not cover the object; subset to the counted cells first.")
  counts <- counts[, rownames(md), drop = FALSE]
  genes <- rownames(counts)
  if (!is.null(feature_symbols)) {
    if (!is.character(feature_symbols) || is.null(names(feature_symbols)) || anyNA(names(feature_symbols)) ||
        anyDuplicated(names(feature_symbols))) sc_input("Supply a character vector of symbols named by unique assay feature IDs.")
    genes <- unname(feature_symbols[genes])
  }
  mt <- if (species == "mouse") "^mt-" else "^MT-"
  ribo <- if (species == "mouse") "^Rp[ls]" else "^RP[LS]"
  hb <- if (species == "mouse") "^Hb[ab]" else "^HB[AB]"
  total <- Matrix::colSums(counts)
  detected <- Matrix::colSums(counts > 0)
  matched <- list(mt = grepl(mt, genes), ribo = grepl(ribo, genes), hb = grepl(hb, genes))
  if (!is.null(percent_mt_max) && !any(matched$mt)) {
    sc_input("No mitochondrial symbols matched. Supply mapped symbols or set percent_mt_max = NULL for assays without mitochondrial features.")
  }
  fraction <- function(matches) {
    if (!any(matches)) return(rep(NA_real_, ncol(counts)))
    ifelse(total > 0, 100 * Matrix::colSums(counts[matches, , drop = FALSE]) / total, NA_real_)
  }
  qc <- data.frame(cell_id = colnames(counts), total = total, features = detected,
                   percent.mt = fraction(matched$mt), percent.ribo = fraction(matched$ribo), percent.hb = fraction(matched$hb),
                   row.names = colnames(counts))
  qc$passed_qc <- with(qc, total > ncount_rna_min & total < ncount_rna_max &
                        features > nfeature_rna_min & features < nfeature_rna_max)
  if (!is.null(percent_mt_max)) qc$passed_qc <- qc$passed_qc & !is.na(qc$percent.mt) & qc$percent.mt < percent_mt_max
  qc$contamination <- NA_real_
  qc$doublet_class <- NA_character_
  qc$retained <- FALSE
  keep <- rownames(qc)[qc$passed_qc]
  if (!length(keep)) return(list(status = "no_cells_after_qc", object = NULL, qc = qc))
  if (!is.null(decontX_threshold) || !is.null(doublet_rate)) {
    groups <- split(keep, sc_labels(md[keep, sample_col], sample_col))
    keep <- unlist(lapply(groups, function(cells) {
      if (!is.null(decontX_threshold)) {
        estimate <- decontX::decontX(counts[, cells, drop = FALSE])$contamination
        if (!is.null(names(estimate))) estimate <- estimate[cells]
        if (length(estimate) != length(cells) || any(!is.finite(estimate))) {
          stop("DecontX did not return a contamination estimate for every input cell.")
        }
        qc[cells, "contamination"] <<- estimate
        cells <- cells[qc[cells, "contamination"] < decontX_threshold]
      }
      if (length(cells) && !is.null(doublet_rate)) {
        sce <- SingleCellExperiment::SingleCellExperiment(list(counts = counts[, cells, drop = FALSE]))
        sce <- scDblFinder::scDblFinder(sce, dbr = doublet_rate)
        qc[cells, "doublet_class"] <<- as.character(sce$scDblFinder.class[match(cells, colnames(sce))])
        cells <- cells[which(qc[cells, "doublet_class"] == "singlet")]
      }
      cells
    }), use.names = FALSE)
  }
  qc$retained <- qc$cell_id %in% keep
  if (!length(keep)) return(list(status = "no_cells_after_cleanup", object = NULL, qc = qc))
  obj <- sc_layer_object(seurat_obj[, qc$cell_id[qc$retained]], assay, "counts")
  SeuratObject::DefaultAssay(obj) <- assay
  obj <- SeuratObject::AddMetaData(obj, qc[colnames(obj), c("percent.mt", "percent.ribo", "percent.hb")])
  if (method == "standard" || !is.null(cell_cycle_genes)) obj <- Seurat::NormalizeData(obj, verbose = verbose)
  if (!is.null(cell_cycle_genes)) {
    s <- intersect(cell_cycle_genes$s.genes, rownames(obj[[assay]]))
    g <- intersect(cell_cycle_genes$g2m.genes, rownames(obj[[assay]]))
    if (!length(s) || !length(g)) sc_input("Provide matching S and G2M gene IDs for this species.")
    obj <- Seurat::CellCycleScoring(obj, s.features = s, g2m.features = g, set.ident = FALSE)
  }
  sc_meta(obj, vars_to_regress)
  if (method == "SCT") {
    obj <- Seurat::SCTransform(obj, assay = assay, vst.flavor = "v2", variable.features.n = nfeatures,
                               vars.to.regress = vars_to_regress, return.only.var.genes = FALSE, verbose = verbose)
  } else {
    obj <- Seurat::FindVariableFeatures(obj, selection.method = "vst", nfeatures = nfeatures, verbose = verbose)
    obj <- Seurat::ScaleData(obj, vars.to.regress = vars_to_regress, verbose = verbose)
  }
  list(status = "ok", object = obj, qc = qc)
}


preprocessing_overview <- function(result) {
  qc <- result$qc
  data.frame(status = result$status, cells = nrow(qc), retained = sum(qc$retained),
             excluded = sum(!qc$retained), mt_observed = sum(!is.na(qc$percent.mt)))
}

preprocessing_cells <- function(result, retained = NULL, sort = c("stored", "mt", "counts"), limit = 20L) {
  qc <- result$qc
  if (!is.null(retained)) qc <- qc[qc$retained %in% retained, , drop = FALSE]
  ix <- switch(match.arg(sort), stored = seq_len(nrow(qc)), mt = order(-qc$percent.mt),
               counts = order(-qc$total))
  sc_top(qc, ix, limit)
}

plot_preprocessing_qc <- function(result, family = sc_font()) {
  ggplot2::ggplot(result$qc, ggplot2::aes(total, features, colour = retained)) +
    ggplot2::geom_point(alpha = 0.45) + theme_sc_minimal(family = family) +
    ggplot2::labs(x = "Raw counts per cell", y = "Detected features per cell", colour = "Retained")
}
