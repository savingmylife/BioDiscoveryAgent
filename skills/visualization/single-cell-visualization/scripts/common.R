# Shared Seurat layer, validation and graphics helpers.
sc_input <- function(message) {
  stop(structure(list(message = message, call = NULL), class = c("skill_input_error", "error", "condition")))
}

sc_require <- function(...) {
  for (pkg in c(...)) {
    if (!requireNamespace(pkg, quietly = TRUE)) stop("Required R package unavailable: ", pkg, call. = FALSE)
  }
}

sc_meta <- function(object, fields = character(), cells = colnames(object)) {
  if (!inherits(object, "Seurat")) sc_input("Expected a Seurat object.")
  md <- object[[]]
  if (any(!fields %in% colnames(md))) sc_input(paste("Missing metadata:", paste(setdiff(fields, names(md)), collapse = ", ")))
  if (anyNA(cells) || anyDuplicated(cells) || any(!cells %in% rownames(md))) sc_input("Invalid or unmatched cell IDs.")
  md[cells, fields, drop = FALSE]
}

sc_labels <- function(values, name) {
  labels <- as.character(values)
  if (!length(labels) || anyNA(labels) || any(!nzchar(trimws(labels)))) {
    sc_input(paste("Missing or empty labels:", name))
  }
  labels
}

sc_layer_object <- function(object, assay, layer) {
  sc_meta(object)
  if (!assay %in% names(object@assays)) sc_input(paste("Missing assay:", assay))
  available <- SeuratObject::Layers(object[[assay]], search = NA)
  split_layers <- available[startsWith(available, paste0(layer, "."))]
  if (layer %in% available && length(split_layers)) sc_input(paste("Exact and split layers coexist:", layer))
  if (length(split_layers)) {
    if (!inherits(object[[assay]], "Assay5")) sc_input("Split layers require a Seurat v5 Assay5.")
    memberships <- lapply(split_layers, function(name) colnames(SeuratObject::LayerData(object[[assay]], layer = name)))
    if (anyDuplicated(unlist(memberships))) sc_input(paste("Overlapping cells among split layers:", layer))
    object <- SeuratObject::JoinLayers(object, assay = assay, layers = layer, new = layer)
  }
  if (!layer %in% SeuratObject::Layers(object[[assay]], search = NA)) sc_input(paste("Missing layer:", layer))
  object
}

sc_matrix <- function(object, assay = "RNA", layer = "counts") {
  object <- sc_layer_object(object, assay, layer)
  x <- SeuratObject::LayerData(object[[assay]], layer = layer)
  if (!length(x) || any(dim(x) == 0L) || is.null(rownames(x)) || is.null(colnames(x)) ||
      anyDuplicated(rownames(x)) || anyDuplicated(colnames(x))) sc_input("Layer must have unique features and cell IDs.")
  x
}

sc_numeric_matrix <- function(x, counts = FALSE, nonnegative = TRUE) {
  if (!is.matrix(x) && !inherits(x, "sparseMatrix")) sc_input("This operation requires a base or Matrix-backed layer.")
  values <- if (inherits(x, "sparseMatrix")) x@x else x
  if (!is.numeric(values) || any(!is.finite(values)) ||
      ((counts || nonnegative) && any(values < 0)) || (counts && any(values != round(values)))) {
    message <- if (counts) "Expected finite nonnegative integer counts." else if (nonnegative) {
      "Expected finite nonnegative expression."
    } else "Expected finite numeric values."
    sc_input(message)
  }
  invisible(x)
}

