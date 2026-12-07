counts <- counts[c("f2","f1"), c("c3","c4","c1","c2")]
meta <- meta[c("c2","c3","c4","c1"), , drop=FALSE]
meta$group <- as.character(meta$group)
meta["c3","group"] <- "treated"
weights <- setNames(c(4,1), c("f2","f1"))
stop("Synthetic laboratory revision interrupted after assignments")
