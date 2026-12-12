export_seurat_for_scanpy <- function(seurat_obj, output_dir, assay = SeuratObject::DefaultAssay(seurat_obj),
                                     layer = "counts", export_reductions = TRUE, compress = TRUE,
                                     feature_names = NULL, feature_type = "Gene Expression") {
  sc_require("Matrix")
  if (compress) sc_require("R.utils")
  x <- sc_matrix(seurat_obj, assay, layer)
  cell_ids <- colnames(x)
  gene_ids <- rownames(x)
  md <- seurat_obj[[]]
  sc_meta(seurat_obj, cells = cell_ids)
  if (is.null(feature_names)) feature_names <- gene_ids
  if (!is.null(names(feature_names))) feature_names <- unname(feature_names[gene_ids])
  if (length(feature_names) != nrow(x)) sc_input("Provide feature names aligned to matrix rows.")
  sc_labels(feature_names, "feature names")
  if (length(feature_type) != 1L || any(grepl("[\t\r\n]", c(cell_ids, gene_ids, feature_names, feature_type)))) {
    sc_input("Identifiers and feature type must be valid TSV fields.")
  }
  if (file.exists(output_dir)) sc_input("Choose a new output directory.")
  reductions <- if (export_reductions) names(seurat_obj@reductions) else character()
  if (any(!grepl("^[A-Za-z0-9][A-Za-z0-9_.-]*$", reductions))) sc_input("Unsafe reduction name for export.")
  dir.create(output_dir, recursive = TRUE)
  paths <- file.path(output_dir, c("matrix.mtx", "features.tsv", "barcodes.tsv"))
  Matrix::writeMM(if (inherits(x, "sparseMatrix")) x else Matrix::Matrix(x, sparse = TRUE), paths[1])
  utils::write.table(data.frame(gene_ids, feature_names, feature_type), paths[2], sep = "\t",
                     quote = FALSE, row.names = FALSE, col.names = FALSE)
  writeLines(cell_ids, paths[3])
  md <- md[cell_ids, , drop = FALSE]
  if ("barcode" %in% names(md)) names(md)[names(md) == "barcode"] <- make.unique(c(names(md), "barcode"))[ncol(md) + 1L]
  meta_path <- file.path(output_dir, "metadata.csv")
  utils::write.csv(data.frame(barcode = cell_ids, md, check.names = FALSE), meta_path, row.names = FALSE)
  if (length(reductions)) dir.create(file.path(output_dir, "reductions"))
  reduction_paths <- file.path(output_dir, "reductions", paste0(reductions, ".csv"))
  for (i in seq_along(reductions)) {
    coords <- SeuratObject::Embeddings(seurat_obj[[reductions[i]]])
    cells <- cell_ids[cell_ids %in% rownames(coords)]
    utils::write.csv(data.frame(barcode = cells, coords[cells, , drop = FALSE], check.names = FALSE),
                     reduction_paths[i], row.names = FALSE)
  }
  if (compress) {
    for (path in paths) R.utils::gzip(path, remove = TRUE)
    paths <- paste0(paths, ".gz")
  }
  list(status = "ok", files = c(paths, meta_path, if (length(reductions)) reduction_paths),
       assay = assay, layer = layer, dimensions = dim(x))
}


seurat_export_overview <- function(result) {
  data.frame(status = result$status, assay = result$assay, layer = result$layer,
             features = result$dimensions[1], cells = result$dimensions[2],
             files = length(result$files))
}


plot_export_sizes <- function(result, family = sc_font()) {
  if (!identical(result$status,"ok") || !length(result$files)) sc_input("Supply a successful export.")
  size <- file.info(result$files)$size
  if (anyNA(size)) sc_input("Export files must still be accessible from this R session.")
  tab <- data.frame(file = result$files, bytes = size)
  ggplot2::ggplot(tab, ggplot2::aes(stats::reorder(file,bytes),bytes)) +
    ggplot2::geom_col() + ggplot2::coord_flip() + ggplot2::labs(x = NULL, y = "File size (bytes)") +
    theme_sc_minimal(family = family)
}
