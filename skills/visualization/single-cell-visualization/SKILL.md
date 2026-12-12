---
name: single-cell-visualization
description: "Build and redraw publication-style Seurat embeddings and expression dot plots. Provides shared Seurat layer checks, palette, Arial-aware graphics and PDF/PNG export."
---

# Single-cell visualization

Use an existing Seurat reduction and annotation, or a normalized assay plus exact features. Save the derived plot data independently of the figure. Use the shared helper script for all Skill graphics.

After `load_skill`, run the example with `execute_r`. The isolated R Kernel mounts the run's Skill scripts at `/skills`. Source the shared helper first, once per R session. The relative default `skills` also works when replaying from the run directory with its snapshot. In reviewed mode, use `read_skill_resource` if the scripts are unavailable locally.

Use [scripts/visualization.R](scripts/visualization.R) and the [method notes](references/method.md).

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "single-cell-visualization/scripts/visualization.R"))

embedding <- reduction_plot_data(obj, reduction = "umap", group_col = "celltype")
selected_features <- head(rownames(sc_matrix(obj, "RNA", "data")), 5)
dots <- dotplot_data(obj, features = selected_features, group_col = "celltype")
save_sc_plot(plot_dimensional_reduction(embedding, style = "seurat"), "umap")
save_sc_plot(plot_dotplot(dots), "dotplot")
```

The calculation helpers return data, while rendering helpers return ggplot objects. Use the same inputs for the boxed Scanpy-style or floating-axis Seurat-style embedding. PDF and PNG share the theme. Arial is preferred when available locally with Cairo; otherwise the helper uses system sans.

Use `embedding_overview(embedding)` to count cells in each recorded plot group
from a `reduction_plot_data()` result, including missing labels. The backing
`embedding$table` holds each cell ID and two coordinates. Reuse the table
and model result when redrawing rather than recalculating the embedding.
