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

go <- list(terms = "go.gmt", species = species, id_type = "SYMBOL")
ora <- run_batch_enrichment(selected_genes, tested_genes, list(GO = go),
                            species = species, id_type = "SYMBOL")
if (ora$results$GO$status == "ok") save_sc_plot(plot_enrichment_terms(ora$results$GO), "go")
```

Each collection returns its status, term table and ID coverage when a test ran. Self-contained local collections work for GO, KEGG and Reactome. Input incompatibility is separate from computational failure and `no_significant_results`. Preserve the tables for comparison and redraw.
