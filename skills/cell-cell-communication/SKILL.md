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

comm <- run_cellchat_comparison(obj, design$group_field, annotation,
  group_order = c(design$reference, design$target), species = "human")
edges <- cellchat_edges(comm, design$target, level = "ligand_receptor")
changes <- cellchat_pathway_change(comm, design$reference, design$target)
# For two successful groups in the declared order:
# save_sc_plot(plot_cellchat_bubble(comm, design$reference, design$target), "communication")
```

The grouped results keep CellChat objects and separate `invalid_input`, `failed` and `no_significant_results`. Merged order is explicit and merge errors are exposed. Query named groups for pathway or ligand-receptor edges; plot from existing objects.
