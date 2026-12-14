---
name: spatial-deconvolution
description: "Estimate cell-type mixtures at spatial RNA spots with full-mode RCTD. Supply spot coordinates, raw spatial counts and an annotated single-cell reference with shared gene identifiers. Query and plot barcode-aligned weights. Requires spacexr with the original Reference and SpatialRNA API."
---

# Spatial deconvolution

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

For a single slice, the fit list contains `status`, native `model` and fitted `weights` (spot × cell type) when available. `rctd_weights()` returns a data frame with `spot`, `cell_type`, `weight` for one label. For a named list of slices, query each fit by slice name.

`rctd_spatial_summary()` reads fitted weights and coverage by region or slice. `plot_rctd_coordinates()` retains the original spot coordinates for mapping selected types.

[Inputs, return fields and result states](references/interfaces.md).

Use raw nonnegative integer counts, unique feature IDs, and a reference annotated for at least two cell types. Select an image or provide barcode-indexed coordinates when a slice has more than one image.

[method notes](references/method.md)

The result retains the model, raw spot-by-type weight matrix, an annotated Seurat object and explicit original-label mapping. A named list of slices can be fitted independently. Missing spots remain NA; no fitted spots are reported separately.

`rctd_weights()` returns `spot`, `cell_type` and the fitted raw `weight` as
recorded by spacexr. `NA` identifies spots without a weight for the requested
type. `limit = NULL` returns every matching spot. Coordinate plots use the recorded X/Y position. Image-based plots use
`plot_rctd_abundance()` and require a spatial image.

Plot saved results with `plot_rctd_spatial_summary()`.
