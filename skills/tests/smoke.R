# Run from the repository root with Rscript --vanilla skills/tests/smoke.R.
suppressPackageStartupMessages(library(Seurat))
files <- c("single-cell-visualization/scripts/common.R",
           "single-cell-preprocessing/scripts/preprocess.R",
           "single-cell-reclustering/scripts/recluster.R", "cell-composition/scripts/composition.R",
           "differential-expression/scripts/differential_expression.R", "functional-enrichment/scripts/enrichment.R",
           "cell-cell-communication/scripts/cellchat.R", "single-cell-visualization/scripts/visualization.R",
           "data-conversion/scripts/export.R", "spatial-deconvolution/scripts/rctd.R")
for (file in files) source(file.path("skills", file))
tmp <- tempfile("bda-skills-")
dir.create(tmp)
repo <- setwd(tmp)

stopifnot(packageVersion("SeuratObject") >= "5.0.0")
set.seed(17)
x <- matrix(rpois(80L * 96L, 5), 80L, 96L,
            dimnames = list(sprintf("GENE%03d", 1:80), sprintf("CELL%03d", 1:96)))
type <- rep(c("Type A", "Type-B"), each = 48)
group <- rep(rep(c("ref", "target"), each = 24), 2)
x[1:7, type == "Type A" & group == "target"] <- x[1:7, type == "Type A" & group == "target"] + 40L
obj <- CreateSeuratObject(Matrix::Matrix(x, sparse = TRUE), assay = "RNA")
obj$type <- type
obj$group <- group
obj$sample <- rep(rep(c("sample1", "sample2", "sample3", "sample4"), each = 12), 2)
split_obj <- obj
split_obj[["RNA"]] <- split(split_obj[["RNA"]], f = split_obj$sample)
joined <- sc_matrix(split_obj)
stopifnot(setequal(colnames(joined), colnames(obj)), all(joined[rownames(x), colnames(x)] == x),
          !("counts" %in% Layers(split_obj[["RNA"]])))
qc <- run_seurat_workflow(split_obj, ncount_rna_min = 0, nfeature_rna_min = 0, percent_mt_max = NULL, nfeatures = 45)
empty <- run_seurat_workflow(obj, ncount_rna_min = 99990, nfeature_rna_min = 0, percent_mt_max = NULL)
stopifnot(qc$status == "ok", nrow(qc$qc) == 96, all(qc$qc$retained), empty$status == "no_cells_after_qc")
mapped <- setNames("MT-ND1", rownames(x)[1])
mapped_qc <- run_seurat_workflow(obj, ncount_rna_min = 0, nfeature_rna_min = 0, nfeatures = 45,
                                 percent_mt_max = 100, feature_symbols = mapped)
stopifnot(all(abs(mapped_qc$qc$percent.mt - 100 * x[1, ] / colSums(x)) < 1e-10),
          all(is.na(qc$qc$percent.mt)))
missing_mt <- tryCatch(run_seurat_workflow(obj), skill_input_error = identity)
stopifnot(inherits(missing_mt, "skill_input_error"))
message("PASS preprocessing standard, QC empty, split Assay5 joins and explicit symbol mapping")
sct <- run_seurat_workflow(obj, method = "SCT", ncount_rna_min = 0, nfeature_rna_min = 0, percent_mt_max = NULL, nfeatures = 35)
stopifnot(sct$status == "ok", "SCT" %in% Assays(sct$object), "counts" %in% Layers(sct$object[["RNA"]]))
message("PASS preprocessing SCT")
set.seed(31)
cycle_counts <- matrix(rpois(300L * 50L, 6), 300L, 50L,
                       dimnames = list(paste0("G", 1:300), paste0("C", 1:50)))
cycle <- run_seurat_workflow(CreateSeuratObject(cycle_counts),
                             ncount_rna_min = 0, nfeature_rna_min = 0, percent_mt_max = NULL, nfeatures = 30,
                             cell_cycle_genes = list(s.genes = c("G1", "G7"), g2m.genes = c("G4", "G9")))
