# cell-cell-communication interfaces

`run_cellchat_comparison(seurat_obj, group_col, cell_type_col, group_order, ...)` uses normalized nonnegative Seurat gene × cell data. Required metadata columns identify biological conditions and cell types. `group_order` is the ordered character vector of observed groups. Optional settings are `species`, `assay`, `db_types`, `min_cells`, `population_size`, `sample_col`, `feature_symbols` (feature-ID-named symbols). `cellchat_inputs()` returns the group-keyed prepared list with `expression` (gene × cell) and cell-row-indexed `metadata` (`cell_type`, `samples` factors).

For Ensembl layers, use `map_gene_ids()` from the functional-enrichment Skill and pass `mapped_gene_ids(mapping)` as `feature_symbols`. The helper retains only unambiguous, unique symbols.

The fit list has `groups`, `merged` (native joint CellChat object or NULL), `merged_order`, `merge_error`, `min_cells`, `population_size`, `feature_count`. Each group has character `status`, `cell_counts` by type, optional native `object`, and optional `message`. Status is `ok`, `no_significant_results` (no retained pathways), `invalid_input` (no type large enough) or `failed`. Global validation or loading can raise an R error.

| Query | Return |
| --- | --- |
| `cellchat_overview(result)` | Data frame with `group`, `status`, `cells`, `eligible_types`, `pathways`, `message`. |
| `query_cellchat_edges(result, group, level = "pathway", sources = NULL, targets = NULL, pathways = NULL, limit = 20L)` | List with `status`, `table`, integer `matched` before the limit, `group`, `level`. At pathway level the frame has character `source`, `target`, `pathway_name`, numeric `prob`. At `"ligand_receptor"` level, native columns also include `ligand`, `receptor`, `interaction_name`, numeric `pval` and optional database annotations. `no_matching_edges` means a computed group had zero matching rows. `cellchat_edges()` has the same return and defaults to all rows. |
| `cellchat_pathway_change(result, reference, target, min_abs_difference = 0.1, top_n = 5L)` | Data frame with `cell_type`, `pathway`, `direction`, numeric `reference`, `target`, `difference`, `log2_fc` when scores are computed. With no common type/pathway grid, the frame has only the first three columns and zero rows. Scores sum matched inferred pathway edges over common eligible types. `difference` is target minus reference. |

`plot_cellchat_edges()` takes the edge query list. `plot_cellchat_bubble()` takes the full fit and requires a merged result with both groups. Inferred probabilities and differences are model scores.

## Read signal flow

`cellchat_signal_overview(result, group, cell_type = NULL, pathways = NULL, limit = 15L)` uses the native positive pathway edges and reports connected cell types, summed pathway probability, ranked senders and receivers, pair and pathway totals, and separate incoming and outgoing edges when a cell type is specified. Contributions from `cellchat_ligand_contributions(result, group, pathway, sources = NULL, targets = NULL, limit = 20L)` sum native ligand–receptor probabilities among the selected types and report fractions before the display limit. These are contributions to the selected interaction sum. Use `cellchat_pathway_change()` for descriptive target-minus-reference pathway differences among shared eligible cell types. The heatmap uses pair sums from the returned table.