sc_palettes <- list(
  npg = c(
    "#E64B35", "#4DBBD5", "#00A087", "#3C5488",
    "#F39B7F", "#8491B4", "#91D1C2", "#DC0000",
    "#7E6148", "#B09C85", "#3B4992", "#EE4C97",
    "#0072B5", "#BC3C29", "#20854E", "#E18727",
    "#7876B1", "#6F99AD", "#FFDC91", "#631879"
  ),
  muted = c(
    "#729ECE", "#FF9E4A", "#67BF5C", "#ED665D",
    "#AD8BC9", "#A8786E", "#ED97CA", "#A2A2A2",
    "#CDCC5D", "#6DCCDA", "#AD8D43", "#76D37E",
    "#E4969A", "#B69530", "#868686", "#CAB2D6",
    "#9C755F", "#FF9896", "#98DF8A", "#C5B0D5"
  ),
  vivid = c(
    "#1F77B4", "#FF7F0E", "#2CA02C", "#D62728",
    "#9467BD", "#8C564B", "#E377C2", "#7F7F7F",
    "#BCBD22", "#17BECF", "#AEC7E8", "#FFBB78",
    "#98DF8A", "#FF9896", "#C5B0D5", "#C49C94",
    "#F7B6D2", "#C7C7C7", "#DBDB8D", "#9EDAE5"
  ),
  retro = c(
    "#303841", "#D72631", "#A2D5C6", "#0779E4",
    "#FFC93C", "#4C3F98", "#950714", "#B5E5CF",
    "#3F72AF", "#FCE38A", "#2C3E50", "#E74C3C",
    "#ECF0F1", "#3498DB", "#2980B9", "#F39C12",
    "#D35400", "#BDC3C7", "#7F8C8D", "#1ABC9C"
  ),
  classic = c(
    "#E64B35", "#4DBBD5", "#00A087", "#3C5488",
    "#F39B7F", "#8491B4", "#91D1C2", "#DC0000",
    "#7E6148", "#B09C85", "#BC3C29", "#0072B5",
    "#E18727", "#20854E", "#7876B1", "#6F99AD",
    "#FFDC91", "#EE4C97", "#1F77B4", "#AEC7E8"
  ),
  elegant = c(
    "#66C2A5", "#FC8D62", "#8DA0CB", "#E78AC3",
    "#A6D854", "#FFD92F", "#E5C494", "#B3B3B3",
    "#1B9E77", "#D95F02", "#7570B3", "#E7298A",
    "#66A61E", "#E6AB02", "#A6761D", "#666666",
    "#A6CEE3", "#1F78B4", "#B2DF8A", "#33A02C"
  ),
  vibrant = c(
    "#E41A1C", "#377EB8", "#4DAF4A", "#984EA3",
    "#FF7F00", "#FFFF33", "#A65628", "#F781BF",
    "#999999", "#66C2A5", "#FC8D62", "#8DA0CB",
    "#E78AC3", "#A6D854", "#FFD92F", "#E5C494",
    "#B3B3B3", "#8DD3C7", "#FFFFB3", "#BEBADA"
  ),
  deep = c(
    "#1f77b4", "#ff7f0e", "#2ca02c", "#d62728",
    "#9467bd", "#8c564b", "#e377c2", "#7f7f7f",
    "#bcbd22", "#17becf", "#393b79", "#637939",
    "#8c6d31", "#843c39", "#7b4173", "#5254a3",
    "#8ca252", "#bd9e39", "#ad494a", "#a55194"
  ),
  scientific_balanced = c(
    "#1E3A8A", "#C62828", "#228B22", "#FFB300",
    "#8E44AD", "#17A2B8", "#E64A19", "#546E7A",
    "#7CB342", "#D81B60", "#0288D1", "#8D6E63",
    "#3949AB", "#F77F00", "#00897B", "#6B8E23",
    "#263238", "#B71C1C", "#4FC3F7", "#9CA3AF"
  ),
  scientific_deep = c(
    "#0B3C5D", "#8E0000", "#006D3C", "#D14900",
    "#5E3C99", "#00695C", "#1A237E", "#BF360C",
    "#556B2F", "#4F8A10", "#0E7C86", "#01579B",
    "#9C0D38", "#6D4C41", "#263238", "#FF8F00",
    "#C21807", "#233B6E", "#2E7D32", "#4B5563"
  )
)

sc_palette <- function(levels, colors = NULL) {
  if (is.null(colors)) colors <- if (length(levels) <= length(sc_palettes$npg)) "npg" else "hue"
  if (length(colors) == 1L && identical(colors, "hue")) colors <- scales::hue_pal()(length(levels))
  if (length(colors) == 1L && is.null(names(colors)) && colors %in% names(sc_palettes)) colors <- sc_palettes[[colors]]
  if (!is.null(names(colors))) {
    if (!all(levels %in% names(colors))) sc_input("Named colors must cover all displayed levels.")
    return(colors[levels])
  }
  if (length(colors) < length(levels)) sc_input("Provide a color for each displayed level.")
  stats::setNames(colors[seq_along(levels)], levels)
}

sc_font <- function(preferred = "Arial") {
  if (identical(preferred, "sans")) return(preferred)
  if (requireNamespace("systemfonts", quietly = TRUE) &&
      preferred %in% systemfonts::system_fonts()$family && capabilities("cairo")) return(preferred)
  "sans"
}

theme_sc_minimal <- function(base_size = 12, family = sc_font()) {
  ggplot2::theme_minimal(base_size = base_size, base_family = family) +
    ggplot2::theme(panel.grid = ggplot2::element_blank(),
                   panel.border = ggplot2::element_rect(colour = "black", fill = NA, linewidth = 1),
                   axis.text = ggplot2::element_text(color = "black"),
                   axis.ticks = ggplot2::element_line(color = "black", linewidth = 0.5),
                   strip.text = ggplot2::element_text(face = "bold"))
}

