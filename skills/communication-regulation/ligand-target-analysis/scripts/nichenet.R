nichenet_priors <- function(species = c("human", "mouse"), weighted = FALSE, directory = NULL) {
  species <- match.arg(species)
  bundled <- is.null(directory)
  if (bundled) {
    prefix <- Sys.getenv("BDA_CONDA_PREFIX", unset = file.path(R.home(), "..", ".."))
    directory <- file.path(prefix, "share", "biodiscovery", "nichenet-v2")
  }
  suffix <- if (species == "mouse") "_mouse" else ""
  files <- c(ligand_target = paste0("ligand_target_matrix_nsga2r_final", suffix, ".rds"),
             lr = paste0("lr_network_", species, "_21122021.rds"))
  if (weighted) files["weighted"] <- paste0("weighted_networks_nsga2r_final", suffix, ".rds")
  paths <- setNames(file.path(directory, files), names(files))
  missing <- !file.exists(paths) | file.access(paths, 4) != 0L
  if (any(missing)) sc_input(paste("NicheNet v2 resource unavailable:", paste(files[missing], collapse = ", ")))
  resources <- lapply(paths, readRDS)
  sc_check_matrix_ids(resources$ligand_target)
  if (!is.data.frame(resources$lr) || !all(c("from", "to") %in% names(resources$lr))) {
    sc_input("NicheNet v2 ligand-receptor resource has an invalid schema.")
  }
  c(resources, list(species = species, id_type = "SYMBOL",
                    release = if (bundled) "Zenodo 7074291" else NULL, files = paths))
}

run_nichenet <- function(receiver_hits, receiver_background, receiver_expressed, sender_expressed,
                         prior = nichenet_priors(), top_ligands = 20L, top_targets = 250L) {
  sc_require("nichenetr")
  hits <- intersect(receiver_hits, rownames(prior$ligand_target))
  background <- intersect(receiver_background, rownames(prior$ligand_target))
  if (!all(receiver_hits %in% receiver_background) || length(hits) < 2L || length(setdiff(background, hits)) < 2L ||
      !is.finite(top_ligands) || top_ligands < 1L || !is.finite(top_targets) || top_targets < 1L) {
    sc_input("Use sufficient receiver hits and controls inside the tested background.")
  }
  lr <- prior$lr
  lr <- unique(lr[lr$from %in% sender_expressed & lr$to %in% receiver_expressed, c("from", "to")])
  candidates <- intersect(lr$from, colnames(prior$ligand_target))
  if (!length(candidates)) return(list(status = "no_candidate_ligands", activities = data.frame(),
                                        links = data.frame(), lr = lr, release = prior$release))
  activities <- nichenetr::predict_ligand_activities(hits, background, prior$ligand_target, candidates)
  activities <- activities[order(-activities$aupr_corrected), , drop = FALSE]
  selected <- head(activities$test_ligand, top_ligands)
  links <- do.call(rbind, lapply(selected, nichenetr::get_weighted_ligand_target_links, geneset = hits,
                                ligand_target_matrix = prior$ligand_target, n = top_targets))
  list(status = "ok", activities = activities, links = links,
       lr = lr[lr$from %in% selected, , drop = FALSE], hits = hits, background = background,
       unmapped_hits = setdiff(receiver_hits, hits), candidates = candidates, release = prior$release,
       method = "nichenetr", species = prior$species)
}

