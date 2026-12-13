#!/usr/bin/env Rscript
profile_sc_dataset <- function(obj, mapping = list()) {
  if (!inherits(obj, "Seurat")) sc_input("Expected a Seurat object.")
  md <- obj[[]]
  tables <- list()
  warnings <- character()
  write_table <- function(x, name) tables[[name]] <<- x
  warn <- function(message) warnings <<- c(warnings, message)
  profile <- list(schema_version = "1.0", status = "failed")
  roles <- c('donor','sample','group','cell_type','batch','time')
  if(length(mapping) && (is.null(names(mapping)) || anyDuplicated(names(mapping)) || any(!names(mapping)%in%roles) || any(!vapply(mapping,function(x) is.character(x)&&length(x)==1L&&x%in%names(md),TRUE)))) stop('Invalid metadata mapping. Use donor, sample, group, cell_type, batch or time as keys and existing metadata column names as values. Omit mapping to inspect available columns.')
  profile$dataset <- list(n_cells=ncol(obj),n_features_default_assay=nrow(obj),assays=SeuratObject::Assays(obj),reductions=SeuratObject::Reductions(obj),images=names(obj@images),duplicate_cells=sum(duplicated(colnames(obj))),duplicate_default_features=sum(duplicated(rownames(obj))))
  profile$confirmed_metadata <- mapping
  profile$unresolved_roles <- setdiff(roles,names(mapping))
  meta <- lapply(names(md),function(n){
    x <- md[[n]]; y <- x[!is.na(x)]; k <- length(unique(y))
    q <- if(is.numeric(y)&&any(is.finite(y))) as.list(stats::quantile(y[is.finite(y)],c(0,.25,.5,.75,1),names=TRUE)) else NULL
    list(column=n,type=paste(class(x),collapse='/'),unique_nonmissing=k,missing=sum(is.na(x)),quantiles=q,frequencies=if(k<=30L) as.list(table(y)) else NULL)
  })
  profile$metadata <- meta
  write_table(do.call(rbind,lapply(meta,function(x) data.frame(column=x$column,type=x$type,unique_nonmissing=x$unique_nonmissing,missing=x$missing))), 'metadata_summary.tsv')
  mats <- list()
  for(a in SeuratObject::Assays(obj)) for(l in SeuratObject::Layers(obj[[a]])) {
    key <- paste(a,l,sep='/')
    mats[[key]] <- tryCatch({
      m <- SeuratObject::LayerData(obj[[a]],layer=l)
      sparse <- inherits(m,'sparseMatrix')
      if(sparse && !inherits(m,'dgCMatrix')) stop('Unsupported sparse class; no implicit conversion')
      if(!sparse && !is.matrix(m)) stop('Unsupported matrix backend')
      v <- if(sparse) m@x else m
      total <- as.double(nrow(m))*ncol(m); implicit <- if(sparse) total-length(v) else 0
      finite <- is.finite(v); z <- v[finite]; nf <- sum(!finite)
      lo <- if(length(z)||implicit>0) min(c(z,if(implicit>0) 0)) else NA_real_
      hi <- if(length(z)||implicit>0) max(c(z,if(implicit>0) 0)) else NA_real_
      integer_n <- sum(abs(z-round(z))<=1e-8)+implicit
      list(status='success',n_features=nrow(m),n_cells=ncol(m),class=class(m)[1],zero_fraction=if(total>0)(sum(z==0)+implicit)/total else NA_real_,nonfinite=nf,min=lo,max=hi,integer_fraction=if(total>nf)integer_n/(total-nf) else NA_real_,characteristics=if(nf>0||total==0) 'invalid' else if(lo<0) 'signed_continuous' else if(integer_n==total) 'count_like' else 'nonnegative_continuous',provenance='unverified')
    },error=function(e){warn(paste(key,conditionMessage(e)));list(status='not_assessed',reason=conditionMessage(e))})
  }
  profile$matrix_profiles <- mats
  if(length(mats)) write_table(do.call(rbind,lapply(names(mats),function(k){x<-mats[[k]]; data.frame(matrix=k,status=x$status,n_features=if(is.null(x$n_features)) NA else x$n_features,n_cells=if(is.null(x$n_cells)) NA else x$n_cells,characteristics=if(is.null(x$characteristics)) NA else x$characteristics)})), 'matrix_summary.tsv')
  getrole <- function(r) as.character(md[[mapping[[r]]]])
  pairs <- list(c('donor','group'),c('sample','donor'),c('group','batch'),c('sample','cell_type'),c('donor','cell_type'),c('group','cell_type'))
  profile$design <- list()
  for(pair in pairs) if(all(pair%in%names(mapping))) {
    x <- getrole(pair[1]); y <- getrole(pair[2]); ok <- !is.na(x)&!is.na(y)
    tab <- table(x[ok],y[ok]); df <- as.data.frame(tab,stringsAsFactors=FALSE); names(df)<-c(pair,'n_cells')
    if(pair[2]=='cell_type') {den <- rowSums(tab); df$proportion <- if(nrow(df)) df$n_cells/as.numeric(den[match(df[[pair[1]]],rownames(tab))]) else numeric()}
    nm <- paste(pair,collapse='_'); write_table(df,paste0(nm,'.tsv'))
    profile$design[[nm]] <- list(excluded_missing=sum(!ok),artifact=paste0(nm,'.tsv'))
    if(nm=='donor_group') {profile$design$donors_per_group <- as.list(colSums(tab>0)); profile$design$donors_in_multiple_groups <- sum(rowSums(tab>0)>1); profile$design$pairing <- 'requires_confirmation'}
  }
  for(r in intersect(c('donor','sample','cell_type'),names(mapping))) {t<-table(getrole(r)); write_table(data.frame(level=names(t),n_cells=as.integer(t)),paste0(r,'_summary.tsv'))}
  profile$analysis_prerequisites <- list(donor_level_de=list(status='requires_confirmation',missing_roles=setdiff(c('donor','group','cell_type'),names(mapping)),raw_counts='unverified'),differential_abundance=list(status=if(all(c('donor','group','cell_type')%in%names(mapping))) 'requires_design_review' else 'prerequisites_missing'),spatial=list(status=if(length(obj@images)) 'requires_confirmation' else 'not_assessed'))
  profile$tables <- tables
  profile$status <- if(length(warnings)) 'partial' else 'success'

  profile$warnings <- as.list(warnings)
  profile$artifacts <- as.list(names(tables))
  profile
}

