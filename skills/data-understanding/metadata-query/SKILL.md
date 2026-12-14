---
name: metadata-query
description: "Check cell annotations, sample representation and group balance in Seurat. Filter cells by metadata, tabulate counts and proportions across categories, or summarize numeric fields with missingness. Counts and proportions describe the selected cells."
---

# Metadata query

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

`query_sc_metadata(obj, q)` returns a list. Use `metadata_query_rows()` for the data frame directly. `"group_summary"` contains grouping fields, `n_cells`, and `fraction_selected`. Request `"numeric_summary"` only when `numeric_columns` was supplied.

[Inputs, return fields and result states](references/interfaces.md).

## Select cells and summarize

Use AND across filter columns and OR within each column. Exclude missing filter values and document the resulting selection. Omit filters for all cells and an empty grouping vector for a pooled summary. Resolve missing grouping values explicitly and report any exclusions.

Group labels and output should be nonidentifying. Keep summaries keyed by individual donors or cells inside R.

## Interpret results

- Counts and fractions use selected cells as the denominator. For within-sample proportions, divide by the selected cell count within each sample. Tabulate observed combinations and treat unreported combinations as unassessed unless dataset coverage supports a zero.
- For numeric fields, verify type, report total and finite observations and missing or non-finite counts, and summarize only finite values. Report unavailable statistics for groups with no finite values.
- Treat the summaries as descriptive. Cells are not independent biological replicates. Differential abundance tests and independent verification require separate evidence and methods.
- Inspect the current execution status, warnings, summaries and relevant artifact rows before interpreting results. Report empty selections or failed summaries explicitly and verify provenance before reusing a saved artifact.
