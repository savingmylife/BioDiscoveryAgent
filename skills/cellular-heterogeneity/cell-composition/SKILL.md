---
name: cell-composition
description: "Describe how annotated cell types are distributed across groups or biological samples in Seurat. Compute cell counts and within-group or within-sample fractions, compare group proportions, and redraw bar or alluvial plots from saved tables. Alluvial plots require ggalluvial."
---

# Cell composition

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

`cell_composition()` returns a list. Use `composition_rows()` for the data frame with `group`, `sample`, `cell_type`, `n`, `total`, `relative_freq`. With `sample_col` this produces one result at sample level for differential-abundance input or sample plots. Omit `sample_col` in a separate call for pooled group-level changes and plots. `composition_change()` expects a group-level result and uses `reference` and `target` as fraction column names.

[Inputs, return fields and result states](references/interfaces.md).

Supply metadata columns naming the grouping and the cell-type annotation. Supply a sample column to retain sample-level denominators. Optional `group_order` and `cell_type_order` are explicit display orders.

[method notes](references/method.md)

The table has group, sample, cell type, count, total and relative frequency. Zero-count cell types are included for observed strata, and omitted missing annotations are counted. The group-level plot is descriptive. Use `flow = FALSE` for stacked bars without ggalluvial.

`sample = NA` identifies intentionally pooled group-level rows. `composition_change()` is
target minus reference in fraction units, with no sample-level significance test.
