# Summarize the existing session without accessing expression data or emitting metadata values.
local({
    assay_names <- SeuratObject::Assays(obj)
    reductions <- SeuratObject::Reductions(obj)
    metadata <- obj[[]]
    fields <- names(metadata)
    displayed_fields <- head(fields, 256L)
    field_summary <- function(field) {
        values <- metadata[[field]]
        classes <- as.list(class(values))
        missing <- is.na(values)
        if (is.null(dim(values))) {
            unique_count <- length(unique(values[!missing]))
        } else {
            # A matrix or array column stores one slice per cell.
            shape <- c(nrow(metadata), prod(dim(values)[-1L]))
            dim(missing) <- shape
            missing <- rowSums(missing) > 0L
            if (!is.data.frame(values)) dim(values) <- shape
            unique_count <- sum(!duplicated(values[!missing, , drop = FALSE]))
        }
        list(field = field, classes = classes, missing = sum(missing),
             unique_nonmissing = unique_count)
    }

    single_name <- function(value) {
        is.character(value) && length(value) == 1L && !is.na(value) && nzchar(trimws(value))
    }
    read_role <- function(key) {
        field <- design[[key]]
        if (is.null(field)) return(list(summary = list(status = "undeclared")))
        if (!single_name(field)) return(list(summary = list(status = "invalid_mapping")))
        if (!field %in% fields) return(list(summary = list(status = "field_not_found")))
        values <- metadata[[field]]
        if (!is.null(dim(values)) || !(is.factor(values) || is.character(values) ||
                                      is.numeric(values) || is.logical(values))) {
            return(list(summary = list(status = "unsupported_type", field = field)))
        }
        if (is.factor(values)) values <- as.character(values)
        if (is.character(values)) values[!nzchar(trimws(values))] <- NA_character_
        levels <- unique(values[!is.na(values)])
        list(summary = list(status = "available", field = field, missing_cells = sum(is.na(values))),
             ids = match(values, levels), levels = levels)
    }
    role_count <- function(role) {
        if (!is.null(role$ids)) length(role$levels)
    }
    relation <- function(left, right) {
        if (is.null(left$ids) || is.null(right$ids)) return(NULL)
        # Count distinct pairs among cells with both roles observed.
        known <- !is.na(left$ids) & !is.na(right$ids)
        pairs <- unique(data.frame(left = left$ids[known], right = right$ids[known]))
        list(pairs = pairs, cells = sum(known), left_counts = tabulate(pairs$left, role_count(left)),
             right_counts = tabulate(pairs$right, role_count(right)))
    }
    multiple <- function(counts) {
        if (!is.null(counts)) sum(counts > 1L)
    }
    declared_flag <- function(key) {
        if (identical(design[[key]], TRUE) || identical(design[[key]], FALSE)) design[[key]]
    }

    group <- read_role("group_field")
    unit <- read_role("unit_field")
    batch <- read_role("batch_field")
    group_units <- relation(group, unit)
    group_batches <- relation(group, batch)
    unit_batches <- relation(unit, batch)
    shared_batches <- NULL
    if (!is.null(group_batches)) {
        pairs <- group_batches$pairs
        shared <- group_batches$right_counts[pairs$right] > 1L
        shared_batches <- tabulate(pairs$left[shared], role_count(group))
    }
    groups <- list()
    omitted_groups <- NULL
    if (!is.null(group$ids)) {
        contrast <- rep(NA_character_, role_count(group))
        if (single_name(design$reference) && single_name(design$target) && design$reference != design$target) {
            labels <- as.character(group$levels)
            contrast[labels == design$reference] <- "reference"
            contrast[labels == design$target] <- "target"
        }
        cells <- tabulate(group$ids, role_count(group))
        displayed <- head(order(is.na(contrast), -cells), 16L)
        omitted_groups <- role_count(group) - length(displayed)
        groups <- lapply(displayed, function(i) list(
            group_id = i, contrast_role = contrast[i], cells = cells[i],
            observed_units = group_units$left_counts[i], observed_batches = group_batches$left_counts[i],
            batches_shared_with_other_groups = shared_batches[i]))
    }
    # Multiple cells in a unit describe sampling. Independence and pairing are user declarations.
    experimental_design <- list(
        group = group$summary, unit = unit$summary, batch = batch$summary,
        independent_units_declared = declared_flag("independent_units"), paired_declared = declared_flag("paired"),
        observed_groups = role_count(group), omitted_groups = omitted_groups, groups = groups,
        observed_units = role_count(unit),
        units_with_multiple_cells = if (!is.null(unit$ids)) multiple(tabulate(unit$ids, role_count(unit))),
        units_in_multiple_groups = multiple(group_units$right_counts),
        cells_with_group_and_unit = group_units$cells,
        observed_batches = role_count(batch), batches_with_multiple_groups = multiple(group_batches$right_counts),
        units_in_multiple_batches = multiple(unit_batches$left_counts),
        cells_with_group_and_batch = group_batches$cells, cells_with_unit_and_batch = unit_batches$cells
    )

    annotation <- read_role("cell_type_field")
    composition <- list(status = "unknown", annotation = annotation$summary)
    if (length(annotation$levels)) {
        cells <- tabulate(annotation$ids, role_count(annotation))
        displayed <- head(order(cells, decreasing = TRUE), 12L)
        composition$status <- "available"
        composition$observed_types <- role_count(annotation)
        composition$types <- lapply(displayed, function(i) list(type_id = i, cells = cells[i]))
        composition$omitted_types <- role_count(annotation) - length(displayed)
        composition$omitted_cells <- sum(cells) - sum(cells[displayed])
    }
    snapshot <- list(
        object_name = "obj", object_class = as.list(class(obj)),
        design_name = "design", design_roles = as.list(names(design)),
        object_api = list(package = "SeuratObject", version = as.character(packageVersion("SeuratObject")),
                          Seurat_installed = length(find.package("Seurat", quiet = TRUE)) > 0L),
        dimensions = list(features = nrow(obj), cells = ncol(obj)),
        default_assay = SeuratObject::DefaultAssay(obj),
        assays = lapply(as.list(assay_names), function(a) list(
            name = a, features = nrow(obj[[a]]), cells = ncol(obj[[a]]),
            layers = as.list(SeuratObject::Layers(obj[[a]], search = NA)))),
        metadata_field_count = length(fields), metadata_fields = as.list(displayed_fields),
        reductions = lapply(as.list(reductions), function(r) list(
            name = r, dimensions = as.list(unname(dim(SeuratObject::Embeddings(obj[[r]])))))),
        metadata_summary = lapply(displayed_fields, field_summary),
        experimental_design = experimental_design, cell_composition = composition
    )
    cat(jsonlite::toJSON(snapshot, auto_unbox = TRUE, null = "null"))
})
