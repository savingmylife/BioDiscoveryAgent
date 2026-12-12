fit_giotto_proximity <- function(object, cluster_col, spatial_network = "Delaunay_network",
                                 spat_unit = NULL, feat_type = NULL, simulations = 1000L,
                                 adjust = "BH", seed = 1L) {
  sc_require("Giotto")
  if (!sc_scalar(cluster_col) || !sc_scalar(spatial_network) || simulations < 1L ||
      simulations != floor(simulations)) sc_input("Choose annotated spatial network and positive simulation count.")
  native <- sc_with_seed(seed, Giotto::cellProximityEnrichment(object, spat_unit = spat_unit,
    feat_type = feat_type, spatial_network_name = spatial_network, cluster_column = cluster_col,
    number_of_simulations = simulations, adjust_method = adjust, set_seed = TRUE, seed_number = seed))
  tab <- as.data.frame(native$enrichm_res)
  list(table = tab, native = native, model = object, method = "Giotto", cluster_col = cluster_col,
       spatial_network = spatial_network, simulations = simulations, adjustment = adjust, seed = seed)
}

giotto_proximity_results <- function(result, pairs = NULL, max_adjusted_p = NULL, limit = 20L) {
  tab <- result$table
  if (!is.null(pairs)) tab <- tab[tab$unified_int %in% pairs, , drop = FALSE]
  if (!is.null(max_adjusted_p)) tab <- tab[which(pmin(tab$p.adj_higher, tab$p.adj_lower) <= max_adjusted_p), , drop = FALSE]
  sc_top(tab, order(-abs(tab$PI_value)), limit)
}

plot_giotto_proximity <- function(result, family = sc_font()) {
  # Giotto's plotting function adds columns by reference; leave the fit intact.
  native <- result$native
  native$enrichm_res <- data.table::copy(native$enrichm_res)
  heatmap <- Giotto::cellProximityHeatmap(result$model, native, show_plot = FALSE, return_plot = TRUE,
                                         save_plot = FALSE)
  drawn <- grid::grid.grabExpr(ComplexHeatmap::draw(heatmap))
  grid::grobTree(drawn, gp = grid::gpar(fontfamily = family))
}
