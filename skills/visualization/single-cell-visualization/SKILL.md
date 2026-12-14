---
name: single-cell-visualization
description: "Redraw existing Seurat embeddings and grouped expression dot plots from reusable plot data. Dot plots use a normalized assay layer and show expression level and detection fraction. Export PDF and PNG with Arial when available."
---

# Single-cell visualization

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

`reduction_plot_data()` and `dotplot_data()` each return a list containing a data frame at `$table`. The plots take the whole list. `embedding_overview()` returns a data frame with `group` and `Freq`.

[Inputs, return fields and result states](references/interfaces.md).

Use an existing Seurat reduction and annotation, or a normalized assay plus exact features. Keep the derived plot data alongside the figure.

[method notes](references/method.md)

The calculation helpers return data, while rendering helpers return ggplot objects. Use the same inputs for the boxed Scanpy-style or floating-axis Seurat-style embedding. PDF and PNG share the theme. Arial is preferred when available locally with Cairo; otherwise the helper uses system sans.

Use `embedding_overview(embedding)` to count cells in each recorded plot group
from a `reduction_plot_data()` result, including missing labels. The backing
`embedding$table` holds each cell ID and two coordinates. Reuse the table
and model result when redrawing rather than recalculating the embedding.

`inspect_skill_result(result, offset = 0L, limit = 20L, columns = NULL)`
pages an existing table, matrix, vector or result with a table field. It
preserves row order, limits columns and summarizes list cells. Select a
specific field through the structured object reference. Use the returned
`next_offset` for subsequent pages.
