root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
for (relative in c("single-cell-visualization/scripts/common.R", "pseudotime-analysis/scripts/monocle_trajectory.R",
                   "pseudotime-analysis/scripts/pseudotime.R",
                   "spatial-neighborhood/scripts/giotto.R")) {
  path <- file.path(root, relative)
  if (!file.exists(path)) path <- Sys.glob(file.path(root, "*", relative))
  stopifnot(length(path) == 1L)
  source(path)
}
out <- Sys.getenv("BDA_TEST_OUTPUT", unset = ".")
render <- function(p, name) {
  files <- save_sc_plot(p, file.path(out,name), width = 6, height = 4, dpi = 100)
  stopifnot(all(file.info(files)$size > 0))
}
set.seed(42)
stage <- rep(0:7,each=18)
cell <- paste0("cell",seq_along(stage))
features <- paste0("g",1:100)
counts <- matrix(rpois(100*length(cell),4),100,dimnames=list(features,cell))
for(i in 1:20) counts[i,] <- rpois(length(stage),1+stage*(i/4+1))
for(i in 21:40) counts[i,] <- rpois(length(stage),1+(7-stage)*(i/4-4))
counts <- Matrix::Matrix(counts,sparse=TRUE)
cds <- fit_monocle3(counts,cell[1:3],num_dim=10L,neighbors=12L,use_partition=FALSE,close_loop=FALSE)
rows <- monocle_cells(cds,limit=NULL)
stopifnot(nrow(rows)==length(cell), all(is.finite(rows$pseudotime)),
          stats::cor(rows$pseudotime,stage[match(rows$cell_id,cell)])>.6)
graph <- trajectory_overview(cds, limit = NULL)
stopifnot(identical(graph$method, "monocle3"), is.na(graph$lineage_count),
          graph$topology_edges == igraph::ecount(monocle3::principal_graph(cds$model)$UMAP),
          setequal(graph$root, monocle3::principal_graph_aux(cds$model)$UMAP$root_pr_nodes))
render(plot_monocle_trajectory(cds),"monocle3")
cat("PASS native Monocle3\n")
# Each of two annotated regions occupies one half of the same image.
sp <- expand.grid(sdimx = 1:8, sdimy = 1:8)
sp$cell_ID <- colnames(counts)[seq_len(nrow(sp))]
md <- data.frame(cell_ID=sp$cell_ID,type=ifelse(sp$sdimx <= 4,"RegionA","RegionB"))
instruction <- GiottoClass::createGiottoInstructions(show_plot=FALSE,return_plot=TRUE,
                                                    save_plot=FALSE,no_python_warn=TRUE)
g <- Giotto::createGiottoObject(expression=counts[,sp$cell_ID],spatial_locs=sp,
                            cell_metadata=md,instructions=instruction,cores=1L)
g <- Giotto::createSpatialNetwork(g, method="kNN", name="fixture_knn", k=4L)
fit <- fit_giotto_proximity(g,"type",spatial_network="fixture_knn",simulations=39L,seed=1L)
stats <- giotto_proximity_results(fit,limit=NULL)
stopifnot(nrow(stats)==3L, all(c("original","simulations","enrichm","PI_value") %in% names(stats)),
          stats$original[stats$unified_int=="RegionA--RegionA"] >
            stats$simulations[stats$unified_int=="RegionA--RegionA"])
render(plot_giotto_proximity(fit),"giotto")
cat("PASS native Giotto proximity\n")
