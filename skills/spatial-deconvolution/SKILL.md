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

fit <- run_rctd_deconvolution(spatial_obj, obj, cell_type_col = annotation,
                               spatial_assay = "Spatial", reference_assay = "RNA")
if (fit$status == "ok") {
  p <- plot_rctd_abundance(fit, cell_type = names(fit$cell_type_columns)[1])
  save_sc_plot(p, "rctd-abundance")
}
```

The result retains the model, raw spot-by-type weight matrix, an annotated Seurat object and explicit original-label mapping. A named list of slices can be fitted independently. Missing spots remain NA; no fitted spots are reported separately.
