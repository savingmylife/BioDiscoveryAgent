# Trusted operations over cell metadata. No expression matrix is required.
d <- jsonlite::fromJSON(Sys.getenv("BDA_DESIGN"), simplifyVector = FALSE)
dataset <- Sys.getenv("BDA_DATASET")
if (tolower(tools::file_ext(dataset)) == "h5ad") {
    meta <- read.csv(Sys.getenv("BDA_METADATA"), check.names = FALSE, colClasses = "character",
                     na.strings = "", fileEncoding = "UTF-8")
} else {
    obj <- readRDS(dataset)
    if (inherits(obj, "Seurat")) {
        if (!requireNamespace("SeuratObject", quietly = TRUE)) stop("SeuratObject is required")
        print(packageVersion("SeuratObject"))
        meta <- obj[[]]
    } else if (is.data.frame(obj)) {
        meta <- obj
    } else stop("Expected Seurat or a data.frame of cell metadata")
}
field <- function(key) {
    col <- d[[key]]
    if (is.null(col) || !(col %in% names(meta))) return(NULL)
    v <- meta[[col]]
    if (!(is.character(v) || is.factor(v) || is.numeric(v))) return(NULL)
    as.character(v)
}
inspect_design <- function() {
    unit <- field("unit_field")
    group <- field("group_field")
    batch <- field("batch_field")
    issues <- character()
    complete <- function(x) !is.null(x) && !anyNA(x) && all(nzchar(trimws(x)))
    if (!complete(unit)) issues <- c(issues, "missing_experimental_unit")
    if (!complete(group) || is.null(d$reference) || is.null(d$target) ||
        identical(d$reference, d$target) || !setequal(unique(group), c(d$reference, d$target)))
        issues <- c(issues, "incomplete_binary_contrast")
    if (!identical(d$independent_units, TRUE)) issues <- c(issues, "independence_unconfirmed")
    if (identical(d$paired, TRUE)) issues <- c(issues, "paired_design_unsupported")
    if (length(setdiff(names(d), c("unit_field", "group_field", "batch_field", "reference", "target",
                                   "independent_units", "paired"))))
        issues <- c(issues, "additional_design_information_unassessed")
    if (!complete(batch)) issues <- c(issues, "batch_unknown")
    n_ref <- n_target <- NULL
    if (complete(unit) && complete(group) && !("incomplete_binary_contrast" %in% issues)) {
        pairs <- unique(data.frame(unit, group))
        if (anyDuplicated(pairs$unit)) issues <- c(issues, "unit_in_multiple_groups")
        n_ref <- sum(pairs$group == d$reference)
        n_target <- sum(pairs$group == d$target)
        if (min(n_ref, n_target) < 2) issues <- c(issues, "no_replication")
        if (complete(batch) && !length(intersect(batch[group == d$reference], batch[group == d$target])))
            issues <- c(issues, "group_confounded_with_batch")
    }
    list(cells = nrow(meta), reference_units = n_ref, target_units = n_target,
         limitations = as.list(issues))
}
compare_yield <- function() {
    profile <- inspect_design()
    result <- list(metric = "target minus reference mean captured cells per observed unit",
                   unit = "cells per experimental unit", reference_units = profile$reference_units,
                   target_units = profile$target_units, difference = NULL,
                   limitations = profile$limitations)
    # Replication and batch overlap limit interpretation. They do not erase observed counts.
    if (any(unlist(profile$limitations) %in% c("missing_experimental_unit", "incomplete_binary_contrast",
                                               "unit_in_multiple_groups", "paired_design_unsupported"))) return(result)
    counts <- table(field("unit_field"), field("group_field"))
    means <- vapply(c(d$reference, d$target), function(g) mean(counts[counts[, g] > 0, g]), numeric(1))
    result$reference_mean <- unname(means[1])
    result$target_mean <- unname(means[2])
    result$difference <- result$target_mean - result$reference_mean
    result
}
