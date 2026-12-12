cellchat_inputs <- function(object, group_col, cell_type_col, group_order, assay = "RNA",
                            sample_col = NULL) {
  x <- sc_matrix(object, assay, "data")
  sc_numeric_matrix(x)
  md <- sc_meta(object, unique(c(group_col, cell_type_col, sample_col)), colnames(x))
  groups <- sc_labels(md[[group_col]], group_col)
  types <- sc_labels(md[[cell_type_col]], cell_type_col)
  samples <- if (is.null(sample_col)) rep("sample1", length(groups)) else sc_labels(md[[sample_col]], sample_col)
  if (!length(group_order) || anyDuplicated(group_order) || !all(group_order %in% groups)) {
    sc_input("Supply unique observed groups in the intended comparison order.")
  }
  stats::setNames(lapply(group_order, function(group) {
    selected <- groups == group
    list(expression = x[, selected, drop = FALSE],
         metadata = data.frame(cell_type = factor(types[selected]), samples = factor(samples[selected]),
                               row.names = colnames(x)[selected]))
  }), group_order)
}

run_cellchat_comparison <- function(seurat_obj, group_col, cell_type_col, group_order,
                                     species = c("human", "mouse"), assay = "RNA",
                                     db_types = c("Secreted Signaling", "ECM-Receptor", "Cell-Cell Contact"),
                                     min_cells = 10L, population_size = TRUE, sample_col = NULL) {
  species <- match.arg(species)
  inputs <- cellchat_inputs(seurat_obj, group_col, cell_type_col, group_order, assay, sample_col)
  sc_require("CellChat", "presto")
  if (length(min_cells) != 1L || !is.finite(min_cells) || min_cells < 1) sc_input("Invalid min_cells.")
  db <- new.env(parent = emptyenv())
  dataset <- paste0("CellChatDB.", species)
  utils::data(list = dataset, package = "CellChat", envir = db)
  database <- db[[dataset]]
  if (is.null(database)) stop("CellChat database unavailable: ", dataset)
  if (!length(db_types) || !all(db_types %in% database$interaction$annotation)) sc_input("Unknown CellChat annotation category.")
  database$interaction <- unique(database$interaction[database$interaction$annotation %in% db_types, , drop = FALSE])
  if (is.null(database$geneInfo$Symbol) || !any(rownames(inputs[[1]]$expression) %in% database$geneInfo$Symbol)) {
    sc_input("Expression features do not match the species-specific CellChatDB symbols.")
  }
  results <- lapply(inputs, function(input) {
    sizes <- table(input$metadata$cell_type)
    if (!any(sizes >= min_cells)) return(list(status = "invalid_input", message = "No cell type meets min_cells.", cell_counts = sizes))
    tryCatch({
      chat <- CellChat::createCellChat(object = input$expression, meta = input$metadata, group.by = "cell_type")
      chat@DB <- database
      chat <- CellChat::subsetData(chat)
      chat <- CellChat::identifyOverExpressedGenes(chat)
      chat <- CellChat::identifyOverExpressedInteractions(chat)
      if (is.null(chat@LR$LRsig) || !nrow(chat@LR$LRsig)) {
        return(list(status = "no_significant_results", object = chat, cell_counts = sizes))
      }
      chat <- CellChat::computeCommunProb(chat, population.size = population_size)
      chat <- CellChat::filterCommunication(chat, min.cells = min_cells)
      chat <- CellChat::computeCommunProbPathway(chat)
      chat <- CellChat::aggregateNet(chat)
      if (!length(chat@netP$pathways)) return(list(status = "no_significant_results", object = chat, cell_counts = sizes))
      chat <- CellChat::netAnalysis_computeCentrality(chat)
      list(status = "ok", object = chat, cell_counts = sizes)
    }, error = function(error) list(status = "failed", message = conditionMessage(error), cell_counts = sizes))
  })
  usable <- vapply(results, function(x) identical(x$status, "ok"), logical(1))
  chats <- lapply(results[usable], function(x) x$object)
  merged <- NULL
  merge_error <- NULL
  if (length(chats) > 1L) {
    merged <- tryCatch(CellChat::mergeCellChat(chats, add.names = names(chats)),
                       error = function(error) { merge_error <<- conditionMessage(error); NULL })
  }
  list(groups = results, merged = merged, merged_order = names(chats), merge_error = merge_error,
       min_cells = min_cells, population_size = population_size)
}