run_nichenet_seurat <- function(object, receiver, condition_col, reference, target, sender = "all",
                                assay = "RNA", prior = nichenet_priors(weighted = TRUE),
                                expression_pct = 0.1, lfc_cutoff = 0.25, top_ligands = 20L, top_targets = 200L) {
  sc_require("nichenetr", "Seurat")
  object <- sc_layer_object(object, assay, "data")
  identities <- unique(as.character(SeuratObject::Idents(object)))
  conditions <- sc_meta(object, condition_col)
  if (!all(receiver %in% identities) || (!identical(sender, "all") && !all(sender %in% identities)) ||
      !all(c(reference, target) %in% conditions[[condition_col]]) || identical(reference, target) ||
      is.null(prior$weighted)) sc_input("Supply observed sender, receiver and condition labels and weighted NicheNet priors.")
  result <- nichenetr::nichenet_seuratobj_aggregate(receiver = receiver, seurat_obj = object,
    condition_colname = condition_col, condition_oi = target, condition_reference = reference, sender = sender,
    ligand_target_matrix = prior$ligand_target, lr_network = prior$lr, weighted_networks = prior$weighted,
    assay_oi = assay, expression_pct = expression_pct, lfc_cutoff = lfc_cutoff,
    top_n_ligands = top_ligands, top_n_targets = top_targets, verbose = FALSE)
  list(status = "ok", native = result, activities = result$ligand_activities, links = result$ligand_target_df,
       reference = reference, target = target, release = prior$release, method = "nichenet_seurat")
}

nichenet_activities <- function(result, ligands = NULL, limit = 20L) {
  tab <- result$activities
  if (!NROW(tab)) return(data.frame())
  if (!is.null(ligands)) tab <- tab[tab$test_ligand %in% ligands, , drop = FALSE]
  sc_top(tab, order(-tab$aupr_corrected), limit)
}

nichenet_links <- function(result, ligands = NULL, targets = NULL, limit = 20L) {
  tab <- result$links
  if (!NROW(tab)) return(data.frame())
  if (!is.null(ligands)) tab <- tab[tab$ligand %in% ligands, , drop = FALSE]
  if (!is.null(targets)) tab <- tab[tab$target %in% targets, , drop = FALSE]
  sc_top(tab, order(-tab$weight), limit)
}

plot_nichenet_activities <- function(result, limit = 20L, family = sc_font()) {
  tab <- nichenet_activities(result, limit = limit)
  if (!nrow(tab)) sc_input("No scored NicheNet ligands.")
  ggplot2::ggplot(tab, ggplot2::aes(stats::reorder(test_ligand, aupr_corrected), aupr_corrected)) +
    ggplot2::geom_col() + ggplot2::coord_flip() + ggplot2::labs(x = NULL, y = "Corrected AUPR") +
    theme_sc_minimal(family = family)
}

