---
name: cell-cell-communication
description: "Infer and compare cell-type signaling across conditions with CellChat on normalized Seurat RNA. Query ligand-receptor edges, pathways, and incoming or outgoing signals. Requires presto, harmonized cell labels, and human or mouse symbols matched to CellChatDB."
---

# Cell-cell communication

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

`cellchat_overview()` reports one row per condition. `query_cellchat_edges()` returns a list with `status`, `matched` and `table`. Read `edges$table` for the sending `source`, receiving `target`, `pathway_name` and `prob`. `cellchat_pathway_change()` returns a data frame directly.

Use `cellchat_signal_overview()` for graph size and sender/receiver strengths, followed by `cellchat_pathway_change()` or `cellchat_ligand_contributions()` for selected pathways.

[Inputs, return fields and result states](references/interfaces.md).

Use nonnegative normalized expression, species-matched CellChatDB, metadata groups and harmonized cell-type labels. CellChat 2.1.2 uses presto for its default fast Wilcoxon path. Pass `sample_col` when sample IDs are known. Specify the exact `group_order` rather than relying on alphabetical group indices.

[method notes](references/method.md)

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

### Reuse an existing Ensembl mapping

For a normalized assay with Ensembl feature IDs, reuse the shared mapping from the functional-enrichment Skill. Audit the exact input feature set before passing symbols to CellChat.

The explicit policy excludes all rows with shared symbols from the normalized assay. To pool distinct genes before normalization, map the original raw counts with the shared helper and build the normalized expression from those counts. Confirm the feature IDs match the selected species' CellChatDB.

Plot saved results with `plot_cellchat_signal_matrix()`.
