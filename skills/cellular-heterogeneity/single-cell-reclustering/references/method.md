# Single-cell reclustering method notes

The default subset path uses LogNormalize, variable features and scaling. `use_sctransform = TRUE` uses Seurat SCT. Pass `batch_col` for Harmony and optional `harmony_args` for its version-specific parameters. Check representation by sample and condition first. Correcting a batch that is confounded with the biological contrast can remove the contrast. Inspect cluster size, biological replication, marker coherence and sensitivity to dimension/resolution choices. UMAP distances and clustering are exploratory; they do not establish new cell types.

`approx = FALSE` selects exact PCA. `umap_init` is passed to Seurat's uwot initialization, with `"spectral"` as the default. A poorly converged initialization should be checked before interpreting an embedding.