run_multinichenet <- function(sce, cell_type, sample, condition, reference, target,
                               senders = NULL, receivers = NULL, batches = character(), covariates = character(),
                               prior = nichenet_priors(), min_cells = 10L, top_targets = 250L,
                               logfc_threshold = 0.5, p_threshold = 0.05,
                               adjusted_p = FALSE, seed = 1L) {
  sc_require("multinichenetr", "SingleCellExperiment")
  if (!inherits(sce, "SingleCellExperiment")) sc_input("MultiNicheNet expects a SingleCellExperiment with raw counts.")
  md <- as.data.frame(SummarizedExperiment::colData(sce))
  fields <- c(cell_type, sample, condition, batches, covariates)
  if (!all(fields %in% names(md)) || anyNA(md[fields]) || anyDuplicated(fields) ||
      !identical(make.names(fields), fields) || !all(c(reference, target) %in% md[[condition]]) ||
      identical(reference, target)) sc_input("Use complete, syntactically valid experimental metadata fields.")
  use <- md[[condition]] %in% c(reference, target)
  sce <- sce[,use]
  md <- md[use,,drop=FALSE]
  samples <- unique(md[c(sample, condition)])
  if (anyDuplicated(samples[[sample]]) || any(table(factor(samples[[condition]], levels = c(reference,target))) < 2L)) {
    sc_input("Each sample must belong to one comparison group, with independent replication in both groups.")
  }
  types <- unique(as.character(md[[cell_type]]))
  safe_types <- setNames(make.names(types, unique = TRUE), types)
  if (!all(c(senders, receivers) %in% types)) sc_input("Choose observed cell types.")
  # Native contrasts are parsed as expressions; use fixed aliases.
  SummarizedExperiment::colData(sce)[[condition]] <- ifelse(md[[condition]] == target, "Target", "Reference")
  SummarizedExperiment::colData(sce)[[cell_type]] <- unname(safe_types[as.character(md[[cell_type]])])
  SummarizedExperiment::colData(sce)[[sample]] <- make.names(as.character(md[[sample]]), unique = FALSE)
  if (anyDuplicated(make.names(samples[[sample]]))) sc_input("Sample IDs collide after conversion to native identifiers.")
  lr <- unique(data.frame(ligand = prior$lr$from, receptor = prior$lr$to))
  contrast <- "Target-Reference"
  native <- sc_with_seed(seed, multinichenetr::multi_nichenet_analysis(
    sce = sce, celltype_id = cell_type, sample_id = sample, group_id = condition,
    batches = if (length(batches)) batches else NA, covariates = if (length(covariates)) covariates else NA,
    lr_network = lr, ligand_target_matrix = prior$ligand_target,
    contrasts_oi = paste0("'",contrast,"'"), contrast_tbl = data.frame(contrast = contrast, group = "Target"),
    senders_oi = if (length(senders)) unname(safe_types[senders]),
    receivers_oi = if (length(receivers)) unname(safe_types[receivers]), min_cells = as.double(min_cells),
    logFC_threshold = as.double(logfc_threshold), p_val_threshold = as.double(p_threshold), p_val_adj = adjusted_p,
    top_n_target = as.double(top_targets), n.cores = 1, verbose = FALSE))
  list(native = native, reference = reference, target = target, cell_types = safe_types,
       release = prior$release, method = "multinichenetr", seed = seed)
}

multinichenet_priorities <- function(result, limit = 20L) {
  tab <- result$native$prioritization_tables$group_prioritization_tbl
  if (is.null(tab)) sc_input("MultiNicheNet returned no group prioritization table.")
  sc_top(tab, order(-tab$prioritization_score), limit)
}

plot_multinichenet_priorities <- function(result, limit = 20L, family = sc_font()) {
  tab <- multinichenet_priorities(result, limit)
  tab$interaction <- with(tab, paste(sender, ligand, "→", receptor, receiver))
  ggplot2::ggplot(tab, ggplot2::aes(stats::reorder(interaction, prioritization_score), prioritization_score)) +
    ggplot2::geom_col() + ggplot2::coord_flip() + ggplot2::labs(x = NULL, y = "MultiNicheNet priority score") +
    theme_sc_minimal(family = family)
}

nichenet_signal_overlap <- function(result, edges, targets = NULL, limit = 20L, targets_per_ligand = 5L) {
  if (!is.data.frame(edges) || !all(c("source", "target", "ligand", "receptor", "prob") %in% names(edges))) {
    sc_input("Supply a CellChat ligand–receptor edge table for the selected context.")
  }
  if (!nrow(edges) || !NROW(result$activities) || !NROW(result$links)) return(data.frame())
  eligible <- intersect(edges$ligand, result$activities$test_ligand)
  links <- nichenet_links(result, ligands = eligible, targets = targets, limit = NULL)
  if (!nrow(links)) return(data.frame())
  rows <- lapply(split(links, links$ligand), function(d) {
    d <- sc_top(d, order(-d$weight), targets_per_ligand)
    data.frame(ligand = d$ligand[1], predicted_targets = I(list(as.character(d$target))),
               target_weights = I(list(d$weight)))
  })
  scores <- result$activities[c("test_ligand", "aupr_corrected")]
  joined <- merge(edges, scores, by.x = "ligand", by.y = "test_ligand")
  joined <- merge(joined, do.call(rbind, rows), by = "ligand")
  sc_top(joined, order(-joined$aupr_corrected, -joined$prob), limit)
}
