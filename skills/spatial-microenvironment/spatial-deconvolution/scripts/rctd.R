rctd_inputs <- function(spatial, reference, cell_type_col, spatial_assay = "Spatial",
                         reference_assay = "RNA", image = NULL, coordinates = NULL) {
  sc <- sc_matrix(reference, reference_assay, "counts")
  spots <- sc_matrix(spatial, spatial_assay, "counts")
  sc_numeric_matrix(sc, counts = TRUE)
  sc_numeric_matrix(spots, counts = TRUE)
  types <- sc_labels(sc_meta(reference, cell_type_col, colnames(sc))[[cell_type_col]], cell_type_col)
  if (length(unique(types)) < 2L) sc_input("The reference must contain at least two annotated cell types.")
  if (!length(intersect(rownames(sc), rownames(spots)))) sc_input("Reference and spatial counts have no matching genes.")
  if (is.null(coordinates)) {
    images <- SeuratObject::Images(spatial, assay = spatial_assay)
    if (is.null(image)) {
      if (length(images) != 1L) sc_input("Select one spatial image or provide barcode-indexed coordinates.")
      image <- images[1]
    }
    if (!image %in% images) sc_input("The selected image is not associated with the spatial assay.")
    coordinates <- Seurat::GetTissueCoordinates(spatial, image = image)
  }
  columns <- if (all(c("x", "y") %in% names(coordinates))) c("x", "y") else c("imagecol", "imagerow")
  if (!all(columns %in% names(coordinates)) || is.null(rownames(coordinates)) ||
      anyDuplicated(rownames(coordinates))) sc_input("Coordinates need unique, matching spot IDs and numeric x/y columns.")
  barcodes <- intersect(rownames(coordinates), colnames(spots))
  if (!length(barcodes)) sc_input("No spatial barcode occurs in both coordinates and counts.")
  coords <- as.data.frame(coordinates[barcodes, columns, drop = FALSE])
  if (!all(vapply(coords, is.numeric, logical(1))) || any(!is.finite(as.matrix(coords)))) sc_input("Invalid spatial coordinates.")
  names(coords) <- c("x", "y")
  spots <- spots[, barcodes, drop = FALSE]
  if (any(Matrix::colSums(spots) <= 0) || any(Matrix::colSums(sc) <= 0)) sc_input("Remove zero-count spots or reference cells explicitly.")
  list(reference_counts = sc, reference_types = stats::setNames(factor(types), colnames(sc)),
       reference_umi = Matrix::colSums(sc), spatial_counts = spots, coordinates = coords,
       spatial_umi = Matrix::colSums(spots))
}

rctd_align_weights <- function(weights, barcodes) {
  weights <- as.matrix(weights)
  if (is.null(rownames(weights)) || is.null(colnames(weights)) || anyDuplicated(rownames(weights)) ||
      anyDuplicated(colnames(weights)) || any(!rownames(weights) %in% barcodes)) sc_input("Invalid RCTD weight IDs.")
  cells <- colnames(weights)
  keys <- make.unique(paste0("RCTD_", make.names(cells)))
  md <- matrix(NA_real_, length(barcodes), length(keys), dimnames = list(barcodes, keys))
  md[rownames(weights), ] <- weights
  top <- rep(NA_character_, nrow(md))
  resolved <- which(rowSums(is.finite(md)) == ncol(md) & rowSums(md, na.rm = TRUE) > 0)
  if (length(resolved)) top[resolved] <- cells[max.col(md[resolved, , drop = FALSE], ties.method = "first")]
  list(metadata = data.frame(md, RCTD_first_type = top, check.names = FALSE),
       cell_type_columns = stats::setNames(keys, cells))
}

run_rctd_deconvolution <- function(spatial, reference, cell_type_col, spatial_assay = "Spatial",
                                     reference_assay = "RNA", image = NULL, coordinates = NULL,
                                     max_cores = 1L) {
  if (is.list(spatial) && !inherits(spatial, "Seurat")) {
    if (!length(spatial) || is.null(names(spatial)) || anyDuplicated(names(spatial)) ||
        any(!nzchar(names(spatial)))) sc_input("Supply a uniquely named list of spatial objects.")
    if (!is.null(coordinates) || !is.null(image)) sc_input("Supply per-slice coordinates or an image in separate calls.")
    return(lapply(spatial, function(slice) tryCatch(
      run_rctd_deconvolution(slice, reference, cell_type_col, spatial_assay, reference_assay, max_cores = max_cores),
      skill_input_error = function(error) list(status = "invalid_input", message = conditionMessage(error)),
      error = function(error) list(status = "failed", message = conditionMessage(error)))))
  }
  input <- rctd_inputs(spatial, reference, cell_type_col, spatial_assay, reference_assay, image, coordinates)
  if (length(max_cores) != 1L || !is.finite(max_cores) || max_cores < 1L) sc_input("Invalid max_cores.")
  sc_require("spacexr")
  required <- c("Reference", "SpatialRNA", "create.RCTD", "run.RCTD")
  if (!all(required %in% getNamespaceExports("spacexr"))) stop("Installed spacexr lacks the Reference/create.RCTD API.")
  ref <- spacexr::Reference(input$reference_counts, input$reference_types, input$reference_umi)
  query <- spacexr::SpatialRNA(input$coordinates, input$spatial_counts, input$spatial_umi)
  fit <- spacexr::create.RCTD(query, ref, max_cores = max_cores)
  fit <- spacexr::run.RCTD(fit, doublet_mode = "full")
  weights <- fit@results$weights
  if (is.null(weights) || !nrow(weights) || !any(rowSums(as.matrix(weights), na.rm = TRUE) > 0)) {
    return(list(status = "no_fitted_spots", model = fit))
  }
  aligned <- rctd_align_weights(weights, colnames(spatial))
  if (any(names(aligned$metadata) %in% names(spatial[[]]))) sc_input("RCTD metadata would overwrite an existing column.")
  list(status = "ok", model = fit, weights = weights, coordinates = input$coordinates,
       cell_type_columns = aligned$cell_type_columns,
       object = SeuratObject::AddMetaData(spatial, aligned$metadata))
}