save_sc_plot <- function(plot, prefix, width = 8, height = 6, dpi = 300, formats = c("pdf", "png")) {
  formats <- match.arg(formats, c("pdf", "png"), several.ok = TRUE)
  paths <- paste0(prefix, ".", formats)
  dir.create(dirname(prefix), recursive = TRUE, showWarnings = FALSE)
  for (i in seq_along(formats)) {
    device <- if (formats[i] == "pdf" && capabilities("cairo")) grDevices::cairo_pdf else formats[i]
    if (formats[i] == "png" && capabilities("cairo")) {
      device <- function(filename, width, height, bg, ...) {
        grDevices::png(filename, width, height, units = "in", res = dpi, bg = bg, type = "cairo", ...)
      }
    }
    ggplot2::ggsave(paths[i], plot, device = device, width = width, height = height, dpi = dpi, bg = "white")
  }
  invisible(stats::setNames(paths, formats))
}


sc_top <- function(table, order = seq_len(nrow(table)), limit = 20L) {
  if (!is.null(limit) && (length(limit) != 1L || !is.finite(limit) || limit < 0 ||
                          limit != floor(limit))) sc_input("limit must be a nonnegative integer or NULL.")
  if (!is.null(limit)) order <- utils::head(order, limit)
  table[order, , drop = FALSE]
}


sc_scalar <- function(x) is.character(x) && length(x) == 1L && !is.na(x) && nzchar(x)

sc_strings <- function(x) is.character(x) && !anyNA(x) && all(nzchar(x)) && !anyDuplicated(x)

sc_select_cells <- function(md, filters) {
  keep <- rep(TRUE, nrow(md))
  if (is.null(filters)) return(keep)
  if (!is.list(filters) || is.null(names(filters)) || anyDuplicated(names(filters)) ||
      !all(names(filters) %in% names(md))) sc_input("Invalid filters.")
  for (name in names(filters)) {
    values <- filters[[name]]
    if (!is.atomic(values) || !length(values) || anyNA(values)) {
      sc_input("Filter values must be nonempty and nonmissing.")
    }
    keep <- keep & !is.na(md[[name]]) & as.character(md[[name]]) %in% as.character(values)
  }
  keep
}

sc_groups <- function(md, columns) {
  if (!length(columns)) return(list(all = seq_len(nrow(md))))
  if (!sc_strings(columns) || !all(columns %in% names(md))) sc_input("Invalid group_by.")
  groups <- md[, columns, drop = FALSE]
  if (anyNA(groups)) sc_input("Missing grouping values; filter or resolve explicitly.")
  keys <- do.call(paste, c(lapply(groups, function(x) match(x, unique(x))), sep = ":"))
  split(seq_len(nrow(md)), keys)
}


sc_check_matrix_ids <- function(x) {
  if (!(is.matrix(x) || inherits(x, "Matrix")) || !all(dim(x) > 0L) ||
      !sc_strings(rownames(x)) || !sc_strings(colnames(x))) {
    sc_input("Use a nonempty matrix with unique row and column identifiers.")
  }
}

sc_gene_sets <- function(sets) {
  if (!is.list(sets) || !length(sets) || !sc_strings(names(sets)) || !length(names(sets))) {
    sc_input("Use a named list of gene sets with unique names.")
  }
  lapply(sets, function(ids) {
    if (!is.character(ids) || !length(ids) || anyNA(ids) || any(!nzchar(ids))) {
      sc_input("Each gene set needs nonempty character identifiers.")
    }
    unique(ids)
  })
}

sc_with_seed <- function(seed, code) {
  if (length(seed) != 1L || !is.numeric(seed) || !is.finite(seed) || seed != floor(seed) ||
      abs(seed) > .Machine$integer.max) sc_input("Provide an integer RNG seed.")
  state <- get0(".Random.seed", envir = .GlobalEnv, inherits = FALSE)
  on.exit({
    if (is.null(state)) rm(".Random.seed", envir = .GlobalEnv)
    else assign(".Random.seed", state, envir = .GlobalEnv)
  })
  set.seed(seed)
  force(code)
}

sc_query_metadata <- function(ids, metadata = NULL, fields = character()) {
  if (is.null(metadata) && !length(fields)) return(data.frame(row.names = ids))
  if (!is.data.frame(metadata) || !sc_strings(fields) || !all(fields %in% names(metadata)) ||
      !all(ids %in% rownames(metadata))) sc_input("Supply ID-indexed metadata with the requested fields.")
  metadata[ids, fields, drop = FALSE]
}

