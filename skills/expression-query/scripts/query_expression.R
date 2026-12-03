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

 if(any(!names(q)%in%c('assay','layer','genes','filters','group_by'))) stop('Unknown query field')
 if(!scalar(q$assay)||!q$assay%in%SeuratObject::Assays(obj)) stop('Explicit valid assay required')
 if(!scalar(q$layer)||!q$layer%in%SeuratObject::Layers(obj[[q$assay]])) stop('Explicit exact layer required')
 if(!strings(q$genes)||!length(q$genes)||length(q$genes)>200L) stop('Provide 1-200 unique gene identifiers')
 m <- SeuratObject::LayerData(obj[[q$assay]],layer=q$layer)
 if(!is.matrix(m)&&!inherits(m,'dgCMatrix')) stop('Unsupported matrix backend')
 if(is.null(rownames(m))||is.null(colnames(m))||anyDuplicated(rownames(m))||anyDuplicated(colnames(m))) stop('Invalid matrix identifiers')
 selected <- rownames(md)[select_cells(md,q$filters)]
 cells <- intersect(selected,colnames(m)); if(!length(cells)) stop('No selected cells in layer')
 genes <- intersect(q$genes,rownames(m)); if(!length(genes)) stop('No requested genes found')
 md <- md[cells,,drop=FALSE]; g <- groups(md,q$group_by)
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
 tab <- do.call(rbind,rows); write_tsv(tab,'expression_summary.tsv')
 list(status=if(length(setdiff(q$genes,genes))||length(setdiff(selected,cells))) 'partial' else 'success',query=q,n_selected=length(selected),n_layer_cells=length(cells),missing_genes=as.list(setdiff(q$genes,genes)),n_excluded_layer_cells=length(setdiff(selected,cells)),n_groups=length(g),preview=utils::head(tab,30),artifacts=list('expression_summary.tsv'),warnings=list('Descriptive values on the specified layer; positive fraction is not necessarily detection rate.'))

},error=function(e) list(status='failed',error=conditionMessage(e)))
result$schema_version <- '1.0'
result$provenance <- list(input=args[1],query_file=args[3],R=R.version.string,packages=as.list(setNames(vapply(c('SeuratObject','Matrix','jsonlite'),function(p) as.character(packageVersion(p)),''),c('SeuratObject','Matrix','jsonlite'))))
jsonlite::write_json(result,file.path(out,'result.json'),auto_unbox=TRUE,pretty=TRUE,na='null',null='null')
if(identical(result$status,'failed')) quit(status=1L)
