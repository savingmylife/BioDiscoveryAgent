---
name: cell-cell-communication
description: "Run CellChat on normalized Seurat RNA by condition, query inferred pathways or ligand-receptor edges, and compare incoming and outgoing pathway scores."
---

# Cell-cell communication

Use nonnegative normalized expression, species-matched CellChatDB, metadata groups and harmonized cell-type labels. CellChat 2.1.2 uses presto for its default fast Wilcoxon path. Pass `sample_col` when sample IDs are known. Specify the exact `group_order` rather than relying on alphabetical group indices.

After `load_skill`, run the example with `execute_r`. The isolated R Kernel mounts the run's Skill scripts at `/skills`. Source the shared helper first, once per R session. The relative default `skills` also works when replaying from the run directory with its snapshot. In reviewed mode, use `read_skill_resource` if the scripts are unavailable locally.

Use [scripts/cellchat.R](scripts/cellchat.R) and the [method notes](references/method.md).

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "cell-cell-communication/scripts/cellchat.R"))

# For a normalized human RNA object with Ensembl identifiers and explicit groups:
source(file.path(skill_root, "functional-enrichment/scripts/genes.R"))
ids <- rownames(sc_matrix(obj, "RNA", "data"))
mapping <- map_gene_ids(ids, "ENSEMBL", "SYMBOL", species = "human")
symbols <- mapped_gene_ids(mapping)
chat <- run_cellchat_comparison(obj, "condition", "celltype",
                                group_order = c("reference group", "target-group"),
                                sample_col = "unit", feature_symbols = symbols)
cellchat_overview(chat)
if (chat$groups[["target-group"]]$status == "ok") {
  edges <- query_cellchat_edges(chat, "target-group", level = "pathway", limit = 10)
  if (nrow(edges$table)) save_sc_plot(plot_cellchat_edges(edges), "cellchat_edges")
}
```

The grouped results keep CellChat objects and separate `invalid_input`, `failed` and `no_significant_results`. Merged order is explicit and merge errors are exposed. Query named groups for pathway or ligand-receptor edges; plot from existing objects.

For inputs already labeled with gene symbols, omit `feature_symbols`. This
mapping option drops unmatched IDs and all rows sharing a mapped symbol, without
changing the original Seurat object. Review mapping coverage first.
`query_cellchat_edges()` returns `status`, `group`, `level`, `matched` (before
the limit), and `table`. Both levels expose `source`, `target`, `pathway_name`
and `prob`. Ligand–receptor rows add identifiers and model p-values; pathway
probabilities are aggregated and have no corresponding edge p-value in this
table. A filtered empty table is `no_matching_edges`. For a group comparison,
`cellchat_pathway_change()` reports descriptive target-minus-reference values.

To keep the model beyond the R session, use `saveRDS(chat, "fit.rds")` and
include `fit.rds` in the same `execute_r` call's `files` list.
