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

by_group <- cell_composition(obj, "condition", "celltype")
by_sample <- cell_composition(obj, "condition", "celltype", sample_col = "unit")
composition_overview(by_sample)
composition_rows(by_sample, sort = "frequency", limit = 8)
groups <- unique(as.character(by_group$table$group))
if (length(groups) >= 2) composition_change(by_group, reference = groups[1], target = groups[2])
save_sc_plot(plot_sample_composition(by_sample), "composition_by_sample")
save_sc_plot(plot_cell_type_sankey(by_group), "composition_by_group")
```

The table has group, sample, cell type, count, total and relative frequency. Zero-count cell types are included for observed strata, and omitted missing annotations are counted. The group-level plot is descriptive. Use `flow = FALSE` for stacked bars without ggalluvial.

This example uses the metadata columns `condition`, `celltype` and `unit`.
`composition_rows()` returns a data frame with `group`, `sample`, `cell_type`,
`n`, `total` and `relative_freq` (0–1). `sample = NA` identifies group-level rows.
It does not indicate a missing biological sample. `composition_change()` is
target minus reference in fraction units, with no sample-level significance test.