dataset_profile_rows <- function(result, table = "metadata_summary.tsv", limit = 20L) {
  if (!table %in% names(result$tables)) sc_input("Unknown dataset profile table.")
  sc_top(result$tables[[table]], limit = limit)
}

plot_dataset_missingness <- function(result, limit = 20L, family = sc_font()) {
  tab <- dataset_profile_rows(result, limit = NULL)
  tab <- sc_top(tab, order(-tab$missing), limit)
  ggplot2::ggplot(tab, ggplot2::aes(stats::reorder(column, missing), missing)) +
    ggplot2::geom_col() + ggplot2::coord_flip() + ggplot2::labs(x = NULL, y = "Cells with missing metadata") +
    theme_sc_minimal(family = family)
}

if (sys.nframe() == 0L) {
  args <- commandArgs(trailingOnly = TRUE)
  if (length(args) < 2L || length(args) > 3L) stop("Usage: Rscript profile_dataset.R input.rds output_dir [mapping.json]")
  entry <- sub("^--file=", "", grep("^--file=", commandArgs(), value = TRUE)[1])
  root <- dirname(dirname(dirname(normalizePath(entry, mustWork = TRUE))))
  common <- file.path(root, "single-cell-visualization/scripts/common.R")
  if (!file.exists(common)) common <- file.path(root, "../visualization/single-cell-visualization/scripts/common.R")
  source(common)
  for (p in c("SeuratObject", "Matrix", "jsonlite")) sc_require(p)
  input <- normalizePath(args[1], mustWork = TRUE)
  out <- args[2]
  dir.create(out, recursive = TRUE, showWarnings = FALSE)
  if (length(list.files(out, all.files = TRUE, no.. = TRUE))) stop("Output directory must be empty")
  result <- tryCatch(profile_sc_dataset(readRDS(input), if (length(args) == 3L)
                      jsonlite::fromJSON(args[3], simplifyVector = FALSE) else list()),
                     error = function(e) list(schema_version = "1.0", status = "failed", error = conditionMessage(e)))
  for (name in names(result$tables)) {
    utils::write.table(result$tables[[name]], file.path(out, name), sep = "\t", row.names = FALSE,
                       quote = TRUE, na = "NA")
  }
  result$tables <- NULL
  result$provenance <- list(input = input, R = R.version.string, packages = as.list(setNames(
    vapply(c("SeuratObject", "Matrix", "jsonlite"), function(p) as.character(packageVersion(p)), ""),
    c("SeuratObject", "Matrix", "jsonlite"))))
  jsonlite::write_json(result, file.path(out, "dataset_profile.json"), auto_unbox = TRUE, pretty = TRUE,
                       na = "null", null = "null")
  if (result$status == "failed") quit(status = 1L)
}
