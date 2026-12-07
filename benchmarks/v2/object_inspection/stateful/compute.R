# Offline substitute's calculation. The independently joined oracle is separate.
calculate <- function() {
  w <- if (is.data.frame(weights)) setNames(weights$weight,weights$feature) else weights
  stopifnot(setequal(rownames(counts),names(w)), setequal(colnames(counts),rownames(meta)))
  v <- setNames(as.numeric(crossprod(w[rownames(counts)],as.matrix(counts))),colnames(counts))
  g <- meta[names(v),"group"]
  a <- mean(v[g=="control"]); b <- mean(v[g=="treated"])
  list(scores=as.list(v),control_mean=a,treated_mean=b,contrast=b-a)
}
