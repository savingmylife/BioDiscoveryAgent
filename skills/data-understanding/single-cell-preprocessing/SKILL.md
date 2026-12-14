---
name: single-cell-preprocessing
description: "QC raw human or mouse single-cell RNA counts in Seurat, then log-normalize or run SCTransform. Inspect counts, detected genes and mitochondrial fraction. Optional decontX and scDblFinder require their R packages and capture labels. Cell-cycle scoring uses supplied gene sets."
---

# Single-cell preprocessing

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

`run_seurat_workflow()` returns `status`, `object` (a Seurat object when retained cells remain), and `qc` (a data frame for all input cells). Use `preprocessing_cells()` for QC rows, then `qc$object` for downstream Seurat calls after checking status.

[Inputs, return fields and result states](references/interfaces.md).

Use raw counts with named cells and features. Inspect count depths, features, mitochondrial fraction and the capture column before choosing QC thresholds. Standard normalization and SCT are independent choices. Capture-level cleanup is opt-in. If features are Ensembl IDs, supply an ID-to-symbol vector through `feature_symbols` before applying mitochondrial filtering.

[method notes](references/method.md)

For `ok`, the Seurat object holds normalized expression and variable features. Its QC table retains passed and rejected cells. `no_cells_after_qc` and `no_cells_after_cleanup` mean the specified rules retained no cells. A package or computation error stops the call. Use the object for reclustering, expression plots or DE; use raw counts for pseudobulk.

Choose QC
cutoffs for the actual data. Each `qc` row is a cell, with `total` raw counts,
`features` detected features, `passed_qc` and final `retained`. A missing
mitochondrial proportion, contamination estimate or doublet class means that
measurement was unavailable or not performed for the cell. Reuse `qc$object`
as the input to another Skill.
