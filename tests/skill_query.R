# Use genuine upstream fits, then verify summaries against their values and plot layers.
source("tests/skill_reuse.R")
ids_with_separators <- c("p1", "p2", "p3")
collision <- data.frame(group = c("A.B", "A", "A.B"), unit = c("C", "B.C", "C"),
                        row.names = ids_with_separators)
grouped <- sc_profile_summary(c(1, 9, 3), ids_with_separators, collision[3:1, ],
                              "group", "unit", reference = "A.B", target = "A")
stopifnot(nrow(grouped$units) == 2L, grouped$contrast$difference == 7,
          grouped$contrast$reference_n == 1L, grouped$contrast$target_n == 1L)
load_skill("gene-set-scoring", "scoring")
load_skill("dynamic-expression", "tde_modules")
load_skill("transcription-factor-activity", "tf_activity")
load_skill("pseudotime-analysis", "monocle_trajectory")

# A bifurcating embedding with a shared start and two distinct terminal clusters.
set.seed(68)
d <- do.call(rbind, lapply(list(c(-2, 0), c(0, 0), c(2, 2), c(2, -2)), function(center)
  matrix(rnorm(40, sd = .2), ncol = 2) + matrix(center, 20, 2, byrow = TRUE)))
dimnames(d) <- list(paste0("trajectory", seq_len(nrow(d))), c("Axis1", "Axis2"))
labels <- setNames(rep(c("root", "middle", "first", "second"), each = 20), rownames(d))
branching <- fit_pseudotime(d, labels, "root", end = c("first", "second"))
annotations <- data.frame(celltype = as.character(labels), sampling_time = rep(c(0, 3, 7, 9), 20),
                          row.names = names(labels))
topology <- trajectory_overview(branching, annotations[rev(rownames(annotations)), ],
                               group_by = c("celltype", "sampling_time"), limit = NULL)
stopifnot(topology$root == "root", topology$lineage_count == 2L,
          setequal(topology$terminals$terminal, c("first", "second")),
          identical(topology$coverage$observed, unname(as.integer(colSums(is.finite(branching$pseudotime))))),
          sum(topology$distributions$n) == nrow(d) * 2L, length(topology$branches) == 1L)
paths <- ggplot2::ggplot_build(plot_trajectory_overview(branching))$data[[2]]
native_path <- slingshot::slingCurves(branching$model)[[1]]
stopifnot(identical(paths$x[paths$group == 1L], unname(native_path$s[native_path$ord, 1])))

trends <- dynamic_gene_overview(dynamic, limit = NULL)
gene <- trends$profiles$gene[1]
curve <- dynamic_expression_curve(dynamic, gene)
stopifnot(isTRUE(all.equal(trends$profiles$amplitude[1], diff(range(curve$yhat)))),
          trends$profiles$peak_time[1] == curve$time[which.max(curve$yhat)],
          identical(trends$tests$pvalue, dynamic_expression_results(dynamic, limit = NULL)$pvalue))
modules <- fit_dynamic_modules(dynamic, trends$tests$gene[trends$tests$converged], modules = 2L)
overview <- dynamic_modules_overview(modules)
spot <- overview$trends[1, ]
reference <- subset(modules$curves, time == spot$time & module == spot$module & lineage == spot$lineage)
layer <- ggplot2::ggplot_build(plot_dynamic_module_trends(overview))$data[[1]]
xy_order <- function(x, y) unname(as.matrix(data.frame(x, y)[order(x, y), ]))
stopifnot(isTRUE(all.equal(spot$scaled, mean(reference$scaled))),
          isTRUE(all.equal(xy_order(layer$x, layer$y),
                           xy_order(overview$trends$time, overview$trends$scaled))))

scored <- score_gene_sets_native(profile$expression, sets, method = "GSVA")
md <- profile$metadata[rev(rownames(profile$metadata)), ]
score_summary <- summarize_gene_set_scores(scored, "up", md, "condition", "donor",
                                           "reference/group", "target/group")
g <- md[colnames(scored$scores), "condition"]
score <- scored$scores["up", ]
stopifnot(score_summary$coverage$fraction == 1,
          isTRUE(all.equal(score_summary$contrast$difference,
                          mean(score[g == "target/group"]) - mean(score[g == "reference/group"]))),
          identical(ggplot2::ggplot_build(plot_gene_set_summary(score_summary))$data[[2]]$y,
                    score_summary$summary$median))

module <- setdiff(unique(wgcna$table$module), "grey")[1]
me <- wgcna_eigengenes(wgcna, module, limit = NULL)
stopifnot(identical(me$profile, rownames(wgcna$eigengenes)),
          identical(me[[2]], wgcna$eigengenes[[paste0("ME", module)]]))
hubs <- wgcna_hubs(wgcna, module, limit = NULL)
stopifnot(identical(hubs, wgcna_hubs(wgcna, module, profile$expression, limit = NULL)))
exp <- t(as.matrix(profile$expression[hubs$gene, me$profile, drop = FALSE]))
stopifnot(isTRUE(all.equal(hubs$kME, unname(as.numeric(stats::cor(exp, me[[2]]))))),
          isTRUE(all.equal(hubs$kWithin, unname(rowSums(WGCNA::adjacency(exp, power = wgcna$power,
                                                                           type = wgcna$network)) - 1))))