plot_rctd_abundance <- function(result, cell_type, pt_size_factor = 1.6, image = NULL, crop = TRUE) {
  column <- unname(result$cell_type_columns[cell_type])
  if (!identical(result$status, "ok") || length(column) != 1L || is.na(column)) sc_input("Select a fitted cell type.")
  plot <- Seurat::SpatialFeaturePlot(result$object, features = column, images = image,
                                     pt.size.factor = pt_size_factor, crop = crop)
  (plot & ggplot2::labs(fill = cell_type)) & ggplot2::theme(text = ggplot2::element_text(family = sc_font()))
}


rctd_overview <- function(result) {
  data.frame(status = result$status, fitted_rows = NROW(result$weights),
             types = if (is.null(result$weights)) NA_integer_ else ncol(result$weights),
             spots_in_object = if (is.null(result$object)) NA_integer_ else ncol(result$object))
}

rctd_weights <- function(result, cell_type, spots = NULL, limit = 20L) {
  if (!identical(result$status, "ok") || !cell_type %in% names(result$cell_type_columns)) {
    sc_input("Choose a cell type from a fitted RCTD result.")
  }
  values <- result$object[[]][[result$cell_type_columns[[cell_type]]]]
  tab <- data.frame(spot = colnames(result$object), cell_type = cell_type, weight = values)
  if (!is.null(spots)) tab <- tab[tab$spot %in% spots, , drop = FALSE]
  sc_top(tab, order(-tab$weight), limit)
}

plot_rctd_coordinates <- function(result, cell_type, family = sc_font()) {
  if (is.null(result$coordinates)) sc_input("Use a result with recorded spatial coordinates.")
  tab <- rctd_weights(result, cell_type, spots = rownames(result$coordinates), limit = NULL)
  tab <- cbind(tab, result$coordinates[tab$spot, c("x", "y"), drop = FALSE])
  ggplot2::ggplot(tab, ggplot2::aes(x, y, colour = weight)) +
    ggplot2::geom_point() + ggplot2::coord_equal() +
    ggplot2::scale_colour_viridis_c(na.value = "grey80") +
    ggplot2::labs(colour = cell_type) + theme_sc_minimal(family = family)
}

rctd_spatial_summary <- function(result, cell_type, metadata = NULL, region_col = NULL,
                                 slice_col = NULL, limit = 20L) {
  if (identical(result$status, "ok")) result <- list(slice = result)
  if (!length(result) || !sc_strings(names(result))) sc_input("Supply a fitted RCTD result or named slice results.")
  status <- data.frame(slice = names(result), status = vapply(result, function(x) x$status, character(1)))
  fitted_slices <- status$slice[status$status == "ok"]
  if (length(result) > 1L && !is.null(metadata) &&
      (!is.list(metadata) || is.data.frame(metadata) || !all(fitted_slices %in% names(metadata)))) {
    sc_input("Supply spot-indexed metadata separately for each named slice.")
  }
  rows <- lapply(fitted_slices, function(name) {
    fit <- result[[name]]
    weights <- rctd_weights(fit, cell_type, limit = NULL)
    fields <- unique(c(region_col, slice_col))
    md <- if (is.null(metadata)) fit$object[[]] else if (is.data.frame(metadata)) metadata else metadata[[name]]
    labels <- sc_query_metadata(weights$spot, md, fields)
    groups <- sc_groups(labels, fields)
    do.call(rbind, lapply(groups, function(i) {
      metrics <- cbind(slice = name, cell_type = cell_type, sc_distribution(weights$weight[i]))
      out <- cbind(metrics, labels[i[1], , drop = FALSE], row.names = NULL)
      names(out) <- make.unique(names(out), sep = "_metadata")
      out
    }))
  })
  tab <- if (length(rows)) do.call(rbind, rows) else data.frame()
  list(table = sc_top(tab, limit = limit), rows = nrow(tab), status = status)
}

plot_rctd_spatial_summary <- function(summary, group_col = "slice", family = sc_font()) {
  if (!nrow(summary$table) || !sc_scalar(group_col) || !group_col %in% names(summary$table)) {
    sc_input("Choose a grouping field from the spatial summary.")
  }
  tab <- summary$table
  tab$plot_group <- tab[[group_col]]
  ggplot2::ggplot(tab, ggplot2::aes(plot_group, median)) +
    ggplot2::geom_linerange(ggplot2::aes(ymin = q25, ymax = q75)) + ggplot2::geom_point() +
    ggplot2::facet_wrap(~slice) + ggplot2::labs(x = group_col, y = "Fitted weight") +
    theme_sc_minimal(family = family)
}
