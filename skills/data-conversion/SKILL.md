---
name: data-conversion
description: "Export Seurat matrices, barcodes, feature identifiers, metadata and reductions as a Scanpy-readable Matrix Market bundle with optional gzip."
---

# Seurat data conversion

Choose an assay and layer deliberately. Use raw counts for integer-based downstream methods. For multimodal or subset assays verify which barcodes the layer contains. Use a new output directory.

After `load_skill`, run the example with `execute_r`. The isolated R Kernel mounts the run's Skill scripts at `/skills`. Source the shared helper first, once per R session. The relative default `skills` also works when replaying from the run directory with its snapshot. In reviewed mode, use `read_skill_resource` if the scripts are unavailable locally.

Use [scripts/export.R](scripts/export.R) and the [method notes](references/method.md).

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "data-conversion/scripts/export.R"))

files <- export_seurat_for_scanpy(obj, "rna-export", assay = "RNA", layer = "counts",
                                   export_reductions = TRUE, compress = TRUE)
files$files
```

The export contains matrix, three-column features, barcodes, a cell metadata CSV, and optional reduction CSVs. Match metadata and embeddings by barcode. The result records paths, dimensions, assay and layer. Errors stop the export; use only successfully written bundles.
