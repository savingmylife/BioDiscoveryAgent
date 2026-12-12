# Execute the ten new compute/query/plot paths under either a flat Skill snapshot or the repository.
root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
load_skill_script <- function(relative) {
  path <- file.path(root, relative)
  if (!file.exists(path)) path <- Sys.glob(file.path(root, "*", relative))
  stopifnot(length(path) == 1L)
  source(path)
}
scripts <- c("single-cell-visualization/scripts/common.R", "cell-composition/scripts/composition.R",
             "differential-abundance/scripts/abundance.R", "gene-set-enrichment/scripts/gsea.R",
             "gene-set-scoring/scripts/scoring.R", "gene-correlation/scripts/correlation.R",
             "pseudotime-analysis/scripts/pseudotime.R", "dynamic-expression/scripts/dynamics.R",
             "ligand-target-analysis/scripts/ligand_target.R", "transcription-factor-activity/scripts/tf_activity.R",
             "gene-coexpression-network/scripts/coexpression.R", "spatial-neighborhood/scripts/neighborhood.R")
invisible(lapply(scripts,load_skill_script))
out <- Sys.getenv("BDA_TEST_OUTPUT", unset = ".")
dir.create(out,showWarnings=FALSE,recursive=TRUE)
render <- function(plot, name) {
  files <- save_sc_plot(plot,file.path(out,name),width=5,height=4,dpi=96)
  stopifnot(length(files)==2L,all(file.info(files)$size>0L))
}
write_result <- function(rows,name) utils::write.csv(rows,file.path(out,paste0(name,".csv")),row.names=FALSE)
set.seed(31)

# Sample-level composition feeds a target-minus-reference abundance comparison.
groups <- rep(c("reference","target"),each=4)
fractions <- c(0.24,0.28,0.22,0.32,0.52,0.56,0.58,0.62)
sample <- rep(paste0("S",seq_along(groups)),each=100)
type <- unlist(lapply(fractions,function(x) rep(c("A","B"),100*c(x,1-x)+0.001)))
cell <- paste0("cell",seq_along(sample))
tmp <- matrix(1L,2,length(cell),dimnames=list(c("G1","G2"),cell))
obj_v3 <- SeuratObject::CreateSeuratObject(Matrix::Matrix(tmp,sparse=TRUE))
obj_v3$sample <- sample
obj_v3$condition <- rep(groups,each=100)
obj_v3$type <- type
composition <- cell_composition(obj_v3,"condition","type","sample")
da <- fit_differential_abundance(composition,"reference","target")
da_rows <- abundance_results(da,limit=NULL)
stopifnot(nrow(da_rows)==2L,da_rows$difference[da_rows$cell_type=="A"]>0.2)
write_result(da_rows,"differential_abundance")
render(plot_abundance(da,"A"),"differential_abundance")
cat("PASS differential-abundance\n")

ids <- paste0("gene",1:160)
ranks <- stats::setNames(seq(4,-4,length.out=length(ids)),ids)
sets <- list(upper=ids[1:18],lower=ids[143:160],middle=ids[70:87],missing="absent")
gsea <- run_preranked_gsea(ranks,sets,min_size=8,max_size=50)
gsea_rows <- gsea_results(gsea,limit=NULL)
stopifnot(gsea$status=="ok",gsea_rows$NES[gsea_rows$pathway=="upper"]>0,
          gsea_rows$NES[gsea_rows$pathway=="lower"]<0,gsea$coverage[["missing"]]==0)
gsea_rows$leadingEdge <- vapply(gsea_rows$leadingEdge,paste,character(1),collapse=";")
write_result(gsea_rows,"gene_set_enrichment")
render(plot_gsea(gsea,"upper"),"gene_set_enrichment")
cat("PASS gene-set-enrichment\n")

cells <- paste0("C",1:72)
time <- seq(0,1,length.out=length(cells))
counts <- matrix(rpois(length(ids)*length(cells),3),length(ids),dimnames=list(ids,cells))
counts[1,] <- rpois(length(cells),lambda=2+35*time)
counts[2,] <- rpois(length(cells),lambda=2+20*time)
counts[3,] <- rpois(length(cells),lambda=15-10*time)
counts[4:18,37:72] <- counts[4:18,37:72]+12
auc <- score_gene_sets(Matrix::Matrix(counts,sparse=TRUE),sets,auc_max_rank=25L)
stopifnot(nrow(gene_set_scores(auc,"upper",limit=4))==4L,
          mean(auc$scores["upper",37:72])>mean(auc$scores["upper",1:36]),
          auc$coverage$mapped[auc$coverage$set=="missing"]==0L)
write_result(gene_set_scores(auc,"upper"),"gene_set_scoring")
render(plot_gene_set_scores(auc,"upper",stats::setNames(rep(c("first","second"),each=36),cells)),
       "gene_set_scoring")
cat("PASS gene-set-scoring\n")

