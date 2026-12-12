# Consolidates both original per-cell-type FindMarkers wrappers.
run_pairwise_de_by_celltype <- function(seurat_obj, group_col, target, reference = NULL,
                                        cell_type_col = NULL, assay = "RNA",
                                        mode = c("cell_level", "cluster_markers"), min_cells = 3L,
                                        test_method = "wilcox", min_pct = 0.1, logfc_threshold = 0.25,
                                        padj_threshold = 0.05, only_pos = FALSE, test_args = list()) {
  mode <- match.arg(mode)
  md <- sc_meta(seurat_obj, unique(c(group_col, cell_type_col)))
  groups <- sc_labels(md[[group_col]], group_col)
  if (length(target) != 1L || !target %in% groups || !is.finite(min_cells) || min_cells < 1 ||
      !is.finite(padj_threshold) || padj_threshold <= 0 || padj_threshold > 1) sc_input("Invalid target or thresholds.")
  if (mode == "cell_level" && is.null(reference)) sc_input("Supply the reference group for a cell-level comparison.")
  if (mode == "cluster_markers" && !is.null(cell_type_col)) sc_input("For cluster markers, use the cluster column as group_col.")
  if (!is.null(reference) && (length(reference) != 1L || !reference %in% groups || reference == target)) {
    sc_input("Reference must be a different observed group.")
  }
  layer <- if (test_method %in% c("negbinom", "poisson", "DESeq2")) "counts" else "data"
  if (inherits(seurat_obj[[assay]], "SCTAssay")) sc_input("Use a joined RNA assay with this wrapper; SCT DE needs separate model preparation.")
  obj <- sc_layer_object(seurat_obj, assay, layer)
  counted <- colnames(sc_matrix(obj, assay, layer))
  if (!setequal(counted, rownames(md))) sc_input("The requested assay does not cover all selected cells.")
  types <- if (is.null(cell_type_col)) rep("all_cells", nrow(md)) else sc_labels(md[[cell_type_col]], cell_type_col)
  results <- lapply(split(seq_len(nrow(md)), types), function(ix) {
    cells1 <- rownames(md)[ix[groups[ix] == target]]
    cells2 <- rownames(md)[ix[if (is.null(reference)) groups[ix] != target else groups[ix] == reference]]
    counts <- c(target = length(cells1), reference = length(cells2))
    result <- list(status = "invalid_input", cell_counts = counts, table = NULL, significant = NULL)
    if (any(counts < min_cells)) {
      result$message <- "The comparison has too few cells in one group."
      return(result)
    }
    sub <- obj[, c(cells1, cells2)]
    SeuratObject::Idents(sub) <- ifelse(colnames(sub) %in% cells1, "target", "reference")
    tryCatch({
      args <- list(object = sub, assay = assay, ident.1 = "target", ident.2 = "reference",
                   test.use = test_method, slot = layer, min.pct = min_pct, logfc.threshold = logfc_threshold,
                   only.pos = only_pos, min.cells.group = min_cells, verbose = FALSE)
      tab <- do.call(Seurat::FindMarkers, c(args, test_args))
      tab <- cbind(data.frame(gene = rownames(tab)), tab)
      rownames(tab) <- NULL
      if (nrow(tab) && !"p_val_adj" %in% names(tab)) tab$p_val_adj <- stats::p.adjust(tab$p_val, method = "BH")
      significant <- tab[which(tab$p_val_adj < padj_threshold), , drop = FALSE]
      list(status = if (nrow(significant)) "ok" else "no_significant_results", cell_counts = counts,
           table = tab, significant = significant)
    }, error = function(error) list(status = "failed", cell_counts = counts, message = conditionMessage(error)))
  })
  list(mode = mode, target = target, reference = reference, assay = assay, layer = layer, results = results)
}


de_overview <- function(result) {
  do.call(rbind, lapply(names(result$results), function(stratum) {
    entry <- result$results[[stratum]]
    data.frame(stratum = stratum, status = entry$status, target_cells = unname(entry$cell_counts["target"]),
               reference_cells = unname(entry$cell_counts["reference"]),
               reported = if (is.null(entry$table)) NA_integer_ else nrow(entry$table),
               significant = if (is.null(entry$significant)) NA_integer_ else nrow(entry$significant))
  }))
}

de_genes <- function(result, stratum, genes = NULL, significant = FALSE, limit = 20L) {
  entry <- result$results[[stratum]]
  if (is.null(entry)) sc_input("Choose a stratum from de_overview().")
  tab <- if (significant) entry$significant else entry$table
  if (is.null(tab) || !nrow(tab)) return(list(status = entry$status, table = tab))
  if (!is.null(genes)) tab <- tab[tab$gene %in% genes, , drop = FALSE]
  list(status = entry$status, table = sc_top(tab, order(tab$p_val_adj, tab$p_val), limit))
}

plot_de_effects <- function(result, stratum, family = sc_font()) {
  tab <- de_genes(result, stratum, limit = NULL)$table
  if (is.null(tab) || !nrow(tab)) sc_input("No reported DE rows to plot.")
  fc <- intersect(c("avg_log2FC", "avg_logFC", "avg_diff"), names(tab))
  if (!length(fc)) sc_input("The result does not expose a supported effect column.")
  tab$effect <- tab[[fc[1]]]
  tab$significance <- -log10(pmax(tab$p_val_adj, .Machine$double.xmin))
  ggplot2::ggplot(tab, ggplot2::aes(effect, significance)) + ggplot2::geom_point(alpha = 0.6) +
    ggplot2::labs(x = paste(fc[1], "(target relative to reference)"), y = "-log10(adjusted p)") +
    theme_sc_minimal(family = family)
}
