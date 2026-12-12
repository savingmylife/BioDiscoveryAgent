fit_spatial_neighborhood <- function(coordinates, labels, k=6L, blocks=NULL, permutations=199L, seed=1L) {
  sc_check_matrix_ids(coordinates)
  if (!is.matrix(coordinates) || ncol(coordinates)<2L || any(!is.finite(coordinates)) ||
      length(k)!=1L || !is.finite(k) || k<1L || k!=floor(k) ||
      length(permutations)!=1L || !is.finite(permutations) || permutations<1L || permutations!=floor(permutations) ||
      !sc_strings(names(labels)) || !setequal(rownames(coordinates),names(labels))) {
    sc_input("Use finite spot-by-coordinate data, matching spot type labels and valid k and permutation count.")
  }
  spot <- rownames(coordinates)
  if (is.null(blocks)) blocks <- stats::setNames(rep("all",length(spot)),spot)
  if (!sc_strings(names(blocks)) || !setequal(spot,names(blocks))) sc_input("Block labels must be named by every spot.")
  label <- factor(sc_labels(labels[spot],"spot type"))
  slices <- split(seq_along(spot),sc_labels(blocks[spot],"block"))
  if (any(lengths(slices)<=k)) sc_input("Each block must have more spots than k.")
  sc_require("FNN")
  edges <- do.call(rbind,lapply(slices,function(ids) {
    nn <- FNN::get.knn(coordinates[ids,,drop=FALSE],k=k)$nn.index
    data.frame(from=rep(ids,each=k),to=ids[as.vector(t(nn))])
  }))
  n <- nlevels(label)
  count <- function(categories) {
    tabulate(categories[edges$from]+n*(categories[edges$to]-1L),nbins=n*n)
  }
  observed <- count(as.integer(label))
  result <- sc_with_seed(seed,{
    total <- numeric(n*n); upper <- integer(n*n)
    for (i in seq_len(permutations)) {
      perm <- as.integer(label)
      for (ids in slices) perm[ids] <- perm[ids][sample.int(length(ids))]
      value <- count(perm)
      total <- total+value
      upper <- upper+(value>=observed)
    }
    list(expected=total/permutations,p=(upper+1)/(permutations+1))
  })
  tab <- expand.grid(source=levels(label),target=levels(label),stringsAsFactors=FALSE)
  tab$observed <- observed
  tab$expected <- result$expected
  tab$excess <- tab$observed-tab$expected
  tab$p_enrichment <- result$p
  tab$FDR <- stats::p.adjust(result$p,"BH")
  list(table=tab,edges=data.frame(source=spot[edges$from],target=spot[edges$to]),
       blocks=blocks[spot],k=k,permutations=permutations,seed=seed)
}
spatial_neighbors <- function(result, sources=NULL, targets=NULL, limit=20L) {
  tab <- result$table
  if (!is.null(sources)) tab <- tab[tab$source %in% sources,,drop=FALSE]
  if (!is.null(targets)) tab <- tab[tab$target %in% targets,,drop=FALSE]
  sc_top(tab,order(tab$FDR,-tab$excess),limit)
}
plot_spatial_neighbors <- function(result, family=sc_font()) {
  ggplot2::ggplot(result$table,ggplot2::aes(source,target,fill=excess)) +
    ggplot2::geom_tile() + ggplot2::scale_fill_gradient2(low="#2166AC",mid="white",high="#B2182B") +
    ggplot2::labs(x="Source spot type",y="Neighbor spot type",fill="Observed − expected") +
    theme_sc_minimal(family=family)
}
