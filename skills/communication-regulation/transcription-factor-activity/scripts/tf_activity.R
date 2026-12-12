estimate_tf_activity <- function(expression, regulon, min_targets=5L) {
  sc_check_matrix_ids(expression)
  sc_numeric_matrix(expression,nonnegative=FALSE)
  if (!is.data.frame(regulon) || !all(c("regulator","target","weight") %in% names(regulon)) ||
      !is.numeric(regulon$weight) || any(!is.finite(regulon$weight)) ||
      anyDuplicated(regulon[c("regulator","target")]) || nrow(expression)<3L || min_targets<2L) {
    sc_input("Use one finite signed weight per regulator-target pair and at least three measured features.")
  }
  sc_labels(regulon$regulator,"regulators")
  sc_labels(regulon$target,"targets")
  hits <- split(regulon[regulon$target %in% rownames(expression) & regulon$weight!=0,,drop=FALSE],
                factor(regulon$regulator[regulon$target %in% rownames(expression) & regulon$weight!=0],
                       levels=unique(regulon$regulator)))
  coverage <- lengths(lapply(hits,function(x) x$target))
  tf <- names(coverage)[coverage>=min_targets]
  if (!length(tf)) return(list(status="no_supported_regulators",table=data.frame(),coverage=coverage))
  n <- nrow(expression)
  variance <- Matrix::colSums(expression^2)-Matrix::colSums(expression)^2/n
  rows <- lapply(tf,function(id) {
    edge <- hits[[id]]
    w <- edge$weight
    xx <- sum(w^2)-sum(w)^2/n
    xy <- as.numeric(crossprod(w,as.matrix(expression[edge$target,,drop=FALSE]))) -
      sum(w)*Matrix::colSums(expression)/n
    residual <- pmax(variance-xy^2/xx,0)
    score <- xy/sqrt(xx*residual/(n-2))
    score[!is.finite(score)] <- NA_real_
    data.frame(regulator=id,sample=colnames(expression),n_targets=unname(coverage[id]),
               activity=score,p_value=2*stats::pt(-abs(score),df=n-2),row.names=NULL)
  })
  tab <- do.call(rbind,rows)
  tab$FDR <- ave(tab$p_value,tab$sample,FUN=function(x) stats::p.adjust(x,"BH"))
  list(status="ok",table=tab,coverage=coverage,regulon=regulon)
}
tf_activities <- function(result, regulators=NULL, samples=NULL, limit=20L) {
  tab <- result$table
  if (!nrow(tab)) return(tab)
  if (!is.null(regulators)) tab <- tab[tab$regulator %in% regulators,,drop=FALSE]
  if (!is.null(samples)) tab <- tab[tab$sample %in% samples,,drop=FALSE]
  sc_top(tab,order(-abs(tab$activity)),limit)
}
plot_tf_activity <- function(result, regulator, family=sc_font()) {
  tab <- tf_activities(result,regulators=regulator,limit=NULL)
  if (!nrow(tab)) sc_input("Choose a regulator with estimated activity.")
  ggplot2::ggplot(tab,ggplot2::aes(sample,activity)) + ggplot2::geom_col() +
    ggplot2::labs(title=regulator,x=NULL,y="Regulon coefficient t-statistic") + theme_sc_minimal(family=family)
}

summarize_tf_activity <- function(result, regulator, metadata = NULL, group_col = NULL, unit_col = NULL,
                                  reference = NULL, target = NULL, statistic = NULL, filters = NULL,
                                  limit = 20L) {
  native <- all(c("source", "condition", "statistic") %in% names(result$table))
  if (!sc_scalar(regulator)) sc_input("Choose one scored regulator.")
  if (native) {
    d <- result$table[result$table$source == regulator, , drop = FALSE]
    if (is.null(statistic) && length(unique(d$statistic)) > 1L) sc_input("Choose one native score statistic.")
    if (!is.null(statistic)) d <- d[d$statistic %in% statistic, , drop = FALSE]
    ids <- as.character(d$condition)
    values <- d$score
    targets <- result$network[result$network$source == regulator, c("target", "mor"), drop = FALSE]
    names(targets) <- c("target", "weight")
  } else {
    d <- result$table[result$table$regulator == regulator, , drop = FALSE]
    ids <- as.character(d$sample)
    values <- d$activity
    targets <- result$regulon[result$regulon$regulator == regulator, c("target", "weight"), drop = FALSE]
  }
  if (!length(ids) || !sc_strings(ids)) sc_input("Choose one scored statistic with unique profile IDs.")
  if (!is.null(filters)) {
    keep <- sc_select_cells(sc_query_metadata(ids, metadata, names(filters)), filters)
    ids <- ids[keep]
    values <- values[keep]
  }
  if (!length(ids)) sc_input("No profiles match the filters.")
  out <- sc_profile_summary(values, ids, metadata, group_col, unit_col, reference, target)
  targets$direction <- ifelse(targets$weight > 0, "positive", ifelse(targets$weight < 0, "negative", "zero"))
  out$targets <- sc_top(targets, order(-abs(targets$weight), targets$target), limit)
  out$target_rows <- nrow(targets)
  out$covered_targets <- unname(result$coverage[regulator])
  out$prior_targets <- if (native) unname(result$prior_targets[regulator]) else sum(targets$weight != 0)
  out$coverage_fraction <- if (length(out$prior_targets) && out$prior_targets > 0)
    as.numeric(out$covered_targets) / as.numeric(out$prior_targets) else NA_real_
  out$unit_rows <- NROW(out$units)
  if (!is.null(out$units)) out$units <- sc_top(out$units, limit = limit)
  out$group_rows <- nrow(out$summary)
  out$summary <- sc_top(out$summary, limit = limit)
  out$regulator <- regulator
  out$statistic <- if (native) unique(d$statistic) else "univariate_t"
  out
}

plot_tf_activity_summary <- function(result, family = sc_font()) {
  ggplot2::ggplot(result$summary, ggplot2::aes(group, median)) +
    ggplot2::geom_linerange(ggplot2::aes(ymin = q25, ymax = q75)) + ggplot2::geom_point() +
    ggplot2::labs(x = NULL, y = paste(result$regulator, result$statistic, "activity")) + theme_sc_minimal(family = family)
}
