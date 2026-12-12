# expression-query interfaces

`query_sc_expression(obj, q)` uses a Seurat object with a dense or dgCMatrix feature × cell layer. Required list fields are exact `assay` and `layer` strings and `genes` (1–200 unique feature IDs). Optional `filters` is a named list of allowed metadata values and optional `group_by` contains metadata column names with complete selected labels.

The result list has `status`, `query`, the counts `n_selected`, `n_layer_cells`, `n_excluded_layer_cells`, `n_groups`, a list of character `missing_genes`, a `preview` data frame of up to 30 rows, `tables`, artifact filenames and warnings.

`expression_query_rows(result, table = "expression_summary", limit = 20L)` returns the data frame directly. Each row combines one present feature (`gene`, character) with one observed metadata group. Group labels retain the original metadata types. `n_cells` is an integer cell count, `mean_value` is numeric expression on the stored scale, and `fraction_positive` is numeric from zero to one. `limit = NULL` returns all rows. `plot_expression_query(result, group_col)` returns a ggplot when there is one row per plotted group and gene.

`success` means all requested genes and selected cells were present. `partial` means some were absent but the summary is usable. No selected cells on the layer, no matching genes, or invalid input raise errors. The CLI writes errors as `failed`. This query performs descriptive summaries.
