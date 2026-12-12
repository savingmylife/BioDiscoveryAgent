abundance_inputs <- function(composition, reference, target, paired = FALSE) {
  tab <- composition$table
  if (!is.data.frame(tab) || !"relative_freq" %in% names(tab) || anyNA(tab$sample) ||
      length(reference) != 1L || length(target) != 1L || anyNA(c(reference,target)) ||
      identical(reference, target) || !all(c(reference, target) %in% tab$group)) {
    sc_input("Supply sample-level cell_composition() and two distinct observed groups.")
  }
  tab <- tab[tab$group %in% c(reference,target), , drop = FALSE]
  samples <- unique(tab[c("group","sample")])
  samples$condition <- factor(ifelse(samples$group == target,"target","reference"),
                               levels = c("reference","target"))
  unit_counts <- table(samples$sample,samples$condition)
  if (any(colSums(unit_counts > 0) < 2L) ||
      (paired && any(unit_counts != 1L)) || (!paired && any(rowSums(unit_counts) > 1L))) {
    sc_input("Supply at least two units per condition. Paired units must have exactly one sample in each condition.")
  }
  keys <- match(tab$group,c(reference,target)) + 2L * match(tab$sample,unique(samples$sample))
  sample_keys <- match(samples$group,c(reference,target)) + 2L * match(samples$sample,unique(samples$sample))
  types <- unique(as.character(tab$cell_type))
  proportions <- matrix(NA_real_,length(types),nrow(samples),dimnames=list(types,paste0("S",seq_len(nrow(samples)))))
  coordinates <- cbind(match(tab$cell_type,types),match(keys,sample_keys))
  if (anyDuplicated(as.data.frame(coordinates))) sc_input("More than one proportion per sample and type.")
  proportions[coordinates] <- tab$relative_freq
  if (any(!is.finite(proportions)) || any(proportions < 0 | proportions > 1) ||
      any(abs(colSums(proportions)-1) > 1e-8)) sc_input("Use complete proportions with one denominator per sample.")
  samples$unit <- factor(samples$sample)
  rownames(samples) <- colnames(proportions)
  design <- stats::model.matrix(if (paired) ~unit+condition else ~condition,samples)
  if (qr(design)$rank != ncol(design) || nrow(design) <= ncol(design)) sc_input("Design has no residual degrees of freedom.")
  list(table = tab, samples = samples, coordinates = coordinates, proportions = proportions, design = design)
}

fit_differential_abundance <- function(composition, reference, target, paired = FALSE) {
  input <- abundance_inputs(composition, reference, target, paired)
  samples <- input$samples
  proportions <- input$proportions
  design <- input$design
  types <- rownames(proportions)
  sc_require("limma")
  transformed <- asin(sqrt(proportions))
  keep <- apply(transformed,1,function(row) stats::var(row)>0)
  result <- data.frame(cell_type=types,reference_mean=rowMeans(proportions[,samples$condition=="reference",drop=FALSE]),
                        target_mean=rowMeans(proportions[,samples$condition=="target",drop=FALSE]), tested=keep,
                        transformed_effect=NA_real_,p_value=NA_real_,FDR=NA_real_)
  result$difference <- result$target_mean-result$reference_mean
  fit <- NULL
  if (any(keep)) {
    fit <- limma::eBayes(limma::lmFit(transformed[keep,,drop=FALSE],design))
    coef <- match("conditiontarget",colnames(design))
    result$transformed_effect[keep] <- fit$coefficients[,coef]
    result$p_value[keep] <- fit$p.value[,coef]
    result$FDR[keep] <- stats::p.adjust(result$p_value[keep],"BH")
  }
  list(table=result,fit=fit,samples=samples,proportions=proportions,design=design,
       reference=reference,target=target,paired=paired)
}
abundance_results <- function(result, cell_types=NULL, max_fdr=NULL, limit=20L) {
  tab <- result$table
  if (!is.null(cell_types)) tab <- tab[tab$cell_type %in% cell_types,,drop=FALSE]
  if (!is.null(max_fdr)) tab <- tab[which(tab$FDR <= max_fdr),,drop=FALSE]
  sc_top(tab,order(tab$FDR,-abs(tab$difference)),limit)
}
plot_abundance <- function(result, cell_type, family=sc_font()) {
  if (!cell_type %in% rownames(result$proportions)) sc_input("Unknown cell type.")
  tab <- data.frame(result$samples, proportion=result$proportions[cell_type,])
  ggplot2::ggplot(tab,ggplot2::aes(condition,proportion)) +
    ggplot2::geom_point() + ggplot2::scale_x_discrete(labels=c(reference=result$reference,target=result$target)) +
    ggplot2::scale_y_continuous(labels=scales::percent) +
    ggplot2::labs(x=NULL,y="Fraction within sample",title=cell_type) + theme_sc_minimal(family=family)
}