corr <- run_gene_correlation(counts,data.frame(gene_x="gene1",gene_y=c("gene2","gene3")),method="spearman")
stopifnot(gene_correlations(corr)$correlation[match("gene2",gene_correlations(corr)$gene_y)]>0.5)
write_result(gene_correlations(corr),"gene_correlation")
render(plot_gene_correlation(corr,"gene1","gene2"),"gene_correlation")
cat("PASS gene-correlation\n")

embedding <- cbind(Axis1=time,Axis2=0.15*sin(time*pi)+rnorm(length(cells),0,0.01))
rownames(embedding) <- cells
cluster <- stats::setNames(rep(c("root","middle","end"),each=24),cells)
trajectory <- fit_pseudotime(embedding,rev(cluster),"root")
lineage <- colnames(trajectory$pseudotime)[1]
stopifnot(ncol(trajectory$pseudotime)==1L,
          stats::cor(time,trajectory$pseudotime[,1])>0.9,
          identical(rownames(trajectory$weights),cells))
write_result(pseudotime_cells(trajectory,lineage,limit=NULL),"pseudotime")
render(plot_pseudotime(trajectory,lineage),"pseudotime")
cat("PASS pseudotime-analysis\n")

dynamics <- fit_dynamic_expression(Matrix::Matrix(counts[,rev(cells)],sparse=TRUE),trajectory,
                                   genes=ids[1:3],nknots=3)
dynamics_rows <- dynamic_expression_results(dynamics,limit=NULL)
stopifnot(nrow(dynamics_rows)==3L,isTRUE(dynamics$table$converged[match("gene1",dynamics$table$gene)]),
          dynamics$table$pvalue[match("gene1",dynamics$table$gene)]<0.05)
write_result(dynamics_rows,"dynamic_expression")
render(plot_dynamic_expression(dynamics,"gene1"),"dynamic_expression")
cat("PASS dynamic-expression\n")

prior <- rbind(L1=c(rep(1,12),rep(0,18)),L2=c(rep(0,12),rep(1,18)),L3=rep(0.2,30))
colnames(prior) <- ids[1:30]
lig <- score_ligand_targets(prior,ids[1:12],ids[1:30])
lig_rows <- ligand_activities(lig)
stopifnot(lig_rows$ligand[1]=="L1",isTRUE(all.equal(lig_rows$score[1],1)),
          nrow(ligand_targets(lig,"L2",limit=4))==4L)
write_result(lig_rows,"ligand_target")
render(plot_ligand_activity(lig),"ligand_target")
cat("PASS ligand-target-analysis\n")

weights <- c(rep(1,6),rep(-1,6))
regulon <- data.frame(regulator="TF1",target=ids[1:12],weight=weights)
profile <- matrix(rnorm(320,sd=0.15),160,dimnames=list(ids,c("unit1","unit2")))
profile[1:12,1] <- profile[1:12,1]+weights
profile[1:12,2] <- profile[1:12,2]-weights
tf <- estimate_tf_activity(profile,regulon)
tf_rows <- tf_activities(tf)
ground <- summary(lm(profile[,1]~c(weights,rep(0,148))))$coefficients[2,3]
stopifnot(isTRUE(all.equal(unname(ground),tf_rows$activity[match("unit1",tf_rows$sample)])),
          tf_rows$activity[match("unit2",tf_rows$sample)]<0)
write_result(tf_rows,"transcription_factor_activity")
render(plot_tf_activity(tf,"TF1"),"transcription_factor_activity")
cat("PASS transcription-factor-activity\n")

x <- matrix(rnorm(8*30),8,dimnames=list(ids[1:8],paste0("unit",1:30)))
x[2,] <- x[1,]+rnorm(30,sd=0.03)
x[8,] <- 2
net <- fit_coexpression_network(x,min_correlation=0.8)
stopifnot(length(net$omitted_constant)==1L,coexpression_genes(net)$degree[1]>0,
          "gene2" %in% c(net$edges$from,net$edges$to))
write_result(coexpression_genes(net),"gene_coexpression_network")
render(plot_coexpression_modules(net),"gene_coexpression_network")
cat("PASS gene-coexpression-network\n")

coords <- as.matrix(expand.grid(x=1:6,y=1:6))
rownames(coords) <- paste0("spot",1:36)
spot_type <- stats::setNames(ifelse(coords[,1]<4,"A","B"),rownames(coords))
block <- stats::setNames(ifelse(coords[,2]<4,"slice1","slice2"),rownames(coords))
spatial <- fit_spatial_neighborhood(coords,spot_type,k=3L,blocks=block,permutations=49L)
space_rows <- spatial_neighbors(spatial,limit=NULL)
stopifnot(sum(space_rows$observed)==108L,all(block[spatial$edges$source]==block[spatial$edges$target]),
          space_rows$excess[space_rows$source=="A"&space_rows$target=="A"]>0)
write_result(space_rows,"spatial_neighborhood")
render(plot_spatial_neighbors(spatial),"spatial_neighborhood")
cat("PASS spatial-neighborhood\n")