cellchat_edges <- function(result, group, level = c("pathway", "ligand_receptor"), sources = NULL, targets = NULL) {
  level <- match.arg(level)
  entry <- result$groups[[group]]
  if (is.null(entry) || !entry$status %in% c("ok", "no_significant_results")) sc_input("Choose a group with a computed result.")
  if (entry$status == "no_significant_results") return(list(status = entry$status, table = data.frame()))
  for (labels in list(sources, targets)) {
    if (!all(labels %in% names(entry$cell_counts))) sc_input("Source or target labels do not occur in the chosen group.")
  }
  tab <- CellChat::subsetCommunication(entry$object, slot.name = if (level == "pathway") "netP" else "net",
                                       sources.use = sources, targets.use = targets)
  list(status = if (nrow(tab)) "ok" else "no_significant_results", table = tab)
}

cellchat_pathway_change <- function(result, reference, target, min_abs_difference = 0.1, top_n = 5L) {
  if (identical(reference, target)) sc_input("Reference and target must differ.")
  a <- cellchat_edges(result, reference)$table
  b <- cellchat_edges(result, target)$table
  eligible <- function(group) {
    counts <- result$groups[[group]]$cell_counts
    names(counts)[counts >= result$min_cells]
  }
  aggregate_cellchat_changes(a, b, eligible(reference), eligible(target), min_abs_difference, top_n)
}

aggregate_cellchat_changes <- function(reference, target, reference_types, target_types,
                                         min_abs_difference = 0.1, top_n = 5L) {
  types <- intersect(reference_types, target_types)
  paths <- union(as.character(reference$pathway_name), as.character(target$pathway_name))
  grid <- expand.grid(cell_type = types, pathway = paths, direction = c("Outgoing", "Incoming"),
                      stringsAsFactors = FALSE)
  if (!nrow(grid)) return(grid)
  # Compare the same named sender/receiver population in the two groups.
  score <- function(tab, cell, pathway, direction) {
    if (!nrow(tab)) return(0)
    labels <- if (direction == "Outgoing") tab$source else tab$target
    sum(tab$prob[tab$pathway_name == pathway & labels == cell &
                 tab$source %in% types & tab$target %in% types])
  }
  grid$reference <- mapply(function(...) score(reference, ...), grid$cell_type, grid$pathway, grid$direction)
  grid$target <- mapply(function(...) score(target, ...), grid$cell_type, grid$pathway, grid$direction)
  grid$difference <- grid$target - grid$reference
  grid$log2_fc <- log2((grid$target + 1e-6) / (grid$reference + 1e-6))
  grid <- grid[abs(grid$difference) > min_abs_difference, , drop = FALSE]
  if (!nrow(grid)) return(grid)
  groups <- split(grid, list(grid$cell_type, grid$direction), drop = TRUE)
  do.call(rbind, lapply(groups, function(rows) head(rows[order(-abs(rows$difference)), ], top_n)))
}

plot_cellchat_bubble <- function(result, reference, target, sources = NULL, targets = NULL, signaling = NULL) {
  comparison <- match(c(reference, target), result$merged_order)
  if (is.null(result$merged) || anyNA(comparison) || anyDuplicated(comparison)) {
    sc_input("Choose two distinct groups in the merged object.")
  }
  # CellChat uses the numeric group order; maintain the requested reference-to-target direction.
  if (is.unsorted(comparison)) sc_input("Reference must precede target in merged_order for bubble plots.")
  CellChat::netVisual_bubble(result$merged, sources.use = sources, targets.use = targets,
                             signaling = signaling, comparison = comparison) +
    ggplot2::theme(text = ggplot2::element_text(family = sc_font()))
}
