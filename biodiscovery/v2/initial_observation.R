# Inspect structural metadata in the existing session. Never materialize expression or cell records.
local({
    assay_names <- SeuratObject::Assays(obj)
    reductions <- SeuratObject::Reductions(obj)
    fields <- colnames(obj[[]])
    snapshot <- list(
        object_name = "obj", object_class = as.list(class(obj)),
        design_name = "design", design_roles = as.list(names(design)),
        object_api = list(package = "SeuratObject", version = as.character(packageVersion("SeuratObject")),
                          Seurat_installed = length(find.package("Seurat", quiet = TRUE)) > 0L),
        dimensions = list(features = nrow(obj), cells = ncol(obj)),
        default_assay = SeuratObject::DefaultAssay(obj),
        assays = lapply(as.list(assay_names), function(a) list(
            name = a, features = nrow(obj[[a]]), cells = ncol(obj[[a]]),
            layers = as.list(SeuratObject::Layers(obj[[a]], search = NA)))),
        metadata_field_count = length(fields), metadata_fields = as.list(head(fields, 256L)),
        reductions = lapply(as.list(reductions), function(r) list(
            name = r, dimensions = as.list(unname(dim(SeuratObject::Embeddings(obj[[r]]))))))
    )
    cat(jsonlite::toJSON(snapshot, auto_unbox = TRUE, null = "null"))
})
