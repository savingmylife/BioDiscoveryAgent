---
name: cell-cell-communication
description: "Infer and compare cell-type signaling across conditions with CellChat on normalized Seurat RNA. Query ligand-receptor edges, pathways, and incoming or outgoing signals. Requires presto, harmonized cell labels, and human or mouse symbols matched to CellChatDB."
---

# Cell-cell communication

## Interface at a glance

`cellchat_overview()` reports one row per condition. `query_cellchat_edges()` returns a list with `status`, `matched` and `table`. Read `edges$table` for the sending `source`, receiving `target`, `pathway_name` and `prob`. `cellchat_pathway_change()` returns a data frame directly.

Use `cellchat_signal_overview()` for graph size and sender/receiver strengths, followed by `cellchat_pathway_change()` or `cellchat_ligand_contributions()` for selected pathways.

[Inputs, return fields and result states](references/interfaces.md).

Use nonnegative normalized expression, species-matched CellChatDB, metadata groups and harmonized cell-type labels. CellChat 2.1.2 uses presto for its default fast Wilcoxon path. Pass `sample_col` when sample IDs are known. Specify the exact `group_order` rather than relying on alphabetical group indices.

After `load_skill`, run the example with `execute_r`. The isolated R Kernel mounts the run's Skill scripts at `/skills`. Source the shared helper first, once per R session. The relative default `skills` also works when replaying from the run directory with its snapshot. In reviewed mode, use `read_skill_resource` if the scripts are unavailable locally.

Use [scripts/cellchat.R](scripts/cellchat.R) and the [method notes](references/method.md).

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "cell-cell-communication/scripts/cellchat.R"))

# With species-matched gene symbols already present in the normalized assay:
chat <- run_cellchat_comparison(obj, "condition", "celltype",
                                group_order = c("reference group", "target-group"),
                                sample_col = "unit")
cellchat_overview(chat)
if (chat$groups[["target-group"]]$status == "ok") {
  edges <- query_cellchat_edges(chat, "target-group", level = "pathway", limit = 10)
  if (nrow(edges$table)) {
    print(edges$table[, c("source", "target", "pathway_name", "prob")])
    save_sc_plot(plot_cellchat_edges(edges), "cellchat_edges")
  }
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

### Reuse an existing Ensembl mapping

For a normalized assay with Ensembl feature IDs, reuse the shared mapping from the functional-enrichment Skill. Audit the exact input feature set before passing symbols to CellChat.

```r
ids <- rownames(sc_matrix(obj, "RNA", "data"))
rows <- gene_mapping_rows(mapping, ids)
gene_mapping_coverage(rows)
symbols <- setNames(rows$target_id, rows$input_id)
symbols[rows$duplicate_target] <- NA_character_
chat <- run_cellchat_comparison(obj, group_col, cell_type_col, group_order,
                                species = mapping$species, feature_symbols = symbols)
```

The explicit policy excludes all rows with shared symbols from the normalized assay. To pool distinct genes before normalization, map the original raw counts with the shared helper and build the normalized expression from those counts. Confirm the feature IDs match the selected species' CellChatDB.

## Read signal flow

```r
signal <- cellchat_signal_overview(chat, group = target_group, cell_type = selected_type)
signal$nodes
signal$incoming
signal$outgoing
contributions <- cellchat_ligand_contributions(chat, target_group, pathway = selected_pathway)
contributions$table
if (nrow(signal$pairs)) save_sc_plot(plot_cellchat_signal_matrix(signal), "signal_flow")
```
