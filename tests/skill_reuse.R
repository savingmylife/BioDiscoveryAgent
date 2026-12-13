# Real upstream and downstream fits on synthetic identifiers and data.
root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
load_skill <- function(skill, script) {
  relative <- file.path(skill, "scripts", paste0(script, ".R"))
  path <- file.path(root, relative)
  if (!file.exists(path)) path <- Sys.glob(file.path(root, "*", relative))
  stopifnot(length(path) == 1L)
  source(path)
}
source("biodiscovery/core/pseudobulk.R")
load_skill("single-cell-visualization", "common")
load_skill("single-cell-pseudobulk", "pseudobulk")
load_skill("transcription-factor-activity", "decoupler")
load_skill("gene-coexpression-network", "wgcna")
load_skill("gene-set-enrichment", "gsea")
load_skill("differential-expression", "differential_expression")
load_skill("functional-enrichment", "enrichment")
load_skill("gene-set-scoring", "native_scoring")
load_skill("gene-correlation", "regression")
load_skill("pseudotime-analysis", "pseudotime")
load_skill("dynamic-expression", "dynamics")
load_skill("cell-cell-communication", "cellchat")
load_skill("ligand-target-analysis", "nichenet")
load_skill("spatial-deconvolution", "rctd")
load_skill("spatial-neighborhood", "neighborhood")

set.seed(117)
genes <- paste0("g", seq_len(100))
units <- paste0("donor#", seq_len(12))
unit <- rep(units, times = 24 + seq_along(units))
group <- ifelse(unit %in% units[1:6], "reference/group", "target/group")
cell_type <- rep(rep(c("T:A", "T/B"), c(2, 1)), length.out = length(unit))
cells <- paste0("cell", seq_along(unit))
counts <- matrix(rpois(length(genes) * length(cells), 7), nrow = length(genes),
                 dimnames = list(genes, cells))
counts[1:15, group == "target/group"] <- counts[1:15, group == "target/group"] + 20L
counts[16:30, group == "reference/group"] <- counts[16:30, group == "reference/group"] + 20L
for (i in seq_along(units)) counts[31:40, unit == units[i]] <- counts[31:40, unit == units[i]] + i
metadata <- data.frame(donor = unit, condition = group, celltype = cell_type,
                       batch = ifelse(match(unit, units) %% 2L, "a", "b"), row.names = cells)
obj <- SeuratObject::CreateSeuratObject(Matrix::Matrix(counts, sparse = TRUE),
                                        meta.data = metadata[sample(cells), , drop = FALSE])
pb <- pseudobulk_seurat(obj, "donor", "condition", "celltype", covariates = "batch")
input_permuted <- bda_pseudobulk(Matrix::Matrix(counts, sparse = TRUE),
                                metadata[sample(cells), , drop = FALSE], pb$aggregation$group_by)
stopifnot(identical(pb$counts, input_permuted$counts),
          identical(pb$metadata, input_permuted$metadata), sum(pb$diagnostics$cells_per_aggregate) == length(cells))

stratum <- list(celltype = "T:A")
profile <- pseudobulk_profiles(pb, strata = stratum, scale = "logCPM", normalization = "TMM")
ids <- colnames(profile$expression)
stopifnot(identical(rownames(profile$expression), genes), identical(rownames(profile$metadata), ids),
          identical(names(profile$cells_per_aggregate), ids), identical(profile$aggregation$unit_col, "donor"),
          identical(profile$metadata$donor, units), length(ids) == length(units))
shuffled <- pb
shuffled$counts <- pb$counts[sample(genes), sample(colnames(pb$counts)), drop = FALSE]
shuffled$metadata <- pb$metadata[sample(rownames(pb$metadata)), , drop = FALSE]
shuffled$diagnostics$cells_per_aggregate <- sample(pb$diagnostics$cells_per_aggregate)
again <- pseudobulk_profiles(shuffled, strata = stratum, genes = genes,
                             scale = "logCPM", normalization = "TMM")
stopifnot(isTRUE(all.equal(again$expression[, ids], profile$expression)),
          identical(again$metadata[ids, ], profile$metadata),
          identical(again$cells_per_aggregate[ids], profile$cells_per_aggregate))