stopifnot(all(c("S.Score", "G2M.Score") %in% names(cycle$object[[]])))
message("PASS preprocessing optional cell-cycle scores")
clustered <- recluster_seurat_subset(split_obj, "Type A", "type", n_pcs = 8L, dims = 1:6,
                                      k = 9L, umap_neighbors = 12L, nfeatures = 45L, approx = FALSE, umap_init = "random")
full <- cluster_sc_object(qc$object, n_pcs = 8L, dims = 1:6, k = 9L, umap_neighbors = 12L, approx = FALSE, umap_init = "random")
stopifnot(ncol(clustered) == 48, all(clustered$type == "Type A"), "umap" %in% Reductions(clustered),
          "seurat_clusters" %in% names(full[[]]))
message("PASS reclustering subset, preprocessing to graph and embedding")
composition <- cell_composition(obj, "group", "type", group_order = c("target", "ref"))
samples <- cell_composition(obj, "group", "type", sample_col = "sample")
stopifnot(length(unique(samples$table$sample)) == 4L,
          sum(samples$table$n) == 96L, all(tapply(composition$table$relative_freq, composition$table$group, sum) == 1))
plot <- plot_cell_type_sankey(composition)
stopifnot(inherits(plot, "ggplot"),
          all(file.info(save_sc_plot(plot, file.path(tmp, "composition"), width = 5, height = 4))$size > 100))
message("PASS composition group and sample denominators, alluvial")
de <- run_pairwise_de_by_celltype(qc$object, "group", "target", "ref", cell_type_col = "type", min_pct = 0)
negative <- run_pairwise_de_by_celltype(qc$object, "group", "target", "ref", padj_threshold = 1e-300)
invalid <- run_pairwise_de_by_celltype(qc$object, "group", "target", "ref", min_cells = 100)
markers <- run_pairwise_de_by_celltype(qc$object, "type", "Type A", mode = "cluster_markers", min_pct = 0)
positive <- de$results[["Type A"]]$significant
stopifnot("GENE001" %in% positive$gene, positive$avg_log2FC[match("GENE001", positive$gene)] > 0,
          negative$results$all_cells$status == "no_significant_results",
          invalid$results$all_cells$status == "invalid_input",
          markers$results$all_cells$status %in% c("ok", "no_significant_results"))
message("PASS cell-level DE direction, no hits, invalid groups, cluster markers")
gmt <- file.path(tmp, "fixture.gmt")
writeLines(c(paste(c("GOBP_fixture", "Fixture collection", rownames(x)[1:10]), collapse = "\t"),
             paste(c("GOCC_other", "Fixture collection", rownames(x)[11:80]), collapse = "\t")), gmt)
terms <- rbind(data.frame(term = "GOBP_fixture", gene = rownames(x)[1:10]),
               data.frame(term = "other_fixture", gene = rownames(x)[11:80]))
collections <- list(GO = list(terms = gmt, species = "synthetic", id_type = "ID"),
                    KEGG = list(terms = terms, species = "synthetic", id_type = "ID"),
                    Reactome = list(terms = terms, species = "synthetic", id_type = "ID"))
ora <- run_batch_enrichment(intersect(positive$gene, rownames(x)[1:7]), rownames(x), collections,
                            "synthetic", "ID", min_size = 2, q_cutoff = 1)
stopifnot(all(vapply(ora$results, function(item) item$status == "ok" && nrow(item$table) > 0, logical(1))))
wrong <- run_batch_enrichment(rownames(x)[1:7], rownames(x), collections, "other", "ID", min_size = 2)
none <- run_batch_enrichment(rownames(x)[c(4, 35)], rownames(x), collections, "synthetic", "ID",
                             min_size = 2, p_cutoff = 0.01, q_cutoff = 1)
