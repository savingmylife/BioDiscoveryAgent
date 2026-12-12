# metadata-query interfaces

`query_sc_metadata(obj, q)` requires a Seurat object and a query list. Optional `filters` maps verified metadata fields to accepted values, combined with AND across fields. `group_by` is a character vector of metadata columns, and `numeric_columns` names numeric fields to summarize. Without grouping, the selected cells form one group. Filter or resolve missing group labels before summarizing.

The list has `status`, `query`, `n_selected` and `n_groups` counts, a `preview` data frame (up to 30 group rows), named `tables`, artifact filenames and warnings. `metadata_query_rows(result, table = "group_summary", limit = 20L)` returns the selected data frame directly. Set `limit = NULL` to retrieve all rows.

| Table | Columns after the requested grouping columns |
| --- | --- |
| `group_summary` | Integer `n_cells`, numeric `fraction_selected` relative to all selected cells. |
| `numeric_summary` | Character `column`, integer `n_finite`, `n_missing`, `n_infinite`, numeric `mean`, `median`, `sd` over finite values. Means and medians are missing without finite values, SD needs two. |

`success` reports a descriptive query. Empty selection and invalid arguments raise errors. The CLI writes errors as `failed`. Absent group combinations have no row. `plot_metadata_counts(result, column)` returns a ggplot and requires one row per distinct plotted category.
