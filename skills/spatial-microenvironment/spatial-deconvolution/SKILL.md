---
name: spatial-deconvolution
description: "Estimate cell-type mixtures at spatial RNA spots with full-mode RCTD. Supply spot coordinates, raw spatial counts and an annotated single-cell reference with shared gene identifiers. Query and plot barcode-aligned weights. Requires spacexr with the original Reference and SpatialRNA API."
---

# Spatial deconvolution

## Interface at a glance

For a single slice, the fit list contains `status`, native `model` and fitted `weights` (spot × cell type) when available. `rctd_weights()` returns a data frame with `spot`, `cell_type`, `weight` for one label. For a named list of slices, query each fit by slice name.

`rctd_spatial_summary()` reads fitted weights and coverage by region or slice. `plot_rctd_coordinates()` retains the original spot coordinates for mapping selected types.

[Inputs, return fields and result states](references/interfaces.md).

Use raw nonnegative integer counts, unique feature IDs, and a reference annotated for at least two cell types. Select an image or provide barcode-indexed coordinates when a slice has more than one image.

After `load_skill`, run the example with `execute_r`. The isolated R Kernel mounts the run's Skill scripts at `/skills`. Source the shared helper first, once per R session. The relative default `skills` also works when replaying from the run directory with its snapshot. In reviewed mode, use `read_skill_resource` if the scripts are unavailable locally.

Use [scripts/rctd.R](scripts/rctd.R) and the [method notes](references/method.md).

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "spatial-deconvolution/scripts/rctd.R"))

fit <- run_rctd_deconvolution(spatial_obj, obj, cell_type_col = "celltype",
                               spatial_assay = "Spatial", reference_assay = "RNA",
                               coordinates = spot_coordinates)
if (fit$status == "ok") {
  p <- plot_rctd_coordinates(fit, cell_type = names(fit$cell_type_columns)[1])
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
  print(weights[, c("spot", "cell_type", "weight")])
  save_sc_plot(plot_rctd_coordinates(fit, label), "rctd_weights")
}
```

`rctd_weights()` returns `spot`, `cell_type` and the fitted raw `weight` as
recorded by spacexr. `NA` identifies spots without a weight for the requested
type. `limit = NULL` returns every matching spot. Coordinate plots use the recorded X/Y position. Image-based plots use
`plot_rctd_abundance()` and require a spatial image.

To keep the model beyond the R session, use `saveRDS(fit, "fit.rds")` and
include `fit.rds` in the same `execute_r` call's `files` list.

## Compare spatial abundance distributions

```r
groups <- rctd_spatial_summary(rctd, selected_type, metadata = spot_metadata, region_col = region_col)
groups$table
save_sc_plot(plot_rctd_spatial_summary(groups, region_col), "spatial_weights_by_region")
```