stopifnot(wrong$results$GO$status == "invalid_input", none$results$KEGG$status == "no_significant_results")
stopifnot(inherits(plot_enrichment_terms(ora$results$KEGG), "ggplot"))
heat <- plot_cluster_enrichment_heatmap(log1p(x[1:6, 1:4]),
  setNames(rep(c("A", "B"), each = 3), rownames(x)[1:6]), list(A = ora$results$GO))
stopifnot(all(file.info(save_sc_plot(heat, file.path(tmp, "heatmap"), width = 7, height = 5))$size > 100))
message("PASS GO local GMT, KEGG and Reactome TERM2GENE, invalid and no hits, DE to enrichment")
chat <- cellchat_inputs(qc$object, "group", "type", c("target", "ref"))
edge <- data.frame(source = "Type A", target = "Type-B", pathway_name = "P", prob = 0.1)
delta <- aggregate_cellchat_changes(edge, transform(edge, prob = 0.5),
                                    c("Type A", "Type-B", "Absent"), c("Type A", "Type-B"))
stopifnot(identical(names(chat), c("target", "ref")),
          identical(colnames(chat$target$expression), rownames(chat$target$metadata)),
          nrow(delta) == 2L, all(abs(delta$difference - 0.4) < 1e-10),
          !("Absent" %in% delta$cell_type))
message("PASS CellChat input order and edge alignment. Package inference requires separate validation.")
embedding <- reduction_plot_data(full, "umap", "type")
dots <- dotplot_data(qc$object, rownames(x)[1:5], group_col = "type")
out <- save_sc_plot(plot_dimensional_reduction(embedding), file.path(tmp, "umap"), width = 4, height = 4)
stopifnot(identical(names(out), c("pdf", "png")), all(file.info(out)$size > 100),
          all(dim(png::readPNG(out["png"]))[1:2] == 1200),
          length(dots$table$pct.exp) == 10L,
          inherits(plot_dotplot(dots), "ggplot"),
          inherits(plot_dimensional_reduction(embedding, style = "scanpy"), "ggplot"))
stopifnot(all(file.info(save_sc_plot(plot_dotplot(dots), file.path(tmp, "dotplot"), width = 4, height = 4))$size > 100))
message("PASS embedding styles, dot summaries and Cairo PDF/PNG")
export <- export_seurat_for_scanpy(full, file.path(tmp, "bundle"), assay = "RNA", compress = TRUE)
matrix <- Matrix::readMM(gzfile(export$files[1]))
features <- utils::read.delim(gzfile(export$files[2]), header = FALSE)
barcodes <- readLines(gzfile(export$files[3]))
md <- utils::read.csv(export$files[4])
stopifnot(all(matrix == x[features$V1, barcodes]), identical(md$barcode, barcodes),
          identical(dim(matrix), export$dimensions), ncol(features) == 3L)
message("PASS compressed Matrix Market round trip and barcode-aligned export")
spatial <- CreateSeuratObject(Matrix::Matrix(x[, 4:8], sparse = TRUE), assay = "Spatial")
coords <- data.frame(x = 1:3, y = 3:1, row.names = colnames(spatial)[c(3, 1, 2)])
input <- rctd_inputs(spatial, obj, "type", coordinates = coords)
weights <- matrix(c(0.1, 0.9, 0.7, 0.3), nrow = 2, byrow = TRUE,
                  dimnames = list(rownames(coords)[1:2], c("Type A", "Type-A")))
aligned <- rctd_align_weights(weights, colnames(spatial))
stopifnot(identical(colnames(input$spatial_counts), rownames(input$coordinates)),
          identical(unname(aligned$metadata[rownames(coords)[1:2], "RCTD_first_type"]), c("Type-A", "Type A")),
          length(unique(aligned$cell_type_columns)) == 2L, sum(is.na(aligned$metadata$RCTD_first_type)) == 3L)
message("PASS RCTD count/coordinate alignment and distinct weight columns. Package fitting requires separate validation.")
setwd(repo)
unlink(tmp, recursive = TRUE)