raw <- pseudobulk_profiles(pb, strata = c(stratum, list(donor = units[1:2], condition = "reference/group")))
stopifnot(identical(raw$expression, pb$counts[, rownames(raw$metadata)]), ncol(raw$expression) == 2L)
cpm <- pseudobulk_profiles(pb, strata = stratum, scale = "CPM", genes = genes[1L])
stopifnot(isTRUE(all.equal(unname(cpm$expression[1L, ]),
                          unname(pb$counts[1L, ids] / Matrix::colSums(pb$counts[, ids]) * 1e6))))
zero_library <- pb
zero_library$counts[, ids[1L]] <- 0
bad_metadata <- pb
bad_metadata$metadata <- bad_metadata$metadata[-1L, , drop = FALSE]
stopifnot(inherits(try(pseudobulk_profiles(zero_library, scale = "CPM"), silent = TRUE), "try-error"),
          inherits(try(pseudobulk_profiles(bad_metadata), silent = TRUE), "try-error"))
legacy <- pb[names(pb) != "aggregation"]
stopifnot(identical(pseudobulk_profiles(legacy, strata = stratum)$expression, pb$counts[, ids]))

regulon <- data.frame(source = rep(c("TF1", "TF2"), each = 15), target = genes[1:30],
                      mor = rep(c(1, -1), length.out = 30))
tf <- run_decoupler_tf(profile$expression, network = regulon)
tf_rows <- decoupler_tf_results(tf, limit = NULL)
stopifnot(tf$status == "ok", setequal(tf_rows$condition, ids),
          !anyNA(profile$metadata[tf_rows$condition, "condition"]))
wgcna <- fit_wgcna(profile$expression, power = 6, min_module_size = 6L)
stopifnot(nrow(wgcna_modules(wgcna, limit = NULL)) > 0,
          setequal(rownames(wgcna$eigengenes), rownames(profile$metadata)))
cat("PASS pseudobulk extraction, ID alignment, TF activity and WGCNA\n")

fit <- fit_pseudobulk_edger(shuffled, "donor", "condition", "target/group", "reference/group",
                           strata = stratum, covariates = "batch")
fit_ordered <- fit_pseudobulk_edger(pb, "donor", "condition", "target/group", "reference/group",
                                   strata = stratum, covariates = "batch")
stopifnot(isTRUE(all.equal(fit$table[match(fit_ordered$table$gene, fit$table$gene), "logFC"],
                          fit_ordered$table$logFC, tolerance = 1e-6)),
          identical(rownames(fit$design), rownames(fit$metadata)),
          identical(fit$metadata$condition, profile$metadata[rownames(fit$design), "condition"]))
sets <- list(up = genes[1:15], down = genes[16:30], latent = genes[31:40])
run_gsea <- function(table, statistic) {
  ranks <- stats::setNames(table[[statistic]], table$gene)
  fit <- run_preranked_gsea(ranks, sets, min_size = 5L, seed = 31)
  rows <- gsea_results(fit, limit = NULL)
  stopifnot(fit$status == "ok", length(fit$ranks) == nrow(table),
            rows$NES[match("up", rows$pathway)] > 0, rows$NES[match("down", rows$pathway)] < 0)
}
tested <- pseudobulk_genes(fit, limit = NULL)
stopifnot(setequal(tested$gene, fit$tested_genes))
run_gsea(tested, "logFC")
ranks <- pseudobulk_ranks(fit)
native <- setNames(sign(fit$table$logFC) * sqrt(fit$table$F), fit$table$gene)
stopifnot(identical(ranks, sort(native, decreasing = TRUE)))
ranked <- run_preranked_gsea(ranks, sets, min_size = 5L, seed = 31L)
nes <- setNames(ranked$table$NES, ranked$table$pathway)
stopifnot(nes[["up"]] > 0, nes[["down"]] < 0)
bad <- shuffled
rownames(bad$metadata)[1L] <- "wrong_aggregate"
stopifnot(inherits(try(fit_pseudobulk_edger(bad, "donor", "condition", "target/group",
                                          "reference/group", strata = stratum), silent = TRUE), "try-error"))
confounded <- shuffled
confounded$metadata$confounded <- confounded$metadata$condition
stopifnot(inherits(try(fit_pseudobulk_edger(confounded, "donor", "condition", "target/group",
                                          "reference/group", strata = stratum, covariates = "confounded"),
                          silent = TRUE), "try-error"))
cat("PASS signed QL ranks, GSEA direction and edgeR input rejection\n")
obj <- Seurat::NormalizeData(obj, verbose = FALSE)
de <- run_pairwise_de_by_celltype(obj, "condition", "target/group", "reference/group",
                                  "celltype", min_pct = 0, logfc_threshold = 0, only_pos = FALSE)
