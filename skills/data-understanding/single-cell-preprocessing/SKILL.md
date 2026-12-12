---
name: single-cell-preprocessing
description: "Filter and normalize a Seurat single-cell RNA object, with optional per-capture ambient RNA filtering, doublet classification and cell-cycle scoring. Use for raw RNA counts and QC."
---

# Single-cell preprocessing

Use raw counts with named cells and features. Inspect count depths, features, mitochondrial fraction and the capture column before choosing QC thresholds. Standard normalization and SCT are independent choices. Capture-level cleanup is opt-in. If features are Ensembl IDs, supply an ID-to-symbol vector through `feature_symbols` before applying mitochondrial filtering.

After `load_skill`, run the example with `execute_r`. The isolated R Kernel mounts the run's Skill scripts at `/skills`. Source the shared helper first, once per R session. The relative default `skills` also works when replaying from the run directory with its snapshot. In reviewed mode, use `read_skill_resource` if the scripts are unavailable locally.

Use [scripts/preprocess.R](scripts/preprocess.R) and the [method notes](references/method.md).

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "single-cell-preprocessing/scripts/preprocess.R"))

qc <- run_seurat_workflow(obj, ncount_rna_min = 0, nfeature_rna_min = 0,
                          percent_mt_max = NULL, nfeatures = 80)
preprocessing_overview(qc)
preprocessing_cells(qc, retained = TRUE, sort = "counts")
save_sc_plot(plot_preprocessing_qc(qc), "preprocessing_qc")
```

For `ok`, the Seurat object holds normalized expression and variable features. Its QC table retains passed and rejected cells. `no_cells_after_qc` and `no_cells_after_cleanup` mean the specified rules retained no cells. A package or computation error stops the call. Use the object for reclustering, expression plots or DE; use raw counts for pseudobulk.

The example uses permissive thresholds to demonstrate the interface. Choose QC
cutoffs for the actual data. Each `qc` row is a cell, with `total` raw counts,
`features` detected features, `passed_qc` and final `retained`. A missing
mitochondrial proportion, contamination estimate or doublet class means that
measurement was unavailable or not performed for the cell. Reuse `qc$object`
as the input to another Skill.
