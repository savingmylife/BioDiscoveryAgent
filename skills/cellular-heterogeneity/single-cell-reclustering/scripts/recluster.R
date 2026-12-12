# Separate embedding/graph construction from filtering and normalization.
cluster_sc_object <- function(object, assay = SeuratObject::DefaultAssay(object), n_pcs = 20L,
                              dims = seq_len(n_pcs), resolution = 0.2, batch_col = NULL,
                              harmony_args = list(), k = 20L, umap_neighbors = 30L,
                              approx = TRUE, umap_init = "spectral", verbose = FALSE) {
  md <- sc_meta(object, batch_col)
  if (!assay %in% names(object@assays)) sc_input(paste("Missing assay:", assay))
  available <- intersect(SeuratObject::VariableFeatures(object[[assay]]),
                         rownames(sc_matrix(object, assay, "scale.data")))
  if (!length(dims) || anyNA(dims) || any(dims != as.integer(dims)) || min(dims) < 1L ||
      max(dims) > n_pcs || n_pcs >= min(length(available), nrow(md))) {
    sc_input("Choose valid PCA dimensions below both retained cells and scaled variable features.")
  }
  if (min(k, umap_neighbors) < 2L || max(k, umap_neighbors) >= nrow(md)) {
    sc_input("Neighbor counts must be at least two and smaller than the number of cells.")
  }
  if (!is.null(batch_col)) {
    if (length(unique(sc_labels(md[[batch_col]], batch_col))) < 2L) sc_input("Harmony requires at least two represented batches.")
    sc_require("harmony")
  }
  object <- Seurat::RunPCA(object, assay = assay, features = available, npcs = n_pcs,
                          approx = approx, verbose = verbose)
  reduction <- "pca"
  if (!is.null(batch_col)) {
    object <- do.call(harmony::RunHarmony, c(list(object = object, group.by.vars = batch_col,
                                                  reduction.save = "harmony", verbose = verbose), harmony_args))
    reduction <- "harmony"
  }
  object <- Seurat::FindNeighbors(object, reduction = reduction, dims = dims, k.param = k, verbose = verbose)
  object <- Seurat::FindClusters(object, resolution = resolution, verbose = verbose)
  Seurat::RunUMAP(object, reduction = reduction, dims = dims, n.neighbors = umap_neighbors, uwot.init = umap_init,
                  reduction.name = if (reduction == "pca") "umap" else "umap.harmony", verbose = verbose)
}

recluster_seurat_subset <- function(seurat_obj, cell_names, cell_type_col, assay = "RNA",
                                    use_sctransform = FALSE, nfeatures = 2000L, ..., verbose = FALSE) {
  md <- sc_meta(seurat_obj, cell_type_col)
  groups <- as.character(md[[cell_type_col]])
  if (!length(cell_names) || anyNA(cell_names) || !all(cell_names %in% groups)) {
    sc_input("Every requested cell type must be present in the annotation.")
  }
  selected <- rownames(md)[groups %in% cell_names]
  obj <- sc_layer_object(seurat_obj[, selected], assay, "counts")
  SeuratObject::DefaultAssay(obj) <- assay
  if (use_sctransform) {
    obj <- Seurat::SCTransform(obj, assay = assay, variable.features.n = nfeatures, verbose = verbose)
    assay <- "SCT"
  } else {
    obj <- Seurat::NormalizeData(obj, verbose = verbose)
    obj <- Seurat::FindVariableFeatures(obj, nfeatures = nfeatures, verbose = verbose)
    obj <- Seurat::ScaleData(obj, features = SeuratObject::VariableFeatures(obj), verbose = verbose)
  }
  cluster_sc_object(obj, assay = assay, ..., verbose = verbose)
}


recluster_overview <- function(object, group_col = NULL) {
  cluster <- SeuratObject::Idents(object)
  if (is.null(group_col)) return(as.data.frame(table(cluster)))
  md <- sc_meta(object, group_col, names(cluster))
  as.data.frame(table(cluster, group = md[[group_col]], useNA = "ifany"))
}


plot_recluster_counts <- function(object, family = sc_font()) {
  tab <- recluster_overview(object)
  ggplot2::ggplot(tab, ggplot2::aes(cluster,Freq)) + ggplot2::geom_col() +
    ggplot2::labs(x = "Cluster", y = "Cells") + theme_sc_minimal(family = family)
}
