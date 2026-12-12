---
name: functional-enrichment
description: "Run local-GMT GO, KEGG and Reactome overrepresentation with clusterProfiler, explicit tested background, matching species and identifier type, and reusable result tables."
---

# Functional enrichment

Supply selected genes, the eligible tested universe, species and exact ID type. Each named collection contains a local GMT or term-to-gene table plus matching species and identifier metadata.

After `load_skill`, run the example with `execute_r`. The isolated R Kernel mounts the run's Skill scripts at `/skills`. Source the shared helper first, once per R session. The relative default `skills` also works when replaying from the run directory with its snapshot. In reviewed mode, use `read_skill_resource` if the scripts are unavailable locally.

Use [scripts/enrichment.R](scripts/enrichment.R) and the [method notes](references/method.md).

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "functional-enrichment/scripts/enrichment.R"))

source(file.path(skill_root, "functional-enrichment/scripts/genes.R"))
# Use significant and tested feature IDs from the same completed edgeR contrast.
hits <- pseudobulk_genes(fit, max_fdr = 0.05, limit = NULL)$gene
map <- map_gene_ids(fit$tested_genes, "ENSEMBL", "SYMBOL", species = "human")
gene_mapping_overview(map)
background <- unique(stats::na.omit(unname(mapped_gene_ids(map))))
query <- unique(stats::na.omit(unname(mapped_gene_ids(map, hits))))
collections <- local_gmt_collections(c(GO = "msigdb-2025.1.Hs/msigdb-go.gmt",
                                       KEGG = "msigdb-2025.1.Hs/msigdb-kegg.gmt",
                                       Reactome = "msigdb-2025.1.Hs/msigdb-reactome.gmt"),
                                     "human", "SYMBOL")
if (length(query)) {
  ora <- run_batch_enrichment(query, background, collections, "human", "SYMBOL")
  enrichment_overview(ora)
  enrichment_terms(ora$results$GO)
  if (ora$results$GO$status == "ok") save_sc_plot(plot_enrichment_terms(ora$results$GO), "go")
}
```

Each collection returns its status, term table and ID coverage when a test ran. Self-contained local collections work for GO, KEGG and Reactome. Input incompatibility is separate from computational failure and `no_significant_results`. Preserve the tables for comparison and redraw.

`map_gene_ids()` preserves input order and reports `unique`, `unmapped` and
`ambiguous` with all matches in a list column. Only unique mappings produce a
`target_id`. It reads the installed human or mouse OrgDb SQLite file via
AnnotationDbi and records database metadata. A different database file can
be supplied explicitly. For an input already in the collection's ID type, use
those IDs directly.

`local_gmt_collections()` resolves registered, readable files under the active
Conda prefix's `share/biodiscovery/gene-sets` directory by default. The example
requires the indicated human MSigDB release to be pre-provisioned. Other
datasets can supply a readable directory or TERM2GENE data frames. Use the
same species and identifier type for query, tested background and collections.
The run retains each model and result table. The overview reports mapping
coverage and statuses, with missing coverage recorded as `NA` when unavailable.
