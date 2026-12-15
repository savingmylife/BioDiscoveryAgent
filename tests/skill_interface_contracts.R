# Offline fixtures for the public Skill results used in SKILL.md.
root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
load_script <- function(skill, name) {
  relative <- file.path(skill, "scripts", paste0(name, ".R"))
  path <- file.path(root, relative)
  if (!file.exists(path)) path <- Sys.glob(file.path(root, "*", relative))
  stopifnot(length(path) == 1L)
  source(path)
}
load_script("single-cell-visualization", "common")
source("biodiscovery/core/pseudobulk.R")
check_table <- function(x, columns) {
  stopifnot(is.data.frame(x), identical(names(x), strsplit(columns, " ", fixed = TRUE)[[1L]]))
}

set.seed(60)
genes <- paste0("g", seq_len(100))
cells <- paste0("c", seq_len(240))
counts <- matrix(rpois(length(genes) * length(cells), 10), nrow = length(genes),
                 dimnames = list(genes, cells))
counts[1:10, 121:240] <- counts[1:10, 121:240] + 25L
obj <- SeuratObject::CreateSeuratObject(Matrix::Matrix(counts, sparse = TRUE))
obj$unit <- rep(paste0("s", 1:8), each = 30)
obj$condition <- rep(c("baseline", "treated"), each = 120)
n_alpha <- c(8, 9, 10, 11, 20, 21, 22, 23)
obj$celltype <- unlist(lapply(n_alpha, function(n) rep(c("Alpha", "Beta"), c(n, 30 - n))))
obj <- Seurat::NormalizeData(obj, verbose = FALSE)

load_script("cell-composition", "composition")
composition <- cell_composition(obj, "condition", "celltype", sample_col = "unit")
check_table(composition_rows(composition), "group sample cell_type n total relative_freq")
check_table(composition_change(cell_composition(obj, "condition", "celltype"), "baseline", "treated"),
            "cell_type reference target difference")
load_script("differential-abundance", "abundance")
da <- fit_differential_abundance(composition, reference = "baseline", target = "treated")
da_rows <- abundance_results(da, limit = NULL)
check_table(da_rows, "cell_type reference_mean target_mean tested transformed_effect p_value FDR difference")
stopifnot(is.null(da_rows[["reference"]]), is.null(da_rows[["target"]]),
          da_rows$difference[da_rows$cell_type == "Alpha"] > 0,
          all(da_rows$difference == da_rows$target_mean - da_rows$reference_mean))
flat <- obj
flat$celltype <- "Alpha"
untested <- fit_differential_abundance(cell_composition(flat, "condition", "celltype", "unit"),
                                      "baseline", "treated")
stopifnot(is.null(untested$fit), all(!untested$table$tested), all(is.na(untested$table$FDR)))
cat("PASS differential abundance and composition contracts\n")

load_script("single-cell-pseudobulk", "pseudobulk")
pb <- pseudobulk_seurat(obj, "unit", "condition", "celltype")
stopifnot(identical(pb$feature_ids, rownames(pb$counts)))
cells_per_aggregate <- pb$diagnostics$cells_per_aggregate
stopifnot(is.null(pb$metadata[["cells"]]), is.integer(cells_per_aggregate),
          identical(names(cells_per_aggregate), colnames(pb$counts)),
          identical(colnames(pb$counts), rownames(pb$metadata)),
          identical(unname(cells_per_aggregate), as.integer(rbind(n_alpha, 30L - n_alpha))),
          sum(cells_per_aggregate) == ncol(obj))
fit <- fit_pseudobulk_edger(pb, "unit", "condition", target = "treated",
                            reference = "baseline", strata = list(celltype = "Alpha"))
missing <- tryCatch(
  fit_pseudobulk_edger(pb, "unit", "condition", target = "treated",
                       reference = "baseline", covariates = "sex"),
  error = conditionMessage)
stopifnot(grepl("Missing aggregate metadata columns: sex", missing, fixed = TRUE),
          grepl("Available columns: unit, condition, celltype", missing, fixed = TRUE),
          grepl("covariates to pseudobulk_seurat()", missing, fixed = TRUE))
check_table(pseudobulk_genes(fit), "gene logFC logCPM F PValue FDR")
check_table(pseudobulk_expression(fit, "g1")$table, "gene aggregate_id unit group value")
stopifnot(fit$table$logFC[match("g1", fit$table$gene)] > 0)
# Contrast two states within one condition using one aggregate per donor and state.
paired_obj <- obj
paired_obj$donor_id <- obj$unit
paired_obj$region <- ifelse(obj$condition == "baseline", "border", "core")
paired_obj$Cell_subtype <- ifelse(obj$celltype == "Alpha", "SPP1+B", "Anti-inflammatory")
paired_pb <- pseudobulk_seurat(paired_obj, "donor_id", "region", "Cell_subtype")
paired_fit <- fit_pseudobulk_edger(paired_pb, "donor_id", "Cell_subtype", target = "SPP1+B",
                                   reference = "Anti-inflammatory", strata = list(region = "border"), paired = TRUE)
