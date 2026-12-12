# functional-enrichment interfaces

## Gene identifiers and local resources

`map_gene_ids(ids, from, to, species = "human", sqlite = NULL)` accepts character IDs and database key types such as `"ENSEMBL"` and `"SYMBOL"`. Human or mouse OrgDb SQLite must be readable. ENSEMBL version suffixes are stripped for lookup. The result list contains:

- `table` with one row per input and character `input_id`, `key`, `target_id`, `status`, plus the list-column `matches` of candidate character IDs. Unmapped rows can have `NULL` in `matches`. `target_id` is set only for `unique` rows. `unmapped` and `ambiguous` retain the input and use `NA` for this field.
- Character scalars `species`, `from`, `to`, `database`, with a database filename in `database`. `metadata` is an AnnotationDbi data frame with character `name` and `value` columns, including database provenance. Read row-wise mapping outcomes from `table`.
- `gene_mapping_overview(mapping)` returns a data frame with factor `status` and integer `Freq`, including zero counts. `mapped_gene_ids(mapping, ids = mapping$table$input_id)` returns a character vector in requested order named by the requested IDs. IDs absent from the mapping have `NA`. `gene_annotation(species, sqlite)` returns the native OrgDb object.

`local_gmt_collections(files, species, id_type, directory = ...)` returns a list keyed by GO, KEGG or Reactome. Each entry has character `species`, `id_type`, `terms` (resolved readable GMT path). For in-memory terms, set `terms` to a two-column data frame with term IDs followed by character gene IDs.

## Overrepresentation

`run_batch_enrichment(genes, universe, collections, species, id_type, min_size = 10, max_size = 500, p_cutoff = 0.05, q_cutoff = 0.2)` requires character query and tested background IDs, with query contained in background and shared ID type and species. It returns a list of `species`, `id_type` and a named `results` list. Computed entries carry `collection`, `status`, native `model`, a `table`, named numeric `coverage` and character `unmapped_query`. Entries can have `ok`, `no_significant_results`, `invalid_input` or `failed`. An invalid species, absent query overlap or no set satisfying size limits can yield `invalid_input`. Use the message to distinguish them. Global validation and resource errors can raise R conditions.

- `enrichment_overview(ora)` returns a data frame with `collection`, `status`, `terms`, `query`, `mapped_query`, `universe`, `mapped_universe`. Counts unavailable for invalid or failed entries are missing.
- `enrichment_terms(entry, term_ids = NULL, max_fdr = NULL, limit = 20L)` returns a data frame directly, one row per matching term. Standard clusterProfiler columns include character `ID`, `Description`, `GeneRatio`, `BgRatio`, `geneID` (slash-separated mapped hits), numeric `pvalue`, `p.adjust`, `qvalue`, `Count`. Native versions can add columns. Empty results can have zero columns. Check `entry$status` or the overview for the reason.
- `plot_enrichment_terms(entry)` takes the fitted entry. `plot_cluster_enrichment_heatmap(expression, marker_groups, enrichments = list(), top_terms = 3L)` uses a numeric feature × group matrix, a feature-named group vector and optional fitted entries keyed by marker group. It returns a grid grob.

## Shared mapping, coverage and expression policies

Create one `map_gene_ids()` result for the original feature universe. It is a serializable R list with no database connection. The default OrgDb loader requires version 3.22.0 or newer. `metadata` includes `ORGDBVERSION` for installed packages and the source fields exposed by the SQLite reference. Use `sqlite` only for an intentional species-matched custom reference. The resource notes identify the installed release.

- `gene_mapping_rows(mapping, ids = mapping$table$input_id)` returns a data frame in request order. `unmapped` means no hit in the source database, `ambiguous` means one input maps to several target IDs, and `not_in_mapping` means the given ID was absent from this reusable mapping. `matches` retains candidate IDs. `many_to_one` flags uniquely resolved rows with different source keys converging on one target. `duplicate_target` flags distinct input IDs with one target, including version aliases of the same source key. Collision flags are computed for the IDs being used. Repeated occurrences of the same ID in a table can still be annotated without implying different expression features.
- `gene_mapping_coverage(rows)` returns `input`, `mapped`, `mapped_fraction`, `unmapped`, `one_to_many`, `not_in_mapping`, `many_to_one`, and `duplicate_target`. Counts refer to input rows. The last two counts can overlap. The mapped fraction measures uniquely resolved inputs before duplicate handling.
- `annotate_gene_table(data, mapping, id_col = "gene")` returns a list with the original `table` plus character `mapped_id`, a row-aligned `mapping` data frame and a `summary`. It preserves row order and all original statistics. For ORA, unique mapped IDs can be deduplicated explicitly as sets; a GSEA ranking with shared target IDs needs a study-specific ranking rule. Fold changes or p-values from distinct tests are not pooled by this helper.
- `map_gene_matrix(expression, mapping, scale, duplicates = "error")` requires a named numeric feature × sample or feature × cell matrix. Supported input scales are `"counts"`, `"normalized"`, `"log_normalized"`. It returns the aligned `expression` matrix, per-input-feature `mapping` with `action`, `summary`, `scale` and `duplicates`. Matrix columns and their identifiers are unchanged. Unresolved features are excluded and their exact reasons remain in the mapping.
- Duplicate-target policy `"error"` requires a decision when targets collide. `"drop"` removes all colliding rows while retaining original values for other features. `"sum"` is available for raw nonnegative integer counts, and distinct input rows must represent distinct source keys. Different versions of the same source key require resolution upstream. Normalized and log-normalized values can use `"drop"` without inventing a new quantity. When pooling counts is justified, pool before normalization and record the library-size method. `summary$excluded` counts removed feature rows and `summary$collapsed` counts the reduction in row count due to pooling. `summary$output_features` can be zero if no feature survives.

## Available offline resources

| Entry point | Default resource | Species and IDs |
| --- | --- | --- |
| `gene_annotation("human")`, `gene_annotation("mouse")` | Bioconductor OrgDb 3.22.0 in the active environment, SQLite Ensembl source dated 2025-09-03 | Human or mouse, query supported fields via AnnotationDbi |
| `local_gmt_collections()` | Human MSigDB 2025.1.Hs GO, KEGG and Reactome files under the mounted Conda prefix | Human gene symbols |
| `nichenet_priors(species, weighted = FALSE)` | NicheNet v2, Zenodo 7074291, with optional weighted networks | Explicit human or mouse gene symbols |
| `collectri_network()` | CollecTRI, Zenodo 8192729 | Human gene symbols |

For custom GMT files, pass named `files`, `species`, `id_type`, and optionally a readable `directory`. For a custom regulon or resource directory, verify its release, species and IDs with the source before interpreting results.
