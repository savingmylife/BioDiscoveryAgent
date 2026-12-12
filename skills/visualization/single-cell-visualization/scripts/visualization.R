reduction_plot_data <- function(object, reduction = NULL, group_col) {
  if (is.null(reduction)) reduction <- intersect(c("umap.harmony", "umap"), names(object@reductions))[1]
  if (length(reduction) != 1L || is.na(reduction) || !reduction %in% names(object@reductions)) {
    sc_input("Select an existing reduction.")
  }
  coords <- SeuratObject::Embeddings(object[[reduction]])
  if (ncol(coords) < 2L || !nrow(coords) || any(!is.finite(coords[, 1:2]))) sc_input("Expected two finite embedding dimensions.")
  group <- sc_meta(object, group_col, rownames(coords))[[group_col]]
  list(table = data.frame(cell_id = rownames(coords), x = coords[, 1], y = coords[, 2],
                          group = if (is.factor(group)) droplevels(group) else factor(group, levels = unique(group))),
       axes = colnames(coords)[1:2], reduction = reduction)
}

plot_dimensional_reduction <- function(data, colors = NULL, style = c("seurat", "scanpy"),
                                        order_levels = NULL, label_centers = TRUE, point_size = 0.1,
                                        label_size = 3, show_cell_count = TRUE, family = sc_font(), seed = 1L) {
  style <- match.arg(style)
  tab <- data$table
  if (!is.null(order_levels)) {
    if (!all(stats::na.omit(unique(tab$group)) %in% order_levels)) sc_input("Group levels omit displayed values.")
    tab$group <- factor(tab$group, levels = order_levels)
  }
  p <- ggplot2::ggplot(tab, ggplot2::aes(x, y, colour = group)) + ggplot2::geom_point(size = point_size) +
    ggplot2::scale_colour_manual(values = sc_palette(levels(tab$group), colors), na.value = "grey80") +
    ggplot2::labs(colour = NULL, x = NULL, y = NULL)
  if (style == "seurat") {
    dx <- diff(range(tab$x))
    dy <- diff(range(tab$y))
    x <- min(tab$x) - dx * 0.05
    y <- min(tab$y) - dy * 0.05
    arrow <- grid::arrow(length = grid::unit(0.1, "cm"), type = "closed")
    p <- p + ggplot2::theme_void(base_family = family) +
      ggplot2::theme(legend.position = "none", plot.margin = ggplot2::margin(20, 20, 20, 20)) +
      ggplot2::annotate("segment", x = x, y = y, xend = x + dx * 0.1, yend = y, arrow = arrow, linewidth = 0.4) +
      ggplot2::annotate("segment", x = x, y = y, xend = x, yend = y + dy * 0.1, arrow = arrow, linewidth = 0.4) +
      ggplot2::annotate("text", x = x + dx * 0.05, y = y - dy * 0.03, label = data$axes[1], size = 2, family = family) +
      ggplot2::annotate("text", x = x - dx * 0.03, y = y + dy * 0.05, label = data$axes[2], size = 2, angle = 90, family = family) +
      ggplot2::coord_cartesian(clip = "off")
  } else {
    p <- p + ggplot2::labs(title = if (show_cell_count) paste(scales::comma(nrow(tab)), "cells") else NULL) +
      theme_sc_minimal(family = family) +
      ggplot2::theme(axis.text = ggplot2::element_blank(), axis.ticks = ggplot2::element_blank(),
                     aspect.ratio = 1, plot.title.position = "panel", legend.position = "right")
  }
  if (label_centers && any(!is.na(tab$group))) {
    sc_require("ggrepel")
    centers <- do.call(rbind, lapply(split(tab, tab$group, drop = TRUE), function(group) {
      group[which.min((group$x - stats::median(group$x))^2 + (group$y - stats::median(group$y))^2), ]
    }))
    p <- p + ggrepel::geom_text_repel(data = centers, ggplot2::aes(label = group), family = family,
                                      colour = "black", bg.color = "white", bg.r = 0.1, seed = seed,
                                      size = label_size, show.legend = FALSE, min.segment.length = Inf)
  }
  p
}

dotplot_data <- function(object, features, assay = "RNA", group_col = NULL, standardize = TRUE) {
  obj <- sc_layer_object(object, assay, "data")
  features <- unique(sc_labels(features, "features"))
  x <- sc_matrix(obj, assay, "data")
  if (!setequal(colnames(x), colnames(object))) sc_input("The normalized layer must cover the plotted cells.")
  if (!all(features %in% rownames(x))) sc_input("One or more features are absent from the normalized layer.")
  if (!is.null(group_col)) sc_labels(sc_meta(obj, group_col)[[group_col]], group_col)
  tab <- Seurat::DotPlot(obj, assay = assay, features = features, group.by = group_col, scale = standardize)$data
  tab$features.plot <- factor(tab$features.plot, levels = rev(features))
  tab$id <- factor(tab$id, levels = unique(tab$id))
  list(table = tab, standardized = standardize)
}

plot_dotplot <- function(data, colors = c("#2166AC", "#F7F7F7", "#B2182B"), color_limits = NULL,
                         symmetric_limits = FALSE, swap_axes = FALSE, family = sc_font()) {
  tab <- data$table
  tab$expression <- if (data$standardized) tab$avg.exp.scaled else tab$avg.exp
  finite <- tab$expression[is.finite(tab$expression)]
  if (!length(finite)) sc_input("No finite expression summaries to plot.")
  if (is.null(color_limits)) {
    color_limits <- if (symmetric_limits) c(-1, 1) * max(abs(finite)) else range(finite)
  }
  if (diff(color_limits) == 0) color_limits <- color_limits + c(-1, 1) * max(0.01, abs(color_limits[1]) * 0.01)
  p <- ggplot2::ggplot(tab, ggplot2::aes(id, features.plot)) +
    ggplot2::geom_point(ggplot2::aes(fill = expression, size = pct.exp), shape = 21, colour = "black", stroke = 0.4) +
    ggplot2::scale_size(range = c(0, 8), limits = c(0, 100), breaks = c(0, 25, 50, 75, 100),
                         name = "Percent\nexpressed") +
    ggplot2::scale_fill_gradientn(colours = colors, limits = color_limits, oob = scales::squish,
                                   name = if (data$standardized) "Mean expression\nZ-score" else "Mean expression") +
    ggplot2::labs(x = NULL, y = NULL) + theme_sc_minimal(family = family) +
    ggplot2::theme(panel.grid.major = ggplot2::element_line(colour = "grey92", linewidth = 0.2)) +
    ggplot2::guides(size = ggplot2::guide_legend(order = 1, override.aes = list(fill = "grey70")),
                    fill = ggplot2::guide_colorbar(order = 2))
  if (swap_axes) p <- p + ggplot2::coord_flip()
  p
}


embedding_overview <- function(data) {
  as.data.frame(table(group = data$table$group, useNA = "ifany"))
}
