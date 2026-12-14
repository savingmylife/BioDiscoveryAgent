---
name: expression-query
description: "Explore selected genes across cells or metadata groups in a named Seurat assay and layer. Report mean expression, the fraction above zero and layer coverage. Requires a dense R matrix or dgCMatrix and accepts up to 200 genes per query."
---

# Expression query

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

`query_sc_expression(obj, q)` returns a list. `expression_query_rows()` returns a data frame with requested grouping columns followed by `gene`, `n_cells`, `mean_value`, `fraction_positive`. Fraction positive means strictly above zero on the named layer.

[Inputs, return fields and result states](references/interfaces.md).

## Choose the data and summarize

- Inspect `SeuratObject::Assays(obj)` and `SeuratObject::Layers(obj[[assay]])`. Choose an exact assay and layer based on the required expression representation. Preserve split layers and verify provenance before interpreting values as raw counts.
- Select cells from `obj[[]]` using verified fields and values. Combine filters with AND across fields and OR within a field. Exclude missing filter values and record exclusions. All cells are eligible without filters. Resolve missing grouping values explicitly. Use a pooled summary when grouping is unnecessary.
- Match exact feature identifiers and cell IDs to the layer. Report absent features and how many selected cells the layer lacks. Summarize the intersection and report an empty intersection as unavailable.

Call the existing helper with the verified assay and layer names, exact feature IDs, and optional metadata filters and grouping columns.

## Interpret results

- The mean uses the stored expression scale. The positive fraction counts values strictly greater than zero. Interpret it as a detection rate only if the layer representation supports that interpretation. Preserve sparse storage, report unsupported backends or invalid values, and verify the coverage and group denominators.
- These summaries describe the selected cells. They establish neither differential expression nor independent biological verification. Statistical comparisons require a method that respects experimental units and confirmed pairing or independence.
- Inspect the current execution status and relevant results before reasoning. A failed cell may leave earlier bindings in the session. Verify that any result or artifact belongs to the current query before using it.
