---
name: functional-enrichment
description: "Identify overrepresented GO, KEGG or Reactome terms in a gene list using clusterProfiler and local GMT files or TERM2GENE tables. Match species and ID type to the tested gene background. Human and mouse ID mapping requires readable OrgDb SQLite annotations."
---

# Functional enrichment

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

`enrichment_overview(ora)` summarizes all collections. Pass a single collection such as `ora$results$GO` to `enrichment_terms()` and use the returned data frame directly. Gene mapping returns `map$table` for per-ID records. `mapped_gene_ids()` returns a named character vector, with `NA` for ambiguous or unmapped inputs.

[Inputs, return fields and result states](references/interfaces.md).

Supply selected genes, the eligible tested universe, species and exact ID type. Each named collection contains a local GMT or term-to-gene table plus matching species and identifier metadata.

[method notes](references/method.md)

Each collection returns its status, term table and ID coverage when a test ran. Self-contained local collections work for GO, KEGG and Reactome. Input incompatibility is separate from computational failure and `no_significant_results`. Preserve the tables for comparison and redraw.

`map_gene_ids()` preserves input order and reports `unique`, `unmapped` and
`ambiguous` with all matches in a list column. Only unique mappings produce a
`target_id`. It reads the installed human or mouse OrgDb SQLite file via
AnnotationDbi and records database metadata. A different database file can
be supplied explicitly. For an input already in the collection's ID type, use
those IDs directly.

`local_gmt_collections()` resolves registered, readable files under the active
Conda prefix's `share/biodiscovery/gene-sets` directory by default. Registered local collections must exist in the environment. Other
datasets can supply a readable directory or TERM2GENE data frames. Use the
same species and identifier type for query, tested background and collections.
The run retains each model and result table. The overview reports mapping
coverage and statuses, with missing coverage recorded as `NA` when unavailable.

## Reuse a differential expression result

The full table of a single completed contrast supplies both hits and the actual tested background. For Seurat RNA Wilcoxon, use the finite raw p-value rows from a two-sided result without outcome-dependent reporting filters. Select significant hits from those same rows.

For edgeR, use `fit$tested_genes` as the tested universe and significant genes from `pseudobulk_genes(fit, max_fdr = ..., limit = NULL)`. Match species and ID type across hits, background and gene sets. If mapping identifiers, apply one map to the whole tested universe, apply the same unique-mapping policy to hits, and record losses. A display page, significant-only output, or all assay features does not establish the actual tested universe.

## Reuse one annotation mapping

Create the mapping once from the shared feature universe. Store the mapping list in the R session or with `saveRDS()` for later use. Keep the source assay and DE statistics on their existing IDs.

The expression outputs keep the input sample or cell columns in order. `"drop"` excludes all rows of a shared target within that input. `"sum"` pools raw counts of distinct source genes and rejects multiple versions of the same source gene. If count pooling is appropriate for a normalized analysis, pool on the raw scale and normalize again. Use `mapped_gene_ids()` for lists and inspect the parallel mapping before choosing a rule for duplicate output IDs. [Mapping policies and resource versions](references/interfaces.md).

Use `map_gene_ranks(ranks, mapping, duplicates = "drop", min_coverage = 0.5)`
when exchanging signed rankings across identifier systems. Choose a coverage
threshold suitable for the study. The operation returns the named numeric
vector in `ranks`, row-level decisions in `mapping` and observed coverage in
`summary`. The default collision policy raises an error. The drop policy
excludes all entries involved in a collision. Pass the `ranks` field by object
reference to preranked GSEA.

Use `read_gmt_gene_sets(collection, pathways = NULL)` to load a collection
returned by `local_gmt_collections()`. Pass the selected collection via
`{"$ref":"X01","field":"Reactome"}`, using the actual result reference. To run
GSEA, pass the complete output from `map_gene_ranks()` and
`read_gmt_gene_sets()` as the `ranks` and `gene_sets` arguments. The structured
bundles carry species and identifier types that GSEA checks before testing.

`map_expression_profile(profile, mapping, duplicates = "drop")` takes a
pseudobulk profile and preserves its aligned sample metadata and expression
scale. Pass the profile's `feature_ids` field to `map_gene_ids()`. The
converted profile can go directly into `run_decoupler_tf()` with a matching
network. Inspect conversion coverage before interpreting the result.
