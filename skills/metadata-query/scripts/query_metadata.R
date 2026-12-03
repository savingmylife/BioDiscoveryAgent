#!/usr/bin/env Rscript
args <- commandArgs(trailingOnly=TRUE)
if(length(args)!=3L) stop('Usage: Rscript script.R input.rds output_dir query.json')
for(p in c('SeuratObject','Matrix','jsonlite')) if(!requireNamespace(p,quietly=TRUE)) stop('Missing package: ',p)
out <- args[2]; dir.create(out,recursive=TRUE,showWarnings=FALSE)
if(length(list.files(out,all.files=TRUE,no..=TRUE))) stop('Output directory must be empty')
scalar <- function(x) is.character(x)&&length(x)==1L&&!is.na(x)&&nzchar(x)
strings <- function(x) is.character(x)&&all(!is.na(x))&&all(nzchar(x))&&!anyDuplicated(x)
write_tsv <- function(x,n) write.table(x,file.path(out,n),sep='\t',row.names=FALSE,quote=TRUE,na='NA')
select_cells <- function(md,filters){
 keep <- rep(TRUE,nrow(md))
 if(is.null(filters)) return(keep)
 if(!is.list(filters)||is.null(names(filters))||anyDuplicated(names(filters))||any(!names(filters)%in%names(md))) stop('Invalid filters')
 for(n in names(filters)){
  v <- filters[[n]]; if(!is.atomic(v)||!length(v)||anyNA(v)) stop('Filter values must be nonempty and nonmissing')
  keep <- keep & !is.na(md[[n]]) & as.character(md[[n]]) %in% as.character(v)
 }; keep
}
groups <- function(md,cols){
 if(is.null(cols)||!length(cols)) return(list(all=seq_len(nrow(md))))
 if(!strings(cols)||any(!cols%in%names(md))) stop('Invalid group_by')
 if(anyNA(md[,cols,drop=FALSE])) stop('Missing grouping values; filter or resolve explicitly')
 keys <- do.call(paste,c(lapply(md[,cols,drop=FALSE],function(x) match(x,unique(x))),sep=':'))
 split(seq_len(nrow(md)),keys)
}
result <- tryCatch({
 q <- jsonlite::fromJSON(args[3]); if(!is.list(q)||is.null(names(q))) stop('Expected JSON object')
 obj <- readRDS(args[1]); if(!inherits(obj,'Seurat')) stop('Expected Seurat object')
 md <- obj[[]]; if(anyDuplicated(rownames(md))) stop('Duplicate cell IDs')

 if(any(!names(q)%in%c('filters','group_by','numeric_columns'))) stop('Unknown query field')
 md <- md[select_cells(md,q$filters),,drop=FALSE]; if(!nrow(md)) stop('No matching cells')
 cols <- q$numeric_columns
 if(length(cols)&&(!strings(cols)||any(!cols%in%names(md))||any(!vapply(md[,cols,drop=FALSE],is.numeric,TRUE)))) stop('Invalid numeric_columns')
 g <- groups(md,q$group_by); if(length(g)>100000) stop('Too many groups')
 tab <- do.call(rbind,lapply(g,function(ix){
  d <- data.frame(n_cells=length(ix),fraction_selected=length(ix)/nrow(md))
  if(length(q$group_by)) d <- cbind(md[ix[1],q$group_by,drop=FALSE],d)
  d
 })); write_tsv(tab,'group_summary.tsv')
 artifacts <- list('group_summary.tsv')
 if(length(cols)){
  if(length(g)*length(cols)>100000) stop('Too many numeric summary rows')
  num <- do.call(rbind,lapply(g,function(ix) do.call(rbind,lapply(cols,function(n){
   x <- md[[n]][ix]; y <- x[is.finite(x)]
   d <- data.frame(column=n,n_finite=length(y),n_missing=sum(is.na(x)),n_infinite=sum(is.infinite(x)),mean=if(length(y)) mean(y) else NA_real_,median=if(length(y)) median(y) else NA_real_,sd=if(length(y)>1) sd(y) else NA_real_)
   if(length(q$group_by)) d <- cbind(md[ix[1],q$group_by,drop=FALSE],d)
   d
  }))))
  write_tsv(num,'numeric_summary.tsv'); artifacts <- c(artifacts,list('numeric_summary.tsv'))
 }
 list(status='success',query=q,n_selected=nrow(md),n_groups=length(g),preview=utils::head(tab,30),artifacts=artifacts,warnings=list('Fractions use all selected cells as denominator; absent combinations are not emitted. Cells are not biological replicates.'))

},error=function(e) list(status='failed',error=conditionMessage(e)))
result$schema_version <- '1.0'
result$provenance <- list(input=args[1],query_file=args[3],R=R.version.string,packages=as.list(setNames(vapply(c('SeuratObject','Matrix','jsonlite'),function(p) as.character(packageVersion(p)),''),c('SeuratObject','Matrix','jsonlite'))))
jsonlite::write_json(result,file.path(out,'result.json'),auto_unbox=TRUE,pretty=TRUE,na='null',null='null')
if(identical(result$status,'failed')) quit(status=1L)
