# single-cell-pseudobulk interfaces

## Raw count aggregation

`pseudobulk_seurat(object, unit_col, group_col, cell_type_col = NULL, covariates = character(), assay = "RNA")` uses a Seurat feature × cell raw counts layer. Grouping fields must be complete on counted cells. The Kernel's `bda_pseudobulk(counts, metadata, group_by, cell_id = NULL)` also accepts a named numeric feature × cell matrix and cell-level data frame. Cell IDs are the metadata row names or the specified column. The cell ID sets must match exactly.

The result is a list with feature × aggregate numeric `counts` and a data frame `metadata` containing just the grouping fields. `rownames(pb$metadata)` equal `colnames(pb$counts)`. `diagnostics` contains integer `input_cells`, `features`, `aggregates`, named integer `cells_per_aggregate`, numeric `total_counts`, and logical `metadata_reordered` and `counts_conserved`. Input and conservation failures raise errors. Aggregation performs no significance test.

## edgeR target versus reference

`fit_pseudobulk_edger(aggregated, unit_col, group_col, target, reference, strata = list(), paired = FALSE, covariates = character(), fdr = 0.05, robust = FALSE)` requires the aggregate list or a matching `counts`/ `metadata` pair. Use named `strata` to restrict cell types or other fields. The selected design needs at least two biological units per group. Complete pairs use a shared unit ID with one aggregate in each group.

The controller requires the declared unit column. A contrast can use the study condition
as `group_col` and fix a subtype, or fix a single study condition while contrasting a
different metadata column. For example, with aggregates grouped by `donor_id`, `region`
and `Cell_subtype`, use `unit_col = "donor_id"`, `group_col = "Cell_subtype"`,
`strata = list(region = "border")`, `target = "SPP1+B"`, `reference = "Anti-inflammatory"`
and `paired = TRUE`. The fit checks metadata fields, exact pairing and design rank.
Carry all tested genes into ranking for `gene-set-enrichment`. Use `transcription-factor-activity`
with suitable ranking or donor-aligned profiles.

The fit list contains `status`, `table`, `tested_genes` (character IDs), selected aggregate `metadata`, numeric aggregate × coefficient `design`, labels and settings, the named `units` counts, and edgeR `dge`. `fit` and `test` are available once features pass filtering. `ok` has a hit at the fit's `fdr`. `no_significant_results` retains all tested rows. `no_testable_features` returns an empty typed table. Invalid designs and failed fits raise errors.

| Query | Return |
| --- | --- |
| `pseudobulk_overview(pb)` | One-row data frame with `aggregates`, `genes`, `cells`, `min_cells`, `max_cells`. |
| `pseudobulk_overview(fit)` | One-row data frame with `status`, `reference`, `target`, `paired`, `reference_n`, `target_n`, `tested`, `up`, `down`. |
| `pseudobulk_genes(fit, genes = NULL, max_fdr = NULL, limit = 20L)` | One row per reported gene. Character `gene`, numeric `logFC`, `logCPM`, `F`, `PValue`, `FDR`. Positive log2 fold change favors the target. |
| `pseudobulk_expression(fit, genes, log = FALSE)` | List with `table` columns `gene`, `aggregate_id`, `unit`, `group`, numeric `value`. `missing_genes` is a character vector and `scale` identifies CPM or log2 CPM. |

## Reuse a gene × aggregate matrix

`pseudobulk_profiles(aggregated, strata = NULL, genes = NULL, scale = "counts", normalization = "library_size", prior_count = 2)` accepts the existing aggregation result with `counts`, `metadata`, and `diagnostics$cells_per_aggregate`. These fields are already available in older runs. `strata` maps metadata column names to accepted values, with OR within a field and AND across fields. For example, filter on a cell type, a set of conditions, or exact donor labels. Omit `genes` to retain all genes. Requested genes must be unique and present. A one-gene or one-aggregate selection still returns a matrix.

| Field | Meaning |
| --- | --- |
| `expression` | Named gene × aggregate matrix, raw counts by default. Set `scale = "CPM"` or `"logCPM"` for numeric normalized values. |
| `metadata`, `cells_per_aggregate` | Original design annotations and integer cell counts, joined by aggregate ID in matrix column order. |
| `feature_ids` | Character vector of all measured features in counts row order, identical to `rownames(counts)`. Reuse it for a full-universe ID mapping. |
| `aggregation` | Grouping field names and assay from new `pseudobulk_seurat()` results. Older objects can return NULL. Their metadata still contains the original labels. |
| `library_sizes`, `normalization_factors` | Named numeric vectors over selected aggregates. Library sizes are based on all genes in each aggregate, even when a gene subset is requested. |
| `scale`, `normalization`, `prior_count` | Actual output scale, method and optional log scale prior. Raw counts have normalization `"none"`. |

CPM divides counts by the effective library size and multiplies by one million. With `normalization = "library_size"` the effective size is the raw library total. Optional edgeR `"TMM"` estimates factors on all genes across the selected aggregate columns before subsetting genes. `"logCPM"` uses edgeR log2 CPM with the stated prior count, scaled by effective library size. These profiles are normalized for the selected aggregate set. To reproduce the values used in an existing edgeR contrast, use that fit's `dge` with its retained feature set and TMM factors. The contrast's `design`, `paired` and `covariates` describe the fitted model.

Row names on metadata and names on cell counts can appear in any order. Matching uses exact aggregate IDs. `unit_col`, `group_col` and `cell_type_col` describe the roles in new aggregate results. For older results, use the original metadata column names as declared for the study. An aggregate ID is meaningful within its source object.
