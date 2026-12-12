#!/usr/bin/env Rscript
query_sc_metadata <- function(obj, q) {
  if (!is.list(q) || (length(q) && is.null(names(q))) || anyDuplicated(names(q))) sc_input("Expected a named query list.")
  if (!inherits(obj, "Seurat")) sc_input("Expected a Seurat object.")
  md <- obj[[]]
  if (anyDuplicated(rownames(md))) sc_input("Duplicate cell IDs.")
  if(any(!names(q)%in%c('filters','group_by','numeric_columns'))) stop('Unknown query field')
  md <- md[sc_select_cells(md,q$filters),,drop=FALSE]; if(!nrow(md)) stop('No matching cells')
  cols <- q$numeric_columns
  if(length(cols)&&(!sc_strings(cols)||any(!cols%in%names(md))||any(!vapply(md[,cols,drop=FALSE],is.numeric,TRUE)))) stop('Invalid numeric_columns')
  g <- sc_groups(md,q$group_by); if(length(g)>100000) stop('Too many groups')
  tab <- do.call(rbind,lapply(g,function(ix){
   d <- data.frame(n_cells=length(ix),fraction_selected=length(ix)/nrow(md))
   if(length(q$group_by)) d <- cbind(md[ix[1],q$group_by,drop=FALSE],d)
   d
  }))
  tables <- list(group_summary = tab)
  artifacts <- list('group_summary.tsv')
  if(length(cols)){
   if(length(g)*length(cols)>100000) stop('Too many numeric summary rows')
   num <- do.call(rbind,lapply(g,function(ix) do.call(rbind,lapply(cols,function(n){
    x <- md[[n]][ix]; y <- x[is.finite(x)]
    d <- data.frame(column=n,n_finite=length(y),n_missing=sum(is.na(x)),n_infinite=sum(is.infinite(x)),mean=if(length(y)) mean(y) else NA_real_,median=if(length(y)) median(y) else NA_real_,sd=if(length(y)>1) sd(y) else NA_real_)
    if(length(q$group_by)) d <- cbind(md[ix[1],q$group_by,drop=FALSE],d)
    d
   }))))
   tables$numeric_summary <- num; artifacts <- c(artifacts,list('numeric_summary.tsv'))
  }
  list(status='success',query=q,n_selected=nrow(md),n_groups=length(g),preview=utils::head(tab,30),tables=tables,artifacts=artifacts,warnings=list('Fractions use all selected cells as denominator; absent combinations are not emitted. Cells are not biological replicates.'))

}

metadata_query_rows <- function(result, table = "group_summary", limit = 20L) {
  tab <- result$tables[[table]]
  if (is.null(tab)) sc_input("Unknown query table.")
  sc_top(tab, limit = limit)
}

if (sys.nframe() == 0L) {
  args <- commandArgs(trailingOnly = TRUE)
  if (length(args) != 3L) stop("Usage: Rscript script.R input.rds output_dir query.json")
  entry <- sub("^--file=", "", grep("^--file=", commandArgs(), value = TRUE)[1])
  root <- dirname(dirname(dirname(normalizePath(entry, mustWork = TRUE))))
  common <- file.path(root, "single-cell-visualization/scripts/common.R")
  if (!file.exists(common)) common <- file.path(root, "../visualization/single-cell-visualization/scripts/common.R")
  source(common)
  for (p in c("SeuratObject", "Matrix", "jsonlite")) sc_require(p)
  out <- args[2]
  dir.create(out, recursive = TRUE, showWarnings = FALSE)
  if (length(list.files(out, all.files = TRUE, no.. = TRUE))) stop("Output directory must be empty")
  result <- tryCatch(query_sc_metadata(readRDS(args[1]), jsonlite::fromJSON(args[3])),
                     error = function(e) list(status = "failed", error = conditionMessage(e)))
  tables <- result$tables
  result$tables <- NULL
  for (table in names(tables)) {
    utils::write.table(tables[[table]], file.path(out, paste0(table, ".tsv")), sep = "\t",
                       row.names = FALSE, quote = TRUE, na = "NA")
  }
  result$schema_version <- "1.0"
  result$provenance <- list(input = args[1], query_file = args[3], R = R.version.string,
                            packages = as.list(setNames(vapply(c("SeuratObject", "Matrix", "jsonlite"),
                              function(p) as.character(packageVersion(p)), ""), c("SeuratObject", "Matrix", "jsonlite"))))
  jsonlite::write_json(result, file.path(out, "result.json"), auto_unbox = TRUE, pretty = TRUE,
                       na = "null", null = "null")
  if (result$status == "failed") quit(status = 1L)
}


plot_metadata_counts <- function(result, column, family = sc_font()) {
  tab <- result$tables$group_summary
  if (!column %in% names(tab) || anyDuplicated(tab[[column]])) {
    sc_input("Use a query grouped by one column for a count plot.")
  }
  ggplot2::ggplot(tab, ggplot2::aes(.data[[column]], n_cells)) + ggplot2::geom_col() +
    ggplot2::labs(x = column, y = "Selected cells") + theme_sc_minimal(family = family)
}
