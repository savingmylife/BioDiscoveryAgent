# Native methods exercised locally and through the existing isolated R Kernel.
root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
for (relative in c("single-cell-visualization/scripts/common.R", "gene-set-scoring/scripts/native_scoring.R",
                   "gene-correlation/scripts/regression.R", "cell-composition/scripts/composition.R",
                   "differential-abundance/scripts/abundance.R", "differential-abundance/scripts/native_abundance.R")) {
  path <- file.path(root, relative)
  if (!file.exists(path)) path <- Sys.glob(file.path(root, "*", relative))
  stopifnot(length(path) == 1L)
  source(path)
}
output <- Sys.getenv("BDA_TEST_OUTPUT", unset = ".")
render <- function(p, name) {
  files <- save_sc_plot(p, file.path(output, name), width = 6, height = 4, dpi = 100)
  stopifnot(length(files) == 2L, all(file.info(files)$size > 0))
}
set.seed(42)
genes <- paste0("Gene", seq_len(200))
cells <- paste0("C", seq_len(160))
counts <- matrix(rpois(200 * 160, 3), 200, dimnames = list(genes, cells))
counts[1:15, 81:160] <- counts[1:15, 81:160] + 18
sets <- list(program = genes[1:15], other = genes[25:40])
obj_s <- SeuratObject::CreateSeuratObject(Matrix::Matrix(counts, sparse = TRUE))
obj_s <- Seurat::NormalizeData(obj_s, verbose = FALSE)
types <- setNames(rep(c("reference", "target"), each = 80), cells)
x <- sc_matrix(obj_s, "RNA", "data")
for (method in c("UCell", "GSVA", "ssGSEA", "AddModuleScore", "singscore")) {
  fit <- score_gene_sets_native(if (method == "AddModuleScore") obj_s else x, sets, method,
                                min_size = 8L, max_rank = 125L, bins = 8L, controls = 10L)
  stopifnot(fit$status == "ok", identical(colnames(fit$scores), cells),
            mean(fit$scores["program", 81:160]) > mean(fit$scores["program", 1:80]),
            nrow(modules_scores(fit, "program", limit = 5L)) == 5L)
  render(plot_module_scores(fit, "program", types), paste0("score-", method))
  cat("PASS native", method, "\n")
}
p <- rnorm(80)
q <- rnorm(80)
age <- rnorm(80)
noise <- rnorm(80, sd = .1)
ids <- paste0("D", seq_along(p))
reg <- rbind(response = 2*p - q + age + noise, p = p, q = q)
colnames(reg) <- ids
cov <- data.frame(age = age, row.names = ids)
fit1 <- fit_gene_regression(reg, "response", "p")
fit3 <- fit_gene_regression(reg, "response", c("p", "q"), cov[rev(ids), , drop = FALSE])
stopifnot(isTRUE(all.equal(unname(coef(fit1$fit)), unname(coef(lm(reg["response", ] ~ p))))),
          isTRUE(all.equal(unname(coef(fit3$fit)), unname(coef(lm(reg["response", ] ~ p + q + age))))),
          fit3$n == 80L)
render(plot_gene_regression(fit3), "gene-regression")
cat("PASS native lm univariate, multiple and covariate alignment\n")

samples <- rep(paste0("S", seq_len(8)), each = 20)
spread <- c(7, 9, 8, 6, 12, 13, 14, 11)
celltype <- unlist(lapply(spread, function(n) rep(c("X", "Y"), c(n, 20-n))))
obj_s$sample <- samples
obj_s$condition <- types[colnames(obj_s)]
obj_s$celltype <- celltype
composition <- cell_composition(obj_s, "condition", "celltype", "sample")
for (transform in c("asin", "logit")) {
  propeller <- fit_propeller(composition, "reference", "target", transform = transform, robust = FALSE)
  tab <- propeller_results(propeller)
  stopifnot(nrow(tab) == 2L, tab$Tstatistic[tab$cell_type == "X"] > 0)
  render(plot_abundance(propeller, "X"), paste0("propeller-", transform))
}
cat("PASS native propeller\n")

sce <- SingleCellExperiment::SingleCellExperiment(list(counts = counts))
SummarizedExperiment::colData(sce)$sample <- samples
SummarizedExperiment::colData(sce)$condition <- unname(types)
pca <- stats::prcomp(t(log1p(counts)))$x[, 1:5]
SingleCellExperiment::reducedDim(sce, "PCA") <- pca
milo <- fit_milo_abundance(sce, "sample", "condition", "reference", "target",
                            k = 8L, d = 5L, prop = .35, robust = FALSE)
stopifnot(nrow(milo$table) > 5L, any(is.finite(milo$table$SpatialFDR)), nrow(milo_abundance_results(milo)) > 0L)
render(plot_milo_abundance(milo), "milo")
SummarizedExperiment::colData(milo$model)$celltype <- celltype[match(colnames(milo$model), colnames(obj_s))]
nhood <- milo_neighborhood_overview(milo, "celltype", limit = 4L, include_sample_counts = TRUE,
                                    sample_limit = NULL)
index <- as.integer(as.character(nhood$table$Nhood))
membership <- miloR::nhoods(milo$model)
stopifnot(identical(nhood$table$SpatialFDR, milo$table$SpatialFDR[match(nhood$table$Nhood, milo$table$Nhood)]),
          all(nhood$table$cells == Matrix::colSums(membership[, index])),
          all(nhood$sample_counts$cells == as.numeric(miloR::nhoodCounts(milo$model)[index, ])),
          isTRUE(all.equal(nhood$table$x[1], unname(mean(pca[which(membership[, index[1]] != 0), 1])))),
          all(abs(aggregate(fraction ~ Nhood, nhood$composition, sum)$fraction - 1) < 1e-9))
p <- plot_milo_neighborhoods(nhood)
stopifnot(identical(ggplot2::ggplot_build(p)$plot$data, nhood$table))
render(p, "milo-neighborhood-centroids")
cat("PASS native MiloR\n")
