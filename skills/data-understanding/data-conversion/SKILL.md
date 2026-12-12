---
name: data-conversion
description: "Export a selected Seurat assay layer for use in Scanpy or other Matrix Market readers. Write the feature-by-cell matrix with aligned feature identifiers, barcodes and metadata, plus optional embedding coordinates. Gzip export requires R.utils."
---

# Seurat data conversion

## Interface at a glance

`export_seurat_for_scanpy()` returns a list with `files` (character paths) and `dimensions` (features, cells). Use `seurat_export_overview()` for a one-row data frame. Use the returned paths for downstream import.

[Inputs, return fields and result states](references/interfaces.md).

Choose an assay and layer deliberately. Use raw counts for integer-based downstream methods. For multimodal or subset assays verify which barcodes the layer contains. Use a new output directory.

After `load_skill`, run the example with `execute_r`. The isolated R Kernel mounts the run's Skill scripts at `/skills`. Source the shared helper first, once per R session. The relative default `skills` also works when replaying from the run directory with its snapshot. In reviewed mode, use `read_skill_resource` if the scripts are unavailable locally.

Use [scripts/export.R](scripts/export.R) and the [method notes](references/method.md).

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "data-conversion/scripts/export.R"))

exported <- export_seurat_for_scanpy(obj, "rna-export", assay = "RNA", layer = "counts",
                                   export_reductions = TRUE, compress = TRUE)
seurat_export_overview(exported)
exported$files
save_sc_plot(plot_export_sizes(exported), "export_file_sizes")
```

The export contains matrix, three-column features, barcodes, a cell metadata CSV, and optional reduction CSVs. Match metadata and embeddings by barcode. The result records paths, dimensions, assay and layer. Errors stop the export. In an isolated run, list the three `rna-export/*.gz`
paths explicitly in `execute_r`'s `files` to archive them.

Run `seurat_export_overview(exported)` on the result of
`export_seurat_for_scanpy()` to check the exact assay, layer, feature and cell
counts, and number of written files. `$files` identifies the original export.
The size chart is a diagnostic in bytes. For biological plots, use the source object's existing embedding via
[single-cell-visualization](../../visualization/single-cell-visualization/SKILL.md); conversion
does not generate analytical graphics.
