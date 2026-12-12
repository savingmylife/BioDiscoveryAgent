root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
for (relative in c("single-cell-visualization/scripts/common.R", "pseudotime-analysis/scripts/pseudotime.R",
                   "pseudotime-analysis/scripts/monocle_trajectory.R", "pseudotime-analysis/scripts/monocle.R",
                   "dynamic-expression/scripts/dynamics.R", "dynamic-expression/scripts/tde_modules.R",
                   "dynamic-expression/scripts/temporal.R", "gene-coexpression-network/scripts/wgcna.R")) {
  path <- file.path(root, relative)
  if (!file.exists(path)) path <- Sys.glob(file.path(root, "*", relative))
  stopifnot(length(path) == 1L)
  source(path)
}
for (scripts in list(c("pseudotime-analysis/scripts/monocle.R", "pseudotime-analysis/scripts/monocle_trajectory.R"),
                     c("dynamic-expression/scripts/temporal.R", "dynamic-expression/scripts/tde_modules.R"))) {
  for (order in list(scripts, rev(scripts))) {
    env <- new.env()
    for (relative in order) {
      path <- file.path(root, relative)
      if (!file.exists(path)) path <- Sys.glob(file.path(root, "*", relative))
      sys.source(path, envir = env)
    }
    for (name in ls(env)) {
      stopifnot(identical(formals(env[[name]]), formals(get(name))),
                identical(body(env[[name]]), body(get(name))))
    }
  }
}
out <- Sys.getenv("BDA_TEST_OUTPUT", unset = ".")
render <- function(p, name) {
  files <- save_sc_plot(p, file.path(out, name), width = 6, height = 4, dpi = 100)
  stopifnot(all(file.info(files)$size > 0))
}
set.seed(12)
n <- 96
cell <- paste0("c", seq_len(n))
stage <- rep(0:5, each = 16)
ids <- paste0("gene", 1:60)
counts <- matrix(rpois(length(ids)*n, 5), length(ids), dimnames = list(ids, cell))
for (k in 1:6) counts[k,] <- rpois(n, 1+stage*(k+1))
for (k in 7:12) counts[k,] <- rpois(n, 1+(5-stage)*(k-5))
counts <- Matrix::Matrix(counts, sparse = TRUE)
cell_metadata <- data.frame(label = rev(stage), row.names = rev(cell))
mono2 <- fit_monocle2(counts, ids[1:12], cell[1], centers = 8, cell_metadata = cell_metadata)
stopifnot(stats::cor(mono2$table$pseudotime, stage)>0.9, nrow(monocle_cells(mono2, limit=5L))==5L,
          identical(Biobase::pData(mono2$model)$label, stage),
          nrow(monocle_pseudotime_cells(mono2, limit = NULL)) == n)
mono2_query <- trajectory_overview(mono2, limit = NULL)
stopifnot(mono2_query$root == mono2$root_state,
          mono2_query$topology_edges == igraph::ecount(monocle::minSpanningTree(mono2$model)))
render(plot_monocle_trajectory(mono2), "monocle2")
cat("PASS native Monocle2\n")

t <- seq(0, 1, length.out = n)
embed <- cbind(x = t, y = sin(pi*t)*.15+rnorm(n, 0, .01))
rownames(embed) <- cell
traj <- fit_pseudotime(embed, setNames(rep(c("root","mid","tip"), each=32), cell), "root")
dyn <- fit_dynamic_expression(counts, traj, ids[c(1:3,7:9)], nknots=3)
genes <- dyn$table$gene[which(dyn$table$converged)]
modules <- fit_dynamic_modules(dyn, genes, modules=2, points=20)
stopifnot(length(unique(modules$table$module))==2L, nrow(dynamic_module_genes(modules)) == length(genes))
render(plot_dynamic_modules(modules), "dynamic-modules")
cat("PASS tradeSeq trajectory reuse and dynamic modules\n")

sampling_times <- c(0, 3, 5, 7)
station <- rep(seq_along(sampling_times), each = n / length(sampling_times))
metadata <- data.frame(stage = sampling_times[station], sample = rep(paste0("Sample", 1:4), 24),
                       row.names = cell)
norm <- log1p(Matrix::t(Matrix::t(counts)/Matrix::colSums(counts))*1e4)
tde <- fit_tdeseq(counts, norm, metadata, ids[1:12], sample="sample", stage="stage", fit_model="lmm")
stopifnot(nrow(tdeseq_results(tde))>2L)
ordinal <- metadata
ordinal$stage <- station - 1L
ordinal_fit <- fit_tdeseq(counts, norm, ordinal, ids[1:12], sample = "sample", stage = "stage")
stats_cols <- setdiff(names(tde$table), "ChangePoint")
stopifnot(identical(tde$time_scale, "ordinal_stage"),
          identical(tde$stage_grid$stage, sampling_times),
          identical(tde$stage_grid$stage_index, 0:3),
          isTRUE(all.equal(tde$table[stats_cols], ordinal_fit$table[stats_cols])),
          all(na.omit(tde$table$ChangePoint) %in% sampling_times))