md$trait <- match(md$donor, sort(unique(md$donor)))
traits <- wgcna_trait_association(wgcna, md, "trait", "donor", modules = module)
trait_plot <- ggplot2::ggplot_build(plot_wgcna_traits(traits))$plot$data
stopifnot(isTRUE(all.equal(traits$correlation, stats::cor(me[[2]], md[me$profile, "trait"]))),
          identical(trait_plot, traits))
soft <- wgcna_soft_threshold(profile$expression, powers = c(2, 4, 6))
stopifnot(identical(soft$table$Power, c(2, 4, 6)),
          identical(ggplot2::ggplot_build(plot_wgcna_soft_threshold(soft))$plot$data, soft$table))

tf_summary <- summarize_tf_activity(tf, "TF1", md, "condition", "donor", "reference/group", "target/group")
native <- subset(tf_rows, source == "TF1")
reference_group <- md[native$condition, "condition"] == "reference/group"
stopifnot(tf_summary$covered_targets == 15, tf_summary$coverage_fraction == 1,
          identical(tf_summary$targets$weight, tf$network$mor[match(tf_summary$targets$target, tf$network$target)]),
          isTRUE(all.equal(tf_summary$contrast$difference,
                          mean(native$score[!reference_group]) - mean(native$score[reference_group]))),
          identical(ggplot2::ggplot_build(plot_tf_activity_summary(tf_summary))$plot$data, tf_summary$summary))

signals <- cellchat_signal_overview(chat, "treated", limit = NULL)
probs <- chat$groups$treated$object@netP$prob
stopifnot(isTRUE(all.equal(signals$total_probability, sum(probs))),
          isTRUE(all.equal(signals$nodes$outgoing, unname(apply(probs, 1, sum)[signals$nodes$cell_type]))),
          identical(ggplot2::ggplot_build(plot_cellchat_signal_matrix(signals))$plot$data, signals$pairs))
pathway <- signals$pathways$pathway_name[1]
part <- cellchat_ligand_contributions(chat, "treated", pathway, limit = NULL)
incoming <- cellchat_signal_overview(chat, "treated", cell_type = signals$nodes$cell_type[1])
stopifnot(sum(part$table$fraction) > .999, all(incoming$incoming$target == signals$nodes$cell_type[1]))
overlap <- nichenet_signal_overlap(prediction, edges)
stopifnot(nrow(overlap) > 0, all(overlap$ligand %in% edges$ligand),
          all(overlap$ligand %in% prediction$activities$test_ligand))

spatial <- rctd_spatial_summary(rctd, "Alpha", data.frame(region = blocks, row.names = names(blocks)), "region")
observed <- rctd$weights[names(blocks)[blocks == spatial$table$region[1]], "Alpha"]
stopifnot(isTRUE(all.equal(spatial$table$median[1], stats::median(observed))),
          identical(ggplot2::ggplot_build(plot_rctd_spatial_summary(spatial, "region"))$data[[2]]$y,
                    spatial$table$median))
co <- spatial_abundance_colocation(summary, rctd$weights, colnames(rctd$weights), limit = NULL)
one <- co[1, ]
eg <- summary$edges[blocks[summary$edges$source] == one$block, ]
a <- rctd$weights[eg$source, one$source]
b <- rctd$weights[eg$target, one$target]
stopifnot(isTRUE(all.equal(one$centered_product, mean(a * b) - mean(a) * mean(b))),
          identical(ggplot2::ggplot_build(plot_spatial_colocation(co))$plot$data, co))
neighborhood <- fit_spatial_neighborhood(xy, setNames(ifelse(xy[, 1] < 4, "A", "B"), ids),
                                         k = 3L, blocks = blocks, permutations = 9L)
local <- spatial_neighbor_composition(neighborhood, setNames(ifelse(xy[, 1] < 4, "A", "B"), ids), limit = NULL)
stopifnot(sum(local$edges) == nrow(neighborhood$edges),
          all(abs(aggregate(fraction ~ source + block, local, sum)$fraction - 1) < 1e-9))
out <- Sys.getenv("BDA_TEST_OUTPUT", unset = tempdir())
plots <- list(trajectory = plot_trajectory_overview(branching),
              module_trends = plot_dynamic_module_trends(overview),
              signature = plot_gene_set_summary(score_summary),
              module_trait = plot_wgcna_traits(traits),
              soft_threshold = plot_wgcna_soft_threshold(soft),
              tf_activity = plot_tf_activity_summary(tf_summary),
              cellchat = plot_cellchat_signal_matrix(signals),
              rctd = plot_rctd_spatial_summary(spatial, "region"),
              colocation = plot_spatial_colocation(co))
for (name in names(plots)) {
  paths <- save_sc_plot(plots[[name]], file.path(out, paste0("query_", name)), width = 5, height = 4, dpi = 96)
  stopifnot(length(paths) == 2L, all(file.info(paths)$size > 0L))
}
print(topology$coverage[c("lineage", "n", "observed")])
print(score_summary$contrast)
print(tf_summary$contrast)
cat("PASS meaning-bearing queries and plot data on genuine Skill fits\n")
