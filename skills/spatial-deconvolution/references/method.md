# Spatial deconvolution method notes

The implementation uses the original GitHub spacexr Reference/SpatialRNA/create.RCTD API in full mode. The Bioconductor fork's createRctd/runRctd API is not interchangeable. Coordinates and counts are aligned by in-tissue spot IDs. Computed weights and first-type labels preserve barcode and cell-type identity where available. The label marks the largest positive fitted weight and is not a confidence call. Avoid causal interpretation; tissue composition and platform artifacts can bias results when the reference is incomplete or mismatched. Report which reference types and spatial spots were retained. [Original spacexr interface](https://github.com/dmcable/spacexr).

If the spot extents are clipped at the edge of the cropped image, use `plot_rctd_abundance(..., crop = FALSE)` to show the entire image without refitting.
