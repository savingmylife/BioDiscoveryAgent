# Sum feature-by-cell raw counts over explicitly selected metadata groups.
bda_pseudobulk <- function(counts, metadata, group_by, cell_id = NULL) {
  if (!(is.matrix(counts) || inherits(counts, "dMatrix")) ||
      any(dim(counts) == 0L)) {
    stop("counts must be a nonempty numeric feature-by-cell matrix")
  }
  if (!is.data.frame(metadata) || anyDuplicated(names(metadata))) {
    stop("metadata must be a data frame with unique column names")
  }
  metadata <- as.data.frame(metadata)
  if (!is.character(group_by) || !length(group_by) || anyNA(group_by) ||
      anyDuplicated(group_by) || !all(group_by %in% names(metadata))) {
    stop("group_by must name distinct metadata columns")
  }
  if (!is.null(cell_id) && (!is.character(cell_id) || length(cell_id) != 1L ||
                            is.na(cell_id) || !cell_id %in% names(metadata))) {
    stop("cell_id must name one metadata column")
  }
  ids <- if (is.null(cell_id)) rownames(metadata) else metadata[[cell_id]]
  if (is.factor(ids)) ids <- as.character(ids)
  valid_ids <- function(x) {
    is.character(x) && length(x) > 0L && !anyNA(x) &&
      all(nzchar(x)) && !anyDuplicated(x)
  }
  if (!valid_ids(colnames(counts)) || !valid_ids(rownames(counts)) || !valid_ids(ids)) {
    stop("feature IDs and cell IDs on both inputs must be nonempty and unique")
  }
  if (length(ids) != ncol(counts) || !setequal(ids, colnames(counts))) {
    stop("metadata cell IDs must exactly match the count matrix column IDs")
  }
  order <- match(colnames(counts), ids)
  groups <- metadata[order, group_by, drop = FALSE]
  keys <- lapply(groups, function(column) {
    if (!(is.factor(column) || (!is.object(column) &&
          (is.character(column) || is.logical(column) || typeof(column) %in% c("integer", "double")))) ||
        !is.null(dim(column)) || anyNA(column) ||
        ((is.character(column) || is.factor(column)) && any(!nzchar(as.character(column)))) ||
        (is.numeric(column) && any(!is.finite(column)))) {
      stop("grouping columns must contain complete, finite scalar labels")
    }
    match(column, unique(column))
  })
  # Encode tuples using integer indices so separators in labels cannot collide.
  key <- do.call(paste, c(unname(keys), list(sep = ":")))
  first <- !duplicated(key)
  group <- match(key, key[first])
  aggregate_ids <- paste0("PB", seq_len(sum(first)))

  values <- if (inherits(counts, "sparseMatrix")) {
    counts <- methods::as(methods::as(counts, "generalMatrix"), "CsparseMatrix")
    counts@x
  } else counts
  if (!is.numeric(values) || !typeof(values) %in% c("integer", "double") || any(!is.finite(values)) ||
      any(values < 0) || any(values != floor(values))) {
    stop("counts must contain finite nonnegative integer-valued raw counts")
  }
  if (sum(as.double(values)) >= 2^53) {
    stop("count total exceeds the exact integer range")
  }

  membership <- Matrix::sparseMatrix(i = seq_len(ncol(counts)), j = group, x = 1,
                                    dims = c(ncol(counts), length(aggregate_ids)))
  result <- counts %*% membership
  dimnames(result) <- list(rownames(counts), aggregate_ids)
  total_in <- Matrix::rowSums(counts)
  total_out <- Matrix::rowSums(result)
  if (!all(total_in == total_out)) stop("per-feature count conservation failed")

  aggregate_metadata <- groups[first, , drop = FALSE]
  rownames(aggregate_metadata) <- aggregate_ids
  list(counts = result, metadata = aggregate_metadata,
       diagnostics = list(input_cells = ncol(counts), features = nrow(counts),
                          aggregates = length(aggregate_ids),
                          cells_per_aggregate = setNames(tabulate(group), aggregate_ids),
                          metadata_reordered = !identical(order, seq_len(ncol(counts))),
                          total_counts = sum(total_in), counts_conserved = TRUE))
}
