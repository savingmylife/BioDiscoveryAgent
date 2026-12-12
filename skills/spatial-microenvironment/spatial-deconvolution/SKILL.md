---
name: spatial-deconvolution
description: "Prepare raw spatial spots and annotated Seurat RNA references for full-mode RCTD. Align inferred weights to spatial barcodes and plot them without refitting."
---

# Spatial deconvolution

Use raw nonnegative integer counts, unique feature IDs, and a reference annotated for at least two cell types. Select an image or provide barcode-indexed coordinates when a slice has more than one image.

After `load_skill`, run the example with `execute_r`. The isolated R Kernel mounts the run's Skill scripts at `/skills`. Source the shared helper first, once per R session. The relative default `skills` also works when replaying from the run directory with its snapshot. In reviewed mode, use `read_skill_resource` if the scripts are unavailable locally.

Use [scripts/rctd.R](scripts/rctd.R) and the [method notes](references/method.md).

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "spatial-deconvolution/scripts/rctd.R"))

fit <- run_rctd_deconvolution(spatial_obj, obj, cell_type_col = "celltype",
                               spatial_assay = "Spatial", reference_assay = "RNA")
if (fit$status == "ok") {
  p <- plot_rctd_abundance(fit, cell_type = names(fit$cell_type_columns)[1])
  save_sc_plot(p, "rctd-abundance")
}
```

The result retains the model, raw spot-by-type weight matrix, an annotated Seurat object and explicit original-label mapping. A named list of slices can be fitted independently. Missing spots remain NA; no fitted spots are reported separately.

Query the fitted object from the example without refitting.

```r
rctd_overview(fit)
if (fit$status == "ok") {
  label <- names(fit$cell_type_columns)[1]
  weights <- rctd_weights(fit, label, limit = 10)
  save_sc_plot(plot_rctd_coordinates(fit, label), "rctd_weights")
}
```

`rctd_weights()` returns `spot`, `cell_type` and the fitted raw `weight` as
recorded by spacexr. `NA` identifies spots without a weight for the requested
type. `limit = NULL` returns every matching spot. Coordinate plots use the recorded X/Y position. Image-based plots use
`plot_rctd_abundance()` and require a spatial image.

To keep the model beyond the R session, use `saveRDS(fit, "fit.rds")` and
include `fit.rds` in the same `execute_r` call's `files` list.