stopifnot(paired_fit$paired, all(paired_fit$metadata$region == "border"),
          all(paired_fit$units == 4L), ncol(paired_fit$design) == 5L, nrow(paired_fit$table) > 1L,
          all(table(paired_fit$metadata$donor_id, paired_fit$metadata$Cell_subtype) == 1L))
rank_fixture <- list(tested_genes = c("a", "b", "c", "d"),
                     table = data.frame(gene = c("a", "b", "c", "d"),
                                        logFC = c(1, NA, -1, -1), F = c(9, 4, Inf, 4)))
warnings <- character()
ranks <- withCallingHandlers(pseudobulk_ranks(rank_fixture), warning = function(w) {
  warnings <<- c(warnings, conditionMessage(w))
  invokeRestart("muffleWarning")
})
stopifnot(identical(ranks, c(a = 3, d = -2)), any(grepl("2 genes excluded", warnings, fixed = TRUE)))
rank_fixture$table$F[] <- NA_real_
stopifnot(inherits(tryCatch(pseudobulk_ranks(rank_fixture), error = identity), "error"))

load_script("transcription-factor-activity", "tf_activity")
tf_ids <- paste0("p", seq_len(8))
tf_md <- data.frame(group = rep(c("ref", "target"), each = 4),
                    donor = rep(paste0("d", 1:4), 2), row.names = tf_ids)
tf <- list(table = data.frame(regulator = rep(c("A", "B"), each = 8), sample = rep(tf_ids, 2),
                              activity = c(1, 2, 3, 4, 2, 4, 6, 9, 1, 2, 3, 4, 3, 1, 3, 5)),
           regulon = data.frame(regulator = c("A", "B"), target = c("g1", "g2"), weight = c(1, -1)),
           coverage = c(A = 1L, B = 1L))
single <- summarize_tf_activity(tf, "A", tf_md, "group", "donor", "ref", "target")
stopifnot(identical(names(single), c("summary", "units", "contrast", "targets", "target_rows",
                                     "covered_targets", "prior_targets", "coverage_fraction",
                                     "unit_rows", "group_rows", "regulator", "statistic")))
batch <- summarize_tf_activity(tf, metadata = tf_md, group_col = "group", unit_col = "donor",
                               reference = "ref", target = "target")
check_table(batch, "regulator reference_n target_n n_pairs mean_delta p_value method FDR")
stopifnot(all(batch$n_pairs == 4L), all(batch$method == "paired_t"),
          identical(batch$FDR, p.adjust(batch$p_value, "BH")),
          isTRUE(all.equal(batch$p_value[batch$regulator == "A"],
                           t.test(c(2, 4, 6, 9), 1:4, paired = TRUE)$p.value)),
          identical(summarize_tf_activity(tf, c("B", "A"), tf_md, "group", "donor",
                                          "ref", "target", limit = 1L)$FDR, batch$FDR[1L]))
native_tf <- list(table = data.frame(source = tf$table$regulator, condition = tf$table$sample,
                                     statistic = "ulm", score = tf$table$activity))
native_batch <- summarize_tf_activity(native_tf, NULL, tf_md, "group", "donor", "ref", "target")
stopifnot(identical(batch, native_batch))
partial_md <- tf_md
partial_md[8, "donor"] <- "unmatched"
partial <- summarize_tf_activity(tf, NULL, partial_md, "group", "donor", "ref", "target")
stopifnot(all(partial$n_pairs == 3L), all(partial$method == "partial_pairs"), all(is.na(partial$p_value)))
tf_md$donor <- tf_ids
welch <- summarize_tf_activity(tf, NULL, tf_md, "group", "donor", "ref", "target")
stopifnot(all(welch$n_pairs == 0L), all(welch$method == "welch_t"), all(is.finite(welch$FDR)))
pb_sparse <- pb
pb_sparse$counts[] <- 0
for (i in seq_len(ncol(pb_sparse$counts))) pb_sparse$counts[i, i] <- 1
no_features <- fit_pseudobulk_edger(pb_sparse, "unit", "condition", target = "treated",
                                    reference = "baseline", strata = list(celltype = "Alpha"))
stopifnot(no_features$status == "no_testable_features", !nrow(pseudobulk_genes(no_features)))
cat("PASS pseudobulk aggregation and edgeR contracts\n")

load_script("functional-enrichment", "enrichment")
load_script("functional-enrichment", "genes")
collection <- list(species = "human", id_type = "SYMBOL",
                   terms = data.frame(term = rep(c("planted", "other"), each = 50), gene = genes))
ora <- run_batch_enrichment(genes[1:20], genes, list(GO = collection), "human", "SYMBOL",
                            p_cutoff = 1, q_cutoff = 1)
