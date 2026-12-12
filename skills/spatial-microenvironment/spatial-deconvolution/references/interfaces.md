# spatial-deconvolution interfaces

`run_rctd_deconvolution(spatial, reference, cell_type_col, spatial_assay = "Spatial", reference_assay = "RNA", image = NULL, coordinates = NULL, max_cores = 1L)` needs a spatial Seurat object and annotated reference Seurat object, both with raw counts (gene × spot or gene × cell). Reference types need at least two labels. Supply barcode-indexed coordinate columns `x` and `y` (or `imagecol`, `imagerow`) or select a stored spatial image. For a named list of slices, use images already in each slice or call each slice separately with its own coordinates.

`rctd_inputs()` returns a list with `reference_counts`, named factor `reference_types`, named numeric `reference_umi`, `spatial_counts`, a data frame `coordinates` with numeric `x`, `y`, and `spatial_umi`. Counts retain their input orientation. `rctd_align_weights(weights, barcodes)` returns `metadata` (numeric weight columns plus character `RCTD_first_type`) and `cell_type_columns` (named character mapping from model labels to metadata columns).

A successful run has `status = "ok"`, native `model`, numeric sparse matrix `weights` (spot × type with fitted barcodes as row names), the aligned coordinates, `cell_type_columns` and a spatial Seurat `object` with appended metadata. `no_fitted_spots` has the native model and no weight output. List mode records slice-level `invalid_input` and `failed` with messages. Single-slice input or engine failures raise errors. The weight output is descriptive.

`rctd_overview(result)` returns one row with `status`, `fitted_rows`, `types`, `spots_in_object`. `rctd_weights(result, cell_type, spots = NULL, limit = 20L)` returns character `spot`, `cell_type` and numeric `weight` from aligned metadata. Unfitted barcodes have `NA`. `plot_rctd_coordinates()` uses the coordinate table. `plot_rctd_abundance()` uses a Seurat spatial image.

## Compare spatial abundance distributions

`rctd_spatial_summary(result, cell_type, metadata = NULL, region_col = NULL, slice_col = NULL, limit = 20L)` accepts one fitted slice or a named list from the RCTD wrapper. It joins spot metadata by barcode within each slice. Use separately indexed metadata for a multislice list. Each row gives total spots, fitted spots, mean, range and quartiles of the recorded weights. Failed slices remain visible in `status`. The plot summarizes distributions within the recorded slice boundaries. These descriptive weights estimate mixture components. Between-sample testing requires independent experimental units.
