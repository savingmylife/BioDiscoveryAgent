# Installed in the existing session. Observations are local to the execution that prints them.
local({
  label_limit <- 16L
  key_limit <- 1000000L
  byte_limit <- 6144L

  labels <- function(x) {
    list(count = length(x), shown = I(unname(substr(head(x, label_limit), 1L, 64L))),
         truncated = length(x) > label_limit || any(nchar(head(x, label_limit)) > 64L))
  }

  key_stats <- function(x) {
    if (is.null(x)) return(list(present = FALSE, length = 0L, missing = 0L, duplicates = 0L))
    if (length(x) > key_limit) {
      return(list(present = TRUE, length = length(x), status = "over_key_limit"))
    }
    missing <- is.na(x) | (is.character(x) & x == "")
    list(present = TRUE, length = length(x), missing = sum(missing),
         duplicates = sum(duplicated(x[!missing])))
  }

  emit <- function(result) {
    result$observed_at_utc <- format(Sys.time(), "%Y-%m-%dT%H:%M:%OS6Z", tz = "UTC")
    result$validity <- "Snapshot of this execution. Recheck the binding after later R code."
    encoded <- jsonlite::toJSON(result, auto_unbox = TRUE, null = "null", na = "null", digits = NA)
    if (nchar(encoded, type = "bytes") > byte_limit) {
      result$columns <- NULL
      result$container <- NULL
      result$omitted <- "Column and container details exceeded the output limit."
      encoded <- jsonlite::toJSON(result, auto_unbox = TRUE, null = "null", na = "null", digits = NA)
    }
    cat(encoded, "\n", sep = "")
    invisible(result)
  }

  column_schema <- function(x) {
    selected <- seq_len(min(length(x), label_limit))
    list(count = length(x), truncated = length(x) > label_limit,
         shown = lapply(selected, function(i) {
           col <- x[[i]]
           list(name = substr(names(x)[[i]], 1L, 64L), class = labels(class(col))$shown,
                typeof = typeof(col),
                factor_levels = if (is.factor(col)) nlevels(col) else NULL)
         }))
  }

  inspect <- function(binding) {
    if (!is.character(binding) || length(binding) != 1L || is.na(binding) || !nzchar(binding)) {
      return(emit(list(status = "invalid_binding_name", expected = "One nonempty binding name.")))
    }
    result <- list(binding = substr(binding, 1L, 64L),
                   exists = exists(binding, envir = .GlobalEnv, inherits = FALSE))
    if (!result$exists) {
      result$status <- "missing_binding"
      return(emit(result))
    }
    if (bindingIsActive(binding, .GlobalEnv)) {
      result$status <- "active_binding_not_evaluated"
      return(emit(result))
    }
    x <- get(binding, envir = .GlobalEnv, inherits = FALSE)
    result$class <- labels(class(x))$shown
    result$typeof <- typeof(x)
    sparse <- inherits(x, "sparseMatrix")
    seurat <- inherits(x, "Seurat")
    assay <- inherits(x, c("Assay5", "Assay"))
    experiment <- inherits(x, "SummarizedExperiment")
    ordinary <- is.null(x) || is.atomic(x) || is.data.frame(x) ||
      (is.list(x) && !is.object(x)) || inherits(x, "Matrix")
    if (!(ordinary || seurat || assay || experiment)) {
      result$status <- "unsupported_structure"
      return(emit(result))
    }
    result$status <- "ok"
    result$length <- length(x)
    dimensions <- dim(x)
    result$dim <- head(dimensions, 8L)
    if (length(dimensions) > 8L) result$dim_truncated <- TRUE
    result$names <- key_stats(names(x))
    result$rownames <- key_stats(rownames(x))
    result$colnames <- key_stats(colnames(x))
    result$sparse <- if (seurat || assay || experiment) NULL else sparse
    if (is.factor(x)) result$factor_levels <- nlevels(x)
    if (is.data.frame(x)) result$columns <- column_schema(x)
    if (seurat || assay) {
      result$container <- tryCatch({
        if (seurat) {
          default <- SeuratObject::DefaultAssay(x)
          list(assays = labels(SeuratObject::Assays(x)), default_assay = substr(default, 1L, 64L),
               default_assay_layers = labels(SeuratObject::Layers(x[[default]])))
        } else {
          list(layers = labels(SeuratObject::Layers(x)))
        }
      }, error = function(e) list(status = "container_accessors_unavailable"))
    }
    if (experiment) {
      result$container <- tryCatch({
        info <- list(assays = labels(SummarizedExperiment::assayNames(x)))
        if (inherits(x, "SingleCellExperiment")) {
          info$reduced_dimensions <- labels(SingleCellExperiment::reducedDimNames(x))
          info$alternative_experiments <- labels(SingleCellExperiment::altExpNames(x))
        }
        info
      }, error = function(e) list(status = "container_accessors_unavailable"))
    }
    emit(result)
  }

  key_kind <- function(x) {
    if (is.factor(x)) return("text")
    if (is.object(x) || !is.null(dim(x))) return("unsupported")
    if (is.character(x)) return("text")
    if (is.integer(x) || is.double(x)) return("number")
    if (is.logical(x)) return("logical")
    "unsupported"
  }

  check_keys <- function(left, right) {
    kinds <- c(key_kind(left), key_kind(right))
    result <- list(left = list(length = length(left)), right = list(length = length(right)))
    if ("unsupported" %in% kinds || kinds[[1L]] != kinds[[2L]]) {
      result$status <- "unsupported_or_incompatible_key_types"
      return(emit(result))
    }
    if (max(length(left), length(right)) > key_limit) {
      result$status <- "over_key_limit"
      return(emit(result))
    }
    if (is.factor(left)) left <- as.character(left)
    if (is.factor(right)) right <- as.character(right)
    result$left <- key_stats(left)
    result$right <- key_stats(right)
    a <- left[!is.na(left) & !(is.character(left) & left == "")]
    b <- right[!is.na(right) & !(is.character(right) & right == "")]
    in_b <- a %in% b
    in_a <- b %in% a
    result$left$matched <- sum(in_b)
    result$right$matched <- sum(in_a)
    result$left$match_fraction <- if (length(left)) sum(in_b) / length(left) else NULL
    result$right$match_fraction <- if (length(right)) sum(in_a) / length(right) else NULL
    result$set_equal <- all(in_b) && all(in_a)
    complete <- result$left$missing == 0L && result$right$missing == 0L
    result$order_equal <- complete && length(a) == length(b) && all(a == b)
    a_repeated <- anyDuplicated(a[in_b]) > 0L
    b_repeated <- anyDuplicated(b[in_a]) > 0L
    result$relationship <- if (!any(in_b)) "no_overlap" else if (a_repeated && b_repeated) {
      "duplicates_on_both_sides"
    } else if (a_repeated) "many_to_one" else if (b_repeated) "one_to_many" else "one_to_one"
    result$safe_one_to_one_alignment <- length(a) > 0L && result$set_equal && complete &&
      result$left$duplicates == 0L && result$right$duplicates == 0L
    result$status <- "ok"
    emit(result)
  }

  assign("bda_inspect", inspect, envir = .GlobalEnv)
  assign("bda_check_keys", check_keys, envir = .GlobalEnv)
})
