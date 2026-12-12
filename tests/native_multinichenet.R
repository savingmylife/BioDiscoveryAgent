root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
for (relative in c("single-cell-visualization/scripts/common.R", "ligand-target-analysis/scripts/nichenet.R")) {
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
prior <- nichenet_priors()
source_ids <- intersect(unique(prior$lr$from),colnames(prior$ligand_target))[1:5]
receivers <- unique(prior$lr$to[prior$lr$from %in% source_ids])
target_ids <- names(sort(prior$ligand_target[,source_ids[1]],decreasing=TRUE))[1:28]
background <- unique(c(target_ids, sample(setdiff(rownames(prior$ligand_target), target_ids),500)))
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
multi <- run_multinichenet(sce,"celltype","sample","condition","baseline","treated",
                             senders="Sender",receivers="Receiver",prior=prior,min_cells=10L,
                             top_targets=150L,seed=1L)
tab <- multinichenet_priorities(multi)
stopifnot(nrow(tab)>0L,all(is.finite(tab$prioritization_score)))
render(plot_multinichenet_priorities(multi),"multinichenet")
cat("PASS native MultiNicheNet replicated workflow\n")