terms <- enrichment_terms(ora$results$GO, limit = NULL)
stopifnot(is.data.frame(terms), nrow(terms) > 0L, is.null(terms[["table"]]),
          all(c("ID", "Description", "GeneRatio", "BgRatio", "pvalue", "p.adjust", "qvalue", "geneID", "Count") %in%
                names(terms)),
          terms$ID[1L] == "planted",
          nrow(enrichment_terms(ora$results$GO, term_ids = "unavailable")) == 0L)
too_small <- collection
too_small$terms <- collection$terms[c(1L, 51L), ]
unavailable <- run_batch_enrichment(genes[1:20], genes, list(GO = too_small), "human", "SYMBOL")
stopifnot(unavailable$results$GO$status == "invalid_input",
          !nrow(enrichment_terms(unavailable$results$GO)))
mapping <- map_gene_ids(c("ENSG00000141510.8", "unavailable"), "ENSEMBL", "SYMBOL")
check_table(mapping$table, "input_id key target_id status matches")
check_table(gene_mapping_overview(mapping), "status Freq")
symbols <- mapped_gene_ids(mapping)
stopifnot(identical(names(mapping), c("table", "species", "from", "to", "database", "metadata", "status")),
          identical(mapping$status, "ok"),
          identical(symbols, c(ENSG00000141510.8 = "TP53", unavailable = NA_character_)),
          is.data.frame(mapping$metadata), identical(names(mapping$metadata), c("name", "value")),
          is.list(mapping$table$matches), identical(mapping$table$status, c("unique", "unmapped")))
repeated <- map_gene_ids(c("unavailable", "ENSG00000141510", "ENSG00000141510"),
                         "ENSEMBL", "SYMBOL")
stopifnot(identical(repeated$table$target_id, c(NA_character_, "TP53", "TP53")),
          length(repeated$table$matches[[1L]]) == 0L)
cat("PASS enrichment and gene mapping contracts\n")

load_script("dataset-profiling", "profile_dataset")
profile <- profile_sc_dataset(obj, list(donor = "unit", group = "condition", cell_type = "celltype"))
check_table(dataset_profile_rows(profile), "column type unique_nonmissing missing")
check_table(dataset_profile_rows(profile, "donor_group.tsv"), "donor group n_cells")
load_script("metadata-query", "query_metadata")
meta <- query_sc_metadata(obj, list(group_by = "condition", numeric_columns = "nCount_RNA"))
check_table(metadata_query_rows(meta), "condition n_cells fraction_selected")
check_table(metadata_query_rows(meta, "numeric_summary"),
            "condition column n_finite n_missing n_infinite mean median sd")
load_script("expression-query", "query_expression")
expr <- query_sc_expression(obj, list(assay = "RNA", layer = "data", genes = c("g1", "missing"),
                                     group_by = "condition"))
check_table(expression_query_rows(expr), "condition gene n_cells mean_value fraction_positive")
stopifnot(expr$status == "partial", identical(expr$missing_genes, list("missing")))
load_script("data-conversion", "export")
exported <- export_seurat_for_scanpy(obj, tempfile("skill-export-"), compress = FALSE)
check_table(seurat_export_overview(exported), "status assay layer features cells files")
stopifnot(all(file.exists(exported$files)), all(dim(Matrix::readMM(exported$files[1L])) == dim(counts)))

load_script("single-cell-preprocessing", "preprocess")
qc <- run_seurat_workflow(obj, ncount_rna_min = 0, nfeature_rna_min = 0, percent_mt_max = NULL, nfeatures = 80)
stopifnot(qc$status == "ok", inherits(qc$object, "Seurat"), is.logical(preprocessing_cells(qc)$retained))
load_script("single-cell-reclustering", "recluster")
clustered <- recluster_seurat_subset(obj, "Alpha", "celltype", nfeatures = 80L,
                                    n_pcs = 8L, dims = 1:6, k = 8L, umap_neighbors = 10L)
stopifnot(inherits(clustered, "Seurat"), is.data.frame(recluster_overview(clustered, "condition")))
load_script("single-cell-visualization", "visualization")
embedding <- reduction_plot_data(clustered, "umap", "seurat_clusters")
check_table(embedding$table, "cell_id x y group")
check_table(embedding_overview(embedding), "group Freq")
dots <- dotplot_data(clustered, genes[1:5], group_col = "seurat_clusters")
stopifnot(is.data.frame(dots$table), all(c("features.plot", "id", "avg.exp", "pct.exp", "avg.exp.scaled") %in%
                                         names(dots$table)))
load_script("differential-expression", "differential_expression")
de <- run_pairwise_de_by_celltype(obj, "condition", "treated", "baseline", "celltype")
de_rows <- de_genes(de, "Alpha", significant = TRUE)
stopifnot(de_rows$status == "ok", is.data.frame(de_rows$table), "gene" %in% names(de_rows$table))
cat("PASS data-understanding, visualization, reclustering and differential expression contracts\n")