sc_distribution <- function(x) {
  values <- x[is.finite(x)]
  q <- if (length(values)) stats::quantile(values, c(0, .25, .5, .75, 1), names = FALSE) else rep(NA_real_, 5)
  data.frame(n = length(x), observed = length(values), mean = if (length(values)) mean(values) else NA_real_,
             min = q[1], q25 = q[2], median = q[3], q75 = q[4], max = q[5])
}

sc_profile_summary <- function(values, ids, metadata, group_col, unit_col = NULL, reference = NULL, target = NULL) {
  if ((!is.null(group_col) && !sc_scalar(group_col)) || (!is.null(unit_col) && !sc_scalar(unit_col))) {
    sc_input("Specify one grouping field and one biological-unit field.")
  }
  fields <- unique(c(group_col, unit_col))
  md <- sc_query_metadata(ids, metadata, fields)
  if (is.null(group_col)) md$group <- "all"
  labels <- sc_labels(if (is.null(group_col)) md$group else md[[group_col]], "group")
  observations <- data.frame(id = ids, group = labels, value = values)
  unit <- NULL
  if (!is.null(unit_col)) {
    observations$unit <- sc_labels(md[[unit_col]], "biological unit")
    parts <- sc_groups(observations, c("group", "unit"))
    unit <- do.call(rbind, lapply(parts, function(i) {
      d <- sc_distribution(values[i])
      data.frame(group = labels[i[1]], unit = observations$unit[i[1]], value = d$mean,
                 observations = d$n, observed = d$observed)
    }))
  }
  data <- if (is.null(unit)) observations else unit
  summary <- do.call(rbind, lapply(split(data$value, data$group), sc_distribution))
  summary$group <- rownames(summary)
  rownames(summary) <- NULL
  contrast <- NULL
  if (!is.null(reference) || !is.null(target)) {
    if (is.null(unit) || !sc_scalar(reference) || !sc_scalar(target) ||
        reference == target || !all(c(reference, target) %in% summary$group)) {
      sc_input("For contrasts supply a biological-unit column and two observed groups.")
    }
    a <- summary[match(reference, summary$group), ]
    b <- summary[match(target, summary$group), ]
    contrast <- data.frame(reference = reference, target = target, reference_n = a$observed,
                           target_n = b$observed, difference = b$mean - a$mean)
  }
  list(summary = summary, units = unit, contrast = contrast)
}

inspect_skill_result <- function(result, offset = 0L, limit = 20L, columns = NULL) {
  if (!is.numeric(offset) || length(offset) != 1L || !is.finite(offset) ||
      offset < 0 || offset != floor(offset) ||
      !is.numeric(limit) || length(limit) != 1L || !is.finite(limit) ||
      limit < 1 || limit > 30 || limit != floor(limit)) {
    sc_input("Use a nonnegative integer row offset and a limit from 1 to 30.")
  }
  if (is.list(result) && !is.data.frame(result) && is.data.frame(result[["table"]])) {
    result <- result[["table"]]
  }
  if (is.atomic(result) && is.null(dim(result))) {
    result <- data.frame(id = if (is.null(names(result))) seq_along(result) else names(result),
                         value = unname(result), stringsAsFactors = FALSE)
  }
  if (!is.data.frame(result) && !is.matrix(result) && !inherits(result, "Matrix")) {
    sc_input("Select a table, matrix, named vector or a result with a table field.")
  }
  labels <- colnames(result)
  if (is.null(columns)) {
    selected <- seq_len(min(ncol(result), 15L))
  } else {
    if (!sc_strings(columns) || anyDuplicated(labels) || !all(columns %in% labels) || length(columns) > 15L) {
      sc_input("Select up to 15 existing, unique column names.")
    }
    selected <- match(columns, labels)
  }
  rows <- if (offset < nrow(result)) seq.int(offset + 1, min(offset + limit, nrow(result))) else integer()
  table <- result[rows, selected, drop = FALSE]
  if (inherits(table, "Matrix")) table <- as.matrix(table)
  for (name in names(table)) {
    if (is.list(table[[name]])) {
      table[[name]] <- vapply(table[[name]], function(x) {
        if (!is.atomic(x)) return("[nested object]")
        paste0(paste(utils::head(x, 5L), collapse = ", "), if (length(x) > 5L) " …")
      }, character(1))
    }
  }
  list(status = if (length(rows)) "ok" else "end_of_output", table = table,
       summary = list(total_rows = nrow(result), total_columns = ncol(result), offset = offset,
                      next_offset = if (offset + length(rows) < nrow(result)) offset + length(rows) else NULL))
}