fitted <- TDEseq::GetTDEseqAssayData(tde$model, slot="fit")
stopifnot(nrow(fitted)>0L)
render(plot_tdeseq_pattern(tde, head(rownames(fitted),2)), "tdeseq")
fit_genes <- rownames(fitted)
curve <- tdeseq_curves(tde, fit_genes[1], limit = NULL)
stopifnot(identical(colnames(fitted), as.character(0:3)),
          identical(curve$stage, sampling_times),
          identical(curve$fitted, as.numeric(fitted[fit_genes[1], ])),
          identical(sort(unique(ggplot2::ggplot_build(plot_tdeseq_pattern(tde, fit_genes[1]))$data[[1]]$x)),
                    sampling_times))
tde_modules <- fit_dynamic_modules(tde, fit_genes, modules = 2L)
ward <- cluster_dynamic_curves(tde, fit_genes, modules = 2L)
stopifnot(tde_modules$axis == "Stage", length(unique(tde_modules$table$module)) == 2L,
          identical(tde_modules$tree$method, "average"), identical(ward$tree$method, "ward.D2"),
          identical(unique(tde_modules$curves$time), sampling_times),
          identical(ward$time, sampling_times), nrow(dynamic_module_genes(ward, limit = NULL)) == length(fit_genes))
render(plot_dynamic_modules(tde_modules), "tdeseq_modules")
render(plot_dynamic_modules(ward), "tdeseq_modules_ward")
overview <- dynamic_gene_overview(tde, fit_genes[1])
stopifnot(overview$profiles$peak_time == sampling_times[which.max(fitted[fit_genes[1], ])],
          isTRUE(all.equal(overview$profiles$amplitude, diff(range(fitted[fit_genes[1], ])))))
cat("PASS native TDEseq ordinal fit, unequal sampling times and both clustering methods\n")

set.seed(17)
units <- paste0("D",1:46)
signal <- matrix(rnorm(3*46),3)
expr <- do.call(rbind,lapply(1:3,function(i) matrix(rep(signal[i,],each=20),20)+matrix(rnorm(20*46,sd=.08),20)))
dimnames(expr) <- list(ids,units)
w <- fit_wgcna(expr, power=6, min_module_size=10)
stopifnot(length(unique(w$table$module[w$table$module!="grey"]))>=3L, nrow(wgcna_modules(w))==20L)
render(plot_wgcna_modules(w), "wgcna")
cat("PASS native WGCNA\n")
sc_obj <- SeuratObject::CreateSeuratObject(counts)
hd <- fit_hdwgcna(sc_obj, ids, power=6, unit_matrix=expr, min_module_size=10)
stopifnot(nrow(hd$table)==60L, length(unique(hd$table$module[hd$table$module!="grey"]))>=2L)
module <- setdiff(unique(hd$table$module), "grey")[1]
me <- wgcna_eigengenes(hd, module, limit = NULL)
hub <- wgcna_hubs(hd, module, limit = NULL)
tested_data <- hdWGCNA::GetDatExpr(hd$model, wgcna_name = hd$experiment)
stopifnot(identical(me$profile, hd$units),
          isTRUE(all.equal(hub$kME, unname(as.numeric(cor(tested_data[, hub$gene, drop = FALSE], me[[2]]))))))
render(plot_wgcna_modules(hd), "hdwgcna")
cat("PASS native hdWGCNA with sample-level expression\n")

set.seed(27)
meta_cells <- paste0("mc",1:240)
latent <- matrix(rnorm(3*240),3)
meta_counts <- matrix(0,60,240,dimnames=list(ids,meta_cells))
for (i in 1:3) {
  for (j in seq_len(20)+(i-1)*20) meta_counts[j,] <- rpois(240,exp(3+0.9*latent[i,]))
}
sc_obj <- SeuratObject::CreateSeuratObject(Matrix::Matrix(meta_counts,sparse=TRUE))
sc_obj$population <- "type"
sc_obj$sample <- rep(paste0("donor", 1:6), each = 40)
pcs <- t(latent)
rownames(pcs) <- meta_cells
colnames(pcs) <- paste0("PC_", seq_len(ncol(pcs)))
sc_obj[["pca"]] <- SeuratObject::CreateDimReducObject(embeddings = pcs, key = "PC_", assay = "RNA")
meta_hd <- fit_hdwgcna(sc_obj, ids, power = 4, group = "type", group_col = "population",
                       replicate_col = "sample", metacell_k = 8, max_shared = 4, min_cells = 30,
                       min_module_size = 8)
stopifnot(length(meta_hd$units) >= 8L, nrow(meta_hd$table) > 30L)
render(plot_wgcna_modules(meta_hd), "hdwgcna-metacells")
cat("PASS native hdWGCNA with biological-sample-stratified metacells\n")
