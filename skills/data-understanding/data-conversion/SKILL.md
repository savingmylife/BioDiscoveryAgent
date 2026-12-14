---
name: data-conversion
description: "Export a selected Seurat assay layer for use in Scanpy or other Matrix Market readers. Write the feature-by-cell matrix with aligned feature identifiers, barcodes and metadata, plus optional embedding coordinates. Gzip export requires R.utils."
---

# Seurat data conversion

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

`export_seurat_for_scanpy()` returns a list with `files` (character paths) and `dimensions` (features, cells). Use `seurat_export_overview()` for a one-row data frame. Use the returned paths for downstream import.

[Inputs, return fields and result states](references/interfaces.md).

Choose an assay and layer deliberately. Use raw counts for integer-based downstream methods. For multimodal or subset assays verify which barcodes the layer contains. Use a new output directory.

[method notes](references/method.md)

The export contains matrix, three-column features, barcodes, a cell metadata CSV, and optional reduction CSVs. Match metadata and embeddings by barcode. The result records paths, dimensions, assay and layer. Errors stop the export.

Run `seurat_export_overview(exported)` on the result of
`export_seurat_for_scanpy()` to check the exact assay, layer, feature and cell
counts, and number of written files. `$files` identifies the original export.
The size chart is a diagnostic in bytes. For biological plots, use the source object's existing embedding via
[single-cell-visualization](../../visualization/single-cell-visualization/SKILL.md); conversion
does not generate analytical graphics.
