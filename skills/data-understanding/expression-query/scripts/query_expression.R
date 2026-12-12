#!/usr/bin/env Rscript
query_sc_expression <- function(obj, q) {
  if (!is.list(q) || (length(q) && is.null(names(q))) || anyDuplicated(names(q))) sc_input("Expected a named query list.")
  if (!inherits(obj, "Seurat")) sc_input("Expected a Seurat object.")
  md <- obj[[]]
  if (anyDuplicated(rownames(md))) sc_input("Duplicate cell IDs.")
  if(any(!names(q)%in%c('assay','layer','genes','filters','group_by'))) stop('Unknown query field')
  if(!sc_scalar(q$assay)||!q$assay%in%SeuratObject::Assays(obj)) stop('Explicit valid assay required')
  if(!sc_scalar(q$layer)||!q$layer%in%SeuratObject::Layers(obj[[q$assay]])) stop('Explicit exact layer required')
  if(!sc_strings(q$genes)||!length(q$genes)||length(q$genes)>200L) stop('Provide 1-200 unique gene identifiers')
  m <- SeuratObject::LayerData(obj[[q$assay]],layer=q$layer)
  if(!is.matrix(m)&&!inherits(m,'dgCMatrix')) stop('Unsupported matrix backend')
  if(is.null(rownames(m))||is.null(colnames(m))||anyDuplicated(rownames(m))||anyDuplicated(colnames(m))) stop('Invalid matrix identifiers')
  selected <- rownames(md)[sc_select_cells(md,q$filters)]
  cells <- intersect(selected,colnames(m)); if(!length(cells)) stop('No selected cells in layer')
  genes <- intersect(q$genes,rownames(m)); if(!length(genes)) stop('No requested genes found')
  md <- md[cells,,drop=FALSE]; g <- sc_groups(md,q$group_by)
  if(length(g)*length(genes)>100000) stop('Too many output rows; narrow query')
  rows <- lapply(g,function(ix){
   z <- m[genes,cells[ix],drop=FALSE]
   if(any(!is.finite(if(inherits(z,'dgCMatrix')) z@x else z))) stop('Nonfinite expression values')
   avg <- if(inherits(z,'dgCMatrix')) Matrix::rowMeans(z) else rowMeans(z)
   pos <- if(inherits(z,'dgCMatrix')) Matrix::rowSums(z>0) else rowSums(z>0)
   d <- data.frame(gene=genes,n_cells=length(ix),mean_value=as.numeric(avg),fraction_positive=as.numeric(pos)/length(ix))
   if(length(q$group_by)) d <- cbind(md[rep(ix[1],length(genes)),q$group_by,drop=FALSE],d)
   d
  })
  tab <- do.call(rbind,rows)
  list(status=if(length(setdiff(q$genes,genes))||length(setdiff(selected,cells))) 'partial' else 'success',query=q,n_selected=length(selected),n_layer_cells=length(cells),missing_genes=as.list(setdiff(q$genes,genes)),n_excluded_layer_cells=length(setdiff(selected,cells)),n_groups=length(g),preview=utils::head(tab,30),tables=list(expression_summary = tab),artifacts=list('expression_summary.tsv'),warnings=list('Descriptive values on the specified layer; positive fraction is not necessarily detection rate.'))

}

expression_query_rows <- function(result, table = "expression_summary", limit = 20L) {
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
  result <- tryCatch(query_sc_expression(readRDS(args[1]), jsonlite::fromJSON(args[3])),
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


plot_expression_query <- function(result, group_col, family = sc_font()) {
  tab <- result$tables$expression_summary
  if (!group_col %in% names(tab) || anyDuplicated(tab[c(group_col, "gene")])) {
    sc_input("Use one group column for a plot with one row per gene and group.")
  }
  ggplot2::ggplot(tab, ggplot2::aes(.data[[group_col]], gene, size = fraction_positive, colour = mean_value)) +
    ggplot2::geom_point() + ggplot2::scale_colour_viridis_c() + theme_sc_minimal(family = family) +
    ggplot2::labs(x = group_col, y = NULL, colour = "Mean layer value", size = "Fraction > 0")
}
