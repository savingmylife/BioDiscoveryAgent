---
name: metadata-query
description: Filter and summarize Seurat cell metadata in the current R session. Use to inspect sample representation, cell composition, cross-tabulations or numeric metadata for a selected set of cells.
---

# Metadata query

Use `execute_r` with the loaded `obj` and `design` in the current persistent R session. Read metadata with `obj[[]]` and preserve the original bindings. Choose filters, grouping and summary methods to suit the research question. Resolve design roles through the user's declarations, such as `design$unit_field` and `design$group_field`, and verify each chosen field against the actual metadata. Report unresolved mappings when they affect the result.

## Select cells and summarize

Use AND across filter columns and OR within each column. Exclude missing filter values and document the resulting selection. Use an empty filter list for all cells and an empty grouping vector for a pooled summary. Resolve missing grouping values explicitly and report any exclusions.

The example uses the declared group field. Supply other verified fields and filter values when the question calls for them. Group labels and output should be nonidentifying. Keep summaries keyed by individual donors or cells inside R.

```r
local({
  md <- obj[[]]
  filters <- list()
  group_fields <- design$group_field
  if (is.null(group_fields)) stop("Group field is unresolved")
  stopifnot(all(c(names(filters), group_fields) %in% names(md)))

  keep <- rep(TRUE, nrow(md))
  for (field in names(filters)) {
    values <- filters[[field]]
    stopifnot(length(values) > 0L, !anyNA(values))
    x <- md[[field]]
    keep <- keep & !is.na(x) & x %in% values
  }

  selected <- md[keep, group_fields, drop = FALSE]
  if (!nrow(selected)) stop("No cells match the filters")
  if (anyNA(selected)) stop("Resolve missing grouping values explicitly")

  if (length(group_fields)) {
    groups <- lapply(selected, function(x) match(x, unique(x)))
    keys <- do.call(paste, c(unname(groups), sep = "|"))
    counts <- as.data.frame(table(keys))
    names(counts) <- c("key", "n_cells")
    labels <- selected[match(as.character(counts$key), keys), , drop = FALSE]
    summary <- cbind(labels, n_cells = counts$n_cells)
  } else {
    summary <- data.frame(n_cells = nrow(selected))
  }
  summary$fraction <- summary$n_cells / nrow(selected)
  rownames(summary) <- NULL
  print(utils::head(summary, 20L))
})
```

## Interpret results

- Counts and fractions use selected cells as the denominator. For within-sample proportions, divide by the selected cell count within each sample. Tabulate observed combinations and treat unreported combinations as unassessed unless dataset coverage supports a zero.
- For numeric fields, verify type, report total and finite observations and missing or non-finite counts, and summarize only finite values. Report unavailable statistics for groups with no finite values.
- Treat the summaries as descriptive. Cells are not independent biological replicates. Differential abundance tests and independent verification require separate evidence and methods.
- Inspect the current execution status, warnings, summaries and relevant artifact rows before interpreting results. Report empty selections or failed summaries explicitly and verify provenance before reusing a saved artifact.

## Optional resources

Use `read_skill_resource` to consult [query_metadata.R](scripts/query_metadata.R) for reusable selection and aggregation logic. Its standalone outputs and failure statuses are described in the [output contract](references/output-schema.md).

## Persistent R session

Source the helpers and implementation in `execute_r`. The examples use a Seurat
object `obj` and existing columns as indicated. Use the exact study labels.

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "metadata-query/scripts/query_metadata.R"))

meta <- query_sc_metadata(obj, list(group_by = "condition", numeric_columns = "nCount_RNA"))
metadata_query_rows(meta, "group_summary")
metadata_query_rows(meta, "numeric_summary")
save_sc_plot(plot_metadata_counts(meta, "condition"), "metadata_counts")
```

`$tables$group_summary` contains cell counts and fractions of all selected
cells. `$tables$numeric_summary` reports finite, missing and infinite values
separately; `NA` for a mean, median or SD indicates insufficient finite values.
These are cell summaries.
