score_ligand_targets <- function(prior, targets, background, ligands=rownames(prior)) {
  sc_check_matrix_ids(prior)
  sc_numeric_matrix(prior)
  if (!is.character(targets) || !is.character(background) || anyNA(c(targets,background)) ||
      !all(targets %in% background) || !length(ligands) || anyDuplicated(ligands) ||
      !all(ligands %in% rownames(prior))) sc_input("Use candidate ligands and targets within the tested receiver background.")
  mapped <- intersect(background,colnames(prior))
  hits <- mapped %in% targets
  if (sum(hits)<2L || sum(!hits)<2L) sc_input("At least two mapped targets and two mapped background non-targets are required.")
  prior <- prior[ligands,mapped,drop=FALSE]
  scores <- vapply(ligands,function(id) {
    x <- as.numeric(prior[id,])
    if (stats::sd(x)==0) NA_real_ else stats::cor(x,as.numeric(hits),method="pearson")
  },numeric(1))
  list(table=data.frame(ligand=ligands,score=unname(scores),targets=sum(hits),background=length(mapped)),
       prior=prior,targets=mapped[hits],unmapped_targets=setdiff(targets,mapped),
       unmapped_background=setdiff(background,mapped))
}
ligand_activities <- function(result, ligands=NULL, limit=20L) {
  tab <- result$table
  if (!is.null(ligands)) tab <- tab[tab$ligand %in% ligands,,drop=FALSE]
  sc_top(tab,order(-tab$score),limit)
}
ligand_targets <- function(result, ligand, query_only=TRUE, limit=20L) {
  if (!ligand %in% rownames(result$prior)) sc_input("Choose a scored ligand.")
  ids <- if (query_only) result$targets else colnames(result$prior)
  tab <- data.frame(ligand=ligand,target=ids,weight=as.numeric(result$prior[ligand,ids]))
  sc_top(tab,order(-tab$weight),limit)
}
plot_ligand_activity <- function(result, limit=20L, family=sc_font()) {
  tab <- ligand_activities(result,limit=limit)
  tab <- tab[is.finite(tab$score),,drop=FALSE]
  ggplot2::ggplot(tab,ggplot2::aes(stats::reorder(ligand,score),score)) + ggplot2::geom_col() +
    ggplot2::coord_flip() + ggplot2::labs(x=NULL,y="Prior correlation with receiver target membership") +
    theme_sc_minimal(family=family)
}
