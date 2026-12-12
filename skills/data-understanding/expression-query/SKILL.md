---
name: expression-query
description: "Explore selected genes across cells or metadata groups in a named Seurat assay and layer. Report mean expression, the fraction above zero and layer coverage. Requires a dense R matrix or dgCMatrix and accepts up to 200 genes per query."
---

# Expression query

## Interface at a glance

`query_sc_expression(obj, q)` returns a list. `expression_query_rows()` returns a data frame with requested grouping columns followed by `gene`, `n_cells`, `mean_value`, `fraction_positive`. Fraction positive means strictly above zero on the named layer.

[Inputs, return fields and result states](references/interfaces.md).

Use `execute_r` in the current persistent R session and preserve the loaded `obj` and `design` bindings. Choose a bounded set of features, a cell selection and a grouping that answer the current question. Use the declared design to resolve roles such as experimental unit and group, and verify any mapped columns in `obj[[]]` before using them.

## Choose the data and summarize

- Inspect `SeuratObject::Assays(obj)` and `SeuratObject::Layers(obj[[assay]])`. Choose an exact assay and layer based on the required expression representation. Preserve split layers and verify provenance before interpreting values as raw counts.
- Select cells from `obj[[]]` using verified fields and values. Combine filters with AND across fields and OR within a field. Exclude missing filter values and record exclusions. All cells are eligible without filters. Resolve missing grouping values explicitly. Use a pooled summary when grouping is unnecessary.
- Match exact feature identifiers and cell IDs to the layer. Report absent features and how many selected cells the layer lacks. Summarize the intersection and report an empty intersection as unavailable.

Call the existing helper with the verified assay and layer names, exact feature IDs, and optional metadata filters and grouping columns.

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
rows <- expression_query_rows(expr)
rows[, c("condition", "gene", "n_cells", "mean_value", "fraction_positive")]
save_sc_plot(plot_expression_query(expr, "condition"), "expression_summary")
```

`$tables$expression_summary` contains `gene`, `n_cells`, `mean_value` and
`fraction_positive` per group. Values use the exact requested layer. `partial`
marks requested genes or cells absent from that layer, with omissions counted
in the result. Positive fraction is not necessarily the raw detection rate.