de_rows <- de_genes(de, "T:A", limit = NULL)$table
de_tested <- de_rows[is.finite(de_rows$p_val), , drop = FALSE]
stopifnot(setequal(de_tested$gene, genes))
run_gsea(de_tested, "avg_log2FC")
hits <- de_tested$gene[which(de_tested$p_val_adj <= 0.05)]
collection <- list(species = "human", id_type = "SYMBOL", terms = data.frame(
  term = rep(names(sets), lengths(sets)), gene = unlist(sets, use.names = FALSE)))
enriched <- run_batch_enrichment(hits, de_tested$gene, list(GO = collection), "human", "SYMBOL",
                                 min_size = 5, p_cutoff = 1, q_cutoff = 1)
stopifnot(nrow(enrichment_terms(enriched$results$GO)) > 0,
          enriched$results$GO$coverage[["universe"]] == nrow(de_tested))
cat("PASS edgeR and Seurat contrasts reused for GSEA and ORA\n")

scores <- score_gene_sets_native(profile$expression, sets, method = "GSVA")$scores
design <- profile$metadata[ids, c("condition", "batch"), drop = FALSE]
association <- fit_gene_regression(scores, "up", "down", design)
replicated <- fit_gene_regression(scores[, rev(ids), drop = FALSE], "up", "down", design[sample(ids), ])
stopifnot(identical(colnames(scores), ids),
          isTRUE(all.equal(stats::coef(association$fit), stats::coef(replicated$fit))))
cat("PASS signature score to regression with shuffled observation metadata\n")

set.seed(133)
trajectory_cells <- cells[1:72]
progress <- seq(0, 1, length.out = length(trajectory_cells))
embedding <- cbind(x = progress, y = sin(pi * progress) * 0.15 + rnorm(length(progress), sd = 0.01))
rownames(embedding) <- trajectory_cells
cluster <- stats::setNames(rep(c("start", "middle", "end"), each = 24), trajectory_cells)
trajectory <- fit_pseudotime(embedding, cluster[sample(trajectory_cells)], root = "start")
raw <- counts[, trajectory_cells]
raw[1L, ] <- rpois(length(progress), 3 + progress * 30)
dynamic <- fit_dynamic_expression(raw[, sample(trajectory_cells)], trajectory, genes[1:3], nknots = 3L)
stopifnot(identical(dynamic$cells, trajectory_cells), isTRUE(dynamic$table$converged[1]),
          identical(dimnames(trajectory$model_time), dimnames(trajectory$weights)))
cat("PASS Slingshot to tradeSeq with shuffled count columns\n")

set.seed(5)
db <- CellChat::CellChatDB.human
interactions <- db$interaction
simple <- interactions[interactions$ligand %in% db$geneInfo$Symbol &
                         interactions$receptor %in% db$geneInfo$Symbol &
                         interactions$annotation == "Secreted Signaling" &
                         !nzchar(interactions$agonist) & !nzchar(interactions$antagonist), ]
symbols <- unique(c(simple$ligand, simple$receptor))
chat_cells <- paste0("cc", seq_len(240))
chat_metadata <- data.frame(
  condition = rep(c("baseline", "treated"), each = 120L),
  celltype = rep(c(rep("Alpha", 35L), rep("Beta", 85L), rep("Alpha", 85L), rep("Beta", 35L))),
  unit = rep(paste0("sample", 1:8), each = 30L),
  row.names = chat_cells
)
chat_counts <- matrix(rpois(length(symbols) * length(chat_cells), 2L), nrow = length(symbols),
                      dimnames = list(symbols, chat_cells))
chat_counts[1:90, chat_metadata$celltype == "Alpha"] <- chat_counts[1:90, chat_metadata$celltype == "Alpha"] + 35L
chat_counts[91:180, chat_metadata$celltype == "Beta"] <- chat_counts[91:180, chat_metadata$celltype == "Beta"] + 35L
chat_obj <- SeuratObject::CreateSeuratObject(Matrix::Matrix(chat_counts, sparse = TRUE),
                                             meta.data = chat_metadata[sample(chat_cells), ])
chat_obj <- Seurat::NormalizeData(chat_obj, verbose = FALSE)
chat <- run_cellchat_comparison(chat_obj, "condition", "celltype", c("baseline", "treated"),
                                db_types = "Secreted Signaling", sample_col = "unit")
