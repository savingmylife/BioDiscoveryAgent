# single-cell-visualization interfaces

- `reduction_plot_data(object, reduction = NULL, group_col)` takes a Seurat cell × dimension embedding and a metadata column. Pass an explicit reduction or the first available of `umap.harmony`, `umap` is used. Return list `table` (one row per cell with character `cell_id`, numeric `x`, `y`, factor `group`), character `axes` (two names), and `reduction` (one name). `embedding_overview(data)` returns a data frame with factor `group` and integer `Freq`.
- `dotplot_data(object, features, assay = "RNA", group_col = NULL, standardize = TRUE)` takes a Seurat feature × cell normalized layer and a character feature vector. The list has logical `standardized` and a data frame `table` with Seurat columns `avg.exp`, `pct.exp`, `features.plot`, `id`, `avg.exp.scaled`. Feature and group factors identify each row. `pct.exp` is percent positive on the normalized layer and the mean columns are numeric Seurat summaries.
- `plot_dimensional_reduction(data, ...)` and `plot_dotplot(data, ...)` use these lists and return ggplots. `save_sc_plot(plot, prefix, width = 8, height = 6, dpi = 300, formats = c("pdf", "png"))` returns written file paths as a character vector.
- The shared `sc_matrix(object, assay = "RNA", layer = "counts")` returns a named feature × cell matrix. Use it to pass expression into matrix-based Skills. `sc_meta(object, fields, cells)` returns a cell × field data frame in the requested cell order.

The helpers are descriptive. Missing reductions, features, or layer coverage raise errors.
