---
name: cell-composition
description: "Compute cell-type counts and proportions by group or by sample within group, and draw composition bars or alluvial flows from the saved table."
---

# Cell composition

Supply metadata columns naming the grouping and the cell-type annotation. Supply a sample column to retain sample-level denominators. Optional `group_order` and `cell_type_order` are explicit display orders.

After `load_skill`, run the example with `execute_r`. The isolated R Kernel mounts the run's Skill scripts at `/skills`. Source the shared helper first, once per R session. The relative default `skills` also works when replaying from the run directory with its snapshot. In reviewed mode, use `read_skill_resource` if the scripts are unavailable locally.

Use [scripts/composition.R](scripts/composition.R) and the [method notes](references/method.md).

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "cell-composition/scripts/composition.R"))

by_group <- cell_composition(obj, design$group_field, annotation)
by_sample <- cell_composition(obj, design$group_field, annotation, sample_col = sample_field)
p <- plot_cell_type_sankey(by_group)
save_sc_plot(p, "composition", width = 10, height = 5)
```

The table has group, sample, cell type, count, total and relative frequency. Zero-count cell types are included for observed strata, and omitted missing annotations are counted. The group-level plot is descriptive. Use `flow = FALSE` for stacked bars without ggalluvial.
