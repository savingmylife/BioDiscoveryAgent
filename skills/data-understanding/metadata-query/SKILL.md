---
name: metadata-query
description: "Check cell annotations, sample representation and group balance in Seurat. Filter cells by metadata, tabulate counts and proportions across categories, or summarize numeric fields with missingness. Counts and proportions describe the selected cells."
---

# Metadata query

## Interface at a glance

`query_sc_metadata(obj, q)` returns a list. Use `metadata_query_rows()` for the data frame directly. `"group_summary"` contains grouping fields, `n_cells`, and `fraction_selected`. Request `"numeric_summary"` only when `numeric_columns` was supplied.

[Inputs, return fields and result states](references/interfaces.md).

Use `execute_r` with the loaded `obj` and `design` in the current persistent R session. Read metadata with `obj[[]]` and preserve the original bindings. Choose filters, grouping and summary methods to suit the research question. Resolve design roles through the user's declarations, such as `design$unit_field` and `design$group_field`, and verify each chosen field against the actual metadata. Report unresolved mappings when they affect the result.

## Select cells and summarize

Use AND across filter columns and OR within each column. Exclude missing filter values and document the resulting selection. Omit filters for all cells and an empty grouping vector for a pooled summary. Resolve missing grouping values explicitly and report any exclusions.

The example uses the declared group field. Supply other verified fields and filter values when the question calls for them. Group labels and output should be nonidentifying. Keep summaries keyed by individual donors or cells inside R.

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
group_rows <- metadata_query_rows(meta, "group_summary")
group_rows[, c("condition", "n_cells", "fraction_selected")]
metadata_query_rows(meta, "numeric_summary")
save_sc_plot(plot_metadata_counts(meta, "condition"), "metadata_counts")
```

`$tables$group_summary` contains cell counts and fractions of all selected
cells. `$tables$numeric_summary` reports finite, missing and infinite values
separately; `NA` for a mean, median or SD indicates insufficient finite values.
These are cell summaries.
