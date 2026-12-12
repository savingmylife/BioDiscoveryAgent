# Optional views for Monocle results. The fit functions live in monocle_trajectory.R.
monocle_pseudotime_cells <- function(result, cells = NULL, limit = 20L) {
  tab <- result$cells
  if (!is.null(result$table)) {
    tab <- result$table[c("cell_id", "pseudotime", "state")]
    if (identical(result$method, "monocle3")) {
      tab$cluster <- unname(monocle3::clusters(result$model)[tab$cell_id])
      names(tab)[names(tab) == "state"] <- "partition"
      tab <- tab[c("cell_id", "pseudotime", "cluster", "partition")]
    }
  }
  if (!is.null(cells)) tab <- tab[tab$cell_id %in% cells, , drop = FALSE]
  sc_top(tab, order(tab$pseudotime, tab$cell_id), limit)
}

plot_monocle_pseudotime <- function(result) {
  if (tolower(result$method) == "monocle2") {
    return(monocle::plot_cell_trajectory(result$model, color_by = "Pseudotime"))
  }
  if (tolower(result$method) == "monocle3") {
    return(monocle3::plot_cells(result$model, color_cells_by = "pseudotime",
      label_cell_groups = FALSE, label_branch_points = FALSE, label_leaves = FALSE))
  }
  sc_input("Supply a fitted Monocle2 or Monocle3 trajectory.")
}
