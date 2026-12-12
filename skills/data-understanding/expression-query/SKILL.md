---
name: expression-query
description: Summarize expression for selected features and cells in an explicit Seurat assay and layer in the current R session. Use for exploratory expression questions that require descriptive statistics.
---

# Expression query

Use `execute_r` in the current persistent R session and preserve the loaded `obj` and `design` bindings. Choose a bounded set of features, a cell selection and a grouping that answer the current question. Use the declared design to resolve roles such as experimental unit and group, and verify any mapped columns in `obj[[]]` before using them.

## Choose the data and summarize

- Inspect `SeuratObject::Assays(obj)` and `SeuratObject::Layers(obj[[assay]])`. Choose an exact assay and layer based on the required expression representation. Preserve split layers and verify provenance before interpreting values as raw counts.
- Select cells from `obj[[]]` using verified fields and values. Combine filters with AND across fields and OR within a field. Exclude missing filter values and record exclusions. All cells are eligible without filters. Resolve missing grouping values explicitly. Use a pooled summary when grouping is unnecessary.
- Match exact feature identifiers and cell IDs to the layer. Report absent features and how many selected cells the layer lacks. Summarize the intersection and report an empty intersection as unavailable.

The example defines a reusable helper in the live session. Call it with the verified assay and layer names, exact feature IDs, and selected cell IDs (or all metadata row names for an unfiltered query). Pass verified grouping columns, for example the value of `design$group_field` after checking the mapping. Inspect authorized cell and donor rows as needed, and page results to fit the model context.

```r
summarize_expression <- function(assay, layer, features, selected_cells,
                                 group_fields = character()) {
  stopifnot(length(assay) == 1L, assay %in% SeuratObject::Assays(obj))
  stopifnot(length(layer) == 1L, layer %in% SeuratObject::Layers(obj[[assay]]))

  m <- SeuratObject::LayerData(obj[[assay]], layer = layer)
  sparse <- inherits(m, "dgCMatrix")
  if (!is.matrix(m) && !sparse) stop("Use a summary supported by this matrix backend")
  md <- obj[[]]
  stopifnot(!is.null(rownames(m)), !is.null(colnames(m)),
            !anyDuplicated(rownames(m)), !anyDuplicated(colnames(m)),
            all(selected_cells %in% rownames(md)), all(group_fields %in% names(md)))

  observed_features <- intersect(features, rownames(m))
  observed_cells <- intersect(selected_cells, colnames(m))
  coverage <- list(
    missing_features = setdiff(features, observed_features),
    cells_outside_layer = length(setdiff(selected_cells, observed_cells))
  )
  if (!length(observed_features) || !length(observed_cells)) {
    return(list(status = "unavailable", coverage = coverage))
  }

  labels <- md[observed_cells, group_fields, drop = FALSE]
  if (anyNA(labels)) stop("Resolve missing grouping values explicitly")
  groups <- list(seq_along(observed_cells))
  if (length(group_fields)) {
    codes <- lapply(labels, function(x) match(x, unique(x)))
    keys <- do.call(paste, c(unname(codes), sep = "|"))
    groups <- split(seq_along(observed_cells), keys)
  }

  rows <- lapply(groups, function(ix) {
    z <- m[observed_features, observed_cells[ix], drop = FALSE]
    if (any(!is.finite(if (sparse) z@x else z))) stop("Non-finite expression values")
    means <- if (sparse) Matrix::rowMeans(z) else rowMeans(z)
    positive <- if (sparse) Matrix::rowSums(z > 0) else rowSums(z > 0)
    result <- data.frame(feature = observed_features, n_cells = length(ix),
                         mean_value = unname(means),
                         fraction_positive = unname(positive) / length(ix))
    cbind(labels[rep(ix[1L], nrow(result)), , drop = FALSE], result)
  })
  summary <- do.call(rbind, rows)
  rownames(summary) <- NULL
  list(status = if (length(coverage$missing_features) || coverage$cells_outside_layer) {
    "partial"
  } else {
    "success"
  }, coverage = coverage, summary = summary)
}

# After resolving the query inputs and checking the declared group field:
# result <- summarize_expression(assay, layer, features, selected_cells,
#                                group_fields = design$group_field)
```

## Interpret results

- The mean uses the stored expression scale. The positive fraction counts values strictly greater than zero. Interpret it as a detection rate only if the layer representation supports that interpretation. Preserve sparse storage, report unsupported backends or invalid values, and verify the coverage and group denominators.
- These summaries describe the selected cells. They establish neither differential expression nor independent biological verification. Statistical comparisons require a method that respects experimental units and confirmed pairing or independence.
- Inspect the current execution status and relevant results before reasoning. A failed cell may leave earlier bindings in the session. Verify that any result or artifact belongs to the current query before using it.

## Optional resources

Use `read_skill_resource` to consult [query_expression.R](scripts/query_expression.R) for reusable layer and aggregation logic. The standalone outputs and failure statuses are described in the [output contract](references/output-schema.md).

## Persistent R session

Source the helpers and implementation in `execute_r`. The examples use a Seurat
object `obj` and existing columns as indicated. Use the exact study labels.

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "expression-query/scripts/query_expression.R"))

genes <- head(rownames(sc_matrix(obj, "RNA", "data")), 5)
expr <- query_sc_expression(obj, list(assay = "RNA", layer = "data", genes = genes,
                                      group_by = "condition"))
expression_query_rows(expr)
save_sc_plot(plot_expression_query(expr, "condition"), "expression_summary")
```

`$tables$expression_summary` contains `gene`, `n_cells`, `mean_value` and
`fraction_positive` per group. Values use the exact requested layer. `partial`
marks requested genes or cells absent from that layer, with omissions counted
in the result. Positive fraction is not necessarily the raw detection rate.
