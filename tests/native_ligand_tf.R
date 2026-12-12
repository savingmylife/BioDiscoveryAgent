root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
for (relative in c("single-cell-visualization/scripts/common.R", "ligand-target-analysis/scripts/nichenet.R",
                   "transcription-factor-activity/scripts/decoupler.R")) {
  path <- file.path(root,relative)
  if (!file.exists(path)) path <- Sys.glob(file.path(root,"*",relative))
  stopifnot(length(path)==1L)
  source(path)
}
out <- Sys.getenv("BDA_TEST_OUTPUT",unset=".")
render <- function(p,name) {
  files <- save_sc_plot(p,file.path(out,name),width=6,height=4,dpi=100)
  stopifnot(all(file.info(files)$size>0))
}
set.seed(81)
net <- collectri_network()
stopifnot(nrow(net)==43175L, identical(net$mor,net$weight))
scope <- names(sort(table(net$source),decreasing=TRUE))[2:4]
net_small <- net[net$source %in% scope,]
targets <- unique(net_small$target)
mat <- matrix(rnorm(length(targets)*4),length(targets),dimnames=list(targets,paste0("sample",1:4)))
active <- net_small[net_small$source==scope[1],]
mat[active$target,1] <- mat[active$target,1]+3*active$mor
for (mode in c("ulm","mlm","wsum","wmean","viper","consensus")) {
  fit <- run_decoupler_tf(mat,net_small,method=mode,permutations=20)
  stopifnot(nrow(decoupler_tf_results(fit))>0L,
            all(c("statistic","source","condition","score") %in% names(fit$table)))
  if (mode=="ulm") stopifnot(fit$table$score[fit$table$source==scope[1]&fit$table$condition=="sample1"]>2)
  score_name <- as.character(fit$table$statistic[1])
  render(plot_decoupler_tf(fit,scope[1],statistic=score_name),paste0("collectri-",mode))
  cat("PASS native decoupleR",mode,"with CollecTRI\n")
}
prior <- nichenet_priors(weighted=TRUE)
stopifnot(is.matrix(prior$ligand_target), nrow(prior$ligand_target)>10000L, !is.null(prior$weighted))
mouse <- nichenet_priors("mouse")
stopifnot(nrow(mouse$lr)>100,nrow(mouse$ligand_target)>1000)
rm(mouse)
invisible(gc())
source_ids <- intersect(unique(prior$lr$from),colnames(prior$ligand_target))[1:5]
receivers <- unique(prior$lr$to[prior$lr$from %in% source_ids])
target_ids <- names(sort(prior$ligand_target[,source_ids[1]],decreasing=TRUE))[1:28]
background <- unique(c(target_ids, sample(setdiff(rownames(prior$ligand_target), target_ids),500)))
fit <- run_nichenet(target_ids,background,receivers,source_ids,prior,top_ligands=5L)
stopifnot(fit$status=="ok", nrow(nichenet_links(fit))>0L,
          nichenet_activities(fit)$test_ligand[1]==source_ids[1])
render(plot_nichenet_activities(fit),"nichenet-activity")
cat("PASS native NicheNet ligand activities and links with human and mouse priors\n")

# A synthetic replicated sender/receiver design with planted response genes.
n_per_sample <- 36L
sample <- rep(paste0("S",1:8),each=2*n_per_sample)
celltype <- rep(rep(c("Sender","Receiver"),each=n_per_sample),8)
condition <- rep(c("baseline","treated"),each=length(sample)/2L)
symbols <- unique(c(source_ids,receivers,background))
cells <- paste0("c",seq_along(sample))
counts <- matrix(rpois(length(symbols)*length(cells),4),length(symbols),dimnames=list(symbols,cells))
counts[source_ids,condition=="treated"&celltype=="Sender"] <- counts[source_ids,condition=="treated"&celltype=="Sender"]+10
counts[target_ids,condition=="treated"&celltype=="Receiver"] <- counts[target_ids,condition=="treated"&celltype=="Receiver"]+20
counts[receivers,condition=="treated"&celltype=="Receiver"] <- counts[receivers,condition=="treated"&celltype=="Receiver"]+8
meta <- data.frame(sample=sample,celltype=celltype,condition=condition,row.names=cells)
sce <- SingleCellExperiment::SingleCellExperiment(list(counts=Matrix::Matrix(counts,sparse=TRUE)),colData=meta)
obj_test <- SeuratObject::CreateSeuratObject(SummarizedExperiment::assay(sce),meta.data=meta)
obj_test <- Seurat::NormalizeData(obj_test,verbose=FALSE)
SeuratObject::Idents(obj_test) <- "celltype"
full <- run_nichenet_seurat(obj_test,"Receiver","condition","baseline","treated",sender="Sender",
                             prior=prior,top_ligands=5L,top_targets=150L)
stopifnot(nrow(nichenet_activities(full))>0, nrow(nichenet_links(full))>0)
render(plot_nichenet_activities(full),"nichenet-seurat")
cat("PASS native full NicheNet Seurat workflow\n")
