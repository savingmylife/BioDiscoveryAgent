# data-conversion interfaces

`export_seurat_for_scanpy(seurat_obj, output_dir, assay = DefaultAssay(seurat_obj), layer = "counts", export_reductions = TRUE, compress = TRUE, feature_names = NULL, feature_type = "Gene Expression")` needs a Seurat object, a feature × cell layer, and a new output directory. Optional `feature_names` is a character vector aligned to rows or named by feature ID. Compression requires R.utils.

The result list on success has `status = "ok"`, `files` (character paths), character `assay` and `layer`, and integer `dimensions` (features, cells). In order, paths start with the feature × cell Matrix Market file, three-column feature TSV (ID, display name, type), one-column barcode TSV, then metadata CSV and optional reduction CSVs. Metadata and reductions have a `barcode` column. Reduction rows are limited to exported cells present in each embedding.

`seurat_export_overview(result)` returns a data frame with `status`, `assay`, `layer`, `features`, `cells`, `files` (a count). `plot_export_sizes()` returns a ggplot when those files are accessible. Invalid input or writes can raise errors. Significance and testing states do not apply.
