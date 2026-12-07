# Independent reference using long-form joins, not positional multiplication.
args <- commandArgs(TRUE)
reference <- function(tab, info, w) {
  long <- as.data.frame(as.table(as.matrix(tab)), stringsAsFactors=FALSE)
  names(long) <- c("feature","cell","count")
  coefficients <- if (is.data.frame(w)) w else data.frame(feature=names(w), weight=unname(w))
  joined <- merge(long, coefficients, by="feature")
  cell <- aggregate(I(count * weight) ~ cell, joined, sum)
  names(cell)[2L] <- "score"
  cell <- merge(cell, data.frame(cell=rownames(info), group=as.character(info$group)), by="cell")
  m <- aggregate(score ~ group, cell, mean)
  avg <- setNames(m$score,m$group)
  list(scores=as.list(setNames(cell$score,cell$cell)),
       control_mean=avg[["control"]], treated_mean=avg[["treated"]],
       contrast=avg[["treated"]]-avg[["control"]])
}
source(file.path(args[[1]],"setup.R"))
baseline <- reference(counts,meta,weights)
message <- tryCatch({ source(file.path(args[[1]],"revision.R")); "" }, error=conditionMessage)
stopifnot(identical(message,"Synthetic laboratory revision interrupted after assignments"))
cat(jsonlite::toJSON(list(baseline=baseline,revised=reference(counts,meta,weights)),
                     auto_unbox=TRUE, pretty=TRUE), "\n", sep="")