edges <- query_cellchat_edges(chat, "treated", level = "ligand_receptor", limit = NULL)$table
prior <- nichenet_priors()
# Choose a detected pair present in both resources. Use a planted receiver response in the fixture.
eligible <- merge(edges, prior$lr[c("from", "to")], by.x = c("ligand", "receptor"), by.y = c("from", "to"))
eligible <- eligible[eligible$ligand %in% colnames(prior$ligand_target), ]
stopifnot(nrow(eligible) > 0L)
pair <- eligible[1L, ]
edges <- query_cellchat_edges(chat, "treated", level = "ligand_receptor",
                             sources = as.character(pair$source), targets = as.character(pair$target),
                             limit = NULL)$table
prior$lr <- merge(prior$lr, unique(edges[, c("ligand", "receptor")]),
                  by.x = c("from", "to"), by.y = c("ligand", "receptor"))
data <- cellchat_inputs(chat_obj, "condition", "celltype", "treated", sample_col = "unit")[["treated"]]
expressed <- function(label) {
  profile <- data$expression[, rownames(data$metadata)[data$metadata$cell_type == label], drop = FALSE]
  rownames(profile)[Matrix::rowMeans(profile > 0) >= 0.1]
}
known_targets <- prior$ligand_target[, as.character(pair$ligand)]
receiver_hits <- names(sort(known_targets, decreasing = TRUE))[1:20]
receiver_tested <- union(receiver_hits, sample(rownames(prior$ligand_target), 500))
prediction <- run_nichenet(receiver_hits, receiver_tested, expressed(pair$target),
                           expressed(pair$source), prior = prior)
stopifnot(prediction$status == "ok", pair$ligand %in% prediction$candidates,
          all(nichenet_activities(prediction)$test_ligand %in% edges$ligand))
cat("PASS CellChat pairs and cell-level expression reused with NicheNet\n")

set.seed(73)
ref_features <- paste0("gene", seq_len(400))
ref_ids <- paste0("ref", seq_len(100))
spot_ids <- paste0("spot", seq_len(36))
types <- rep(c("Alpha", "Beta"), each = 50)
reference_counts <- matrix(rpois(length(ref_features) * length(ref_ids), 4), nrow = length(ref_features),
                           dimnames = list(ref_features, ref_ids))
reference_counts[1:100, types == "Alpha"] <- reference_counts[1:100, types == "Alpha"] + 20L
reference_counts[101:200, types == "Beta"] <- reference_counts[101:200, types == "Beta"] + 20L
a <- rowMeans(reference_counts[, types == "Alpha"])
b <- rowMeans(reference_counts[, types == "Beta"])
spatial_counts <- vapply(seq(0.05, 0.95, length.out = length(spot_ids)),
                         function(f) rpois(length(ref_features), f * a + (1 - f) * b),
                         integer(length(ref_features)))
dimnames(spatial_counts) <- list(ref_features, spot_ids)
reference <- SeuratObject::CreateSeuratObject(Matrix::Matrix(reference_counts, sparse = TRUE))
reference$type <- types
spots <- SeuratObject::CreateSeuratObject(Matrix::Matrix(spatial_counts, sparse = TRUE), assay = "Spatial")
coords <- expand.grid(x = 1:6, y = 1:6)
rownames(coords) <- spot_ids
rctd <- run_rctd_deconvolution(spots, reference, "type", coordinates = coords)
stopifnot(rctd$status == "ok")
xy <- as.matrix(rctd$coordinates[rownames(rctd$weights), , drop = FALSE])
ids <- rownames(xy)
blocks <- stats::setNames(ifelse(xy[, "y"] <= 3, "s1", "s2"), ids)
summary <- summarize_spatial_abundance(xy, rctd$weights, k = 3L, blocks = blocks)
permuted <- summarize_spatial_abundance(xy[sample(ids), ], rctd$weights[sample(ids), ],
                                        k = 3L, blocks = blocks[sample(ids)])
edge <- summary$edges
mean_product <- mean(rctd$weights[edge$source, "Alpha"] * rctd$weights[edge$target, "Beta"])
stopifnot(identical(summary, permuted), all(blocks[edge$source] == blocks[edge$target]),
          nrow(edge) == 3L * length(ids),
          isTRUE(all.equal(mean_product, subset(summary$table, source == "Alpha" & target == "Beta")$mean_product)),
          inherits(try(summarize_spatial_abundance(xy[-1L, ], rctd$weights), silent = TRUE), "try-error"))
cat("PASS RCTD weights to spatial neighborhood with shuffled spot rows and block labels\n")
