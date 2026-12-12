# cell-composition interfaces

`cell_composition(object, group_col, cell_type_col, sample_col = NULL, group_order = NULL, cell_type_order = NULL)` uses a Seurat object and metadata column names. Each metadata row represents a cell. Rows missing a requested annotation are omitted. Optional level vectors must cover observed labels. The list contains `status = "ok"`, character `denominator`, numeric `omitted_cells`, and `table`. No complete annotation rows or invalid parameters raise errors. This is descriptive.

| Query | Data frame columns |
| --- | --- |
| `composition_rows(result, groups = NULL, cell_types = NULL, samples = NULL, sort = "stored", limit = 20L)` | Factor `group` and `cell_type`, character `sample` (all `NA` for group-only results), integer cell `n` and stratum `total`, numeric `relative_freq = n / total`. Each stratum contains a row for each listed cell type, including zero counts. `sort` also accepts `"frequency"` or `"count"`. |
| `composition_overview(result)` | `denominator`, `strata`, `cells`, `cell_types`, `omitted_cells`. |
| `composition_change(result, reference, target)` | `cell_type`, numeric `reference`, `target`, `difference` on the fraction scale. Positive difference favors target. |

`plot_sample_composition()` uses the sample-level list. `plot_cell_type_sankey()` uses the group-level list. Both return ggplot objects.
