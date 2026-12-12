# single-cell-reclustering interfaces

`recluster_seurat_subset(seurat_obj, cell_names, cell_type_col, assay = "RNA", use_sctransform = FALSE, nfeatures = 2000L, ..., verbose = FALSE)` requires a Seurat object with feature × cell counts. `cell_names` is a vector of population labels in `cell_type_col`. Extra arguments go to `cluster_sc_object()`.

`cluster_sc_object(object, ...)` needs scaled variable features in the chosen Seurat assay. It accepts optional `assay`, `n_pcs`, `dims`, `resolution`, `batch_col`, `harmony_args`, `k`, `umap_neighbors`, `approx`, `umap_init`, `verbose`. Harmony requires the harmony package and at least two batches. Cells are columns in assay matrices and rows in reductions.

The returned object is Seurat with new cluster identities and PCA and UMAP reductions. With Harmony it also has Harmony coordinates and `umap.harmony`. No statistical significance state applies. Invalid dimensions, missing populations and computational failures raise errors.

`recluster_overview(object, group_col = NULL)` returns a data frame with factor `cluster`, integer `Freq`, and factor `group` when requested. `plot_recluster_counts()` returns a ggplot. For embedding plots, the visualization Skill reads the returned Seurat object.
