cell_composition <- function(object, group_col, cell_type_col, sample_col = NULL, group_order = NULL,
                             cell_type_order = NULL) {
  md <- sc_meta(object, unique(c(group_col, cell_type_col, sample_col)))
  valid <- stats::complete.cases(md)
  if (!any(valid)) sc_input("No cells have all requested annotations.")
  md <- md[valid, , drop = FALSE]
  groups <- sc_labels(md[[group_col]], group_col)
  types <- sc_labels(md[[cell_type_col]], cell_type_col)
  if (is.null(group_order)) group_order <- unique(groups)
  if (is.null(cell_type_order)) cell_type_order <- unique(types)
  if (anyNA(group_order) || anyNA(cell_type_order) || anyDuplicated(group_order) || anyDuplicated(cell_type_order) ||
      !all(groups %in% group_order) || !all(types %in% cell_type_order)) sc_input("Supply unique levels covering observed values.")
  group <- factor(groups, levels = group_order)
  type <- factor(types, levels = cell_type_order)
  sample <- if (is.null(sample_col)) rep(NA_character_, length(group)) else sc_labels(md[[sample_col]], sample_col)
  strata <- unique(data.frame(group, sample, stringsAsFactors = FALSE))
  tables <- lapply(seq_len(nrow(strata)), function(i) {
    selected <- group == strata$group[i]
    if (!is.null(sample_col)) selected <- selected & sample == strata$sample[i]
    n <- as.integer(table(type[selected]))
    data.frame(group = strata$group[i], sample = strata$sample[i], cell_type = factor(cell_type_order, levels = cell_type_order),
               n = n, total = sum(n), relative_freq = n / sum(n))
  })
  list(status = "ok", table = do.call(rbind, tables), omitted_cells = sum(!valid),
       denominator = if (is.null(sample_col)) "group" else "group × sample")
}

plot_cell_type_sankey <- function(composition, colors = "hue", flow = TRUE, family = sc_font()) {
  tab <- composition$table
  if (any(!is.na(tab$sample))) sc_input("Use a group-level composition table for the Sankey; sample strata have different denominators.")
  graph <- ggplot2::ggplot(tab, ggplot2::aes(x = group, y = relative_freq, fill = cell_type))
  if (flow) {
    sc_require("ggalluvial")
    graph <- graph + ggalluvial::geom_flow(ggplot2::aes(stratum = cell_type, alluvium = cell_type),
                                            width = 0.5, alpha = 0.8, colour = "black", linewidth = 0.3)
  }
  graph + ggplot2::geom_col(width = 0.5, colour = "black", linewidth = 0.25) +
    ggplot2::scale_fill_manual(values = sc_palette(levels(tab$cell_type), colors)) +
    ggplot2::scale_y_continuous(expand = c(0, 0), labels = scales::percent) +
    ggplot2::labs(x = NULL, y = "Relative proportion", fill = "Cell type") +
    theme_sc_minimal(14, family) +
    ggplot2::theme(panel.border = ggplot2::element_blank(), axis.ticks = ggplot2::element_blank(),
                   axis.text.y = ggplot2::element_blank(),
                   axis.text.x = ggplot2::element_text(face = "bold"), legend.position = "right")
}
