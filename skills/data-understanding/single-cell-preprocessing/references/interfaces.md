# single-cell-preprocessing interfaces

`run_seurat_workflow(seurat_obj, ...)` requires a Seurat feature × cell raw count layer. Optional controls are `method` (`"standard"` or `"SCT"`), `assay`, `species`, `sample_col`, `ncount_rna_min`, `ncount_rna_max`, `nfeature_rna_min`, `nfeature_rna_max`, `percent_mt_max`, `decontX_threshold`, `doublet_rate`, `cell_cycle_genes`, `vars_to_regress`, `nfeatures`, `feature_symbols` and `verbose`. Optional decontX/scDblFinder operate within the supplied capture column. Gene symbols can be supplied as a feature-named character vector. Cell-cycle scoring takes a list with character `s.genes` and `g2m.genes` gene vectors.

The return list contains the Seurat `object` or `NULL`, character `status`, and `qc` data frame. `ok` retains cells after normalization. `no_cells_after_qc` and `no_cells_after_cleanup` retain the QC table and return a NULL object. Invalid inputs and engine failures raise errors. There is no significance test.

- `preprocessing_cells(result, retained = NULL, sort = "stored", limit = 20L)` returns that data frame, filtered or ordered by `"mt"` or `"counts"` on request. Columns are character `cell_id` and `doublet_class`, numeric `total` UMI counts, `features` detected features, `percent.mt`, `percent.ribo`, `percent.hb` on a 0–100 scale, `contamination` on a 0–1 scale, logical `passed_qc` and `retained`. Missing fractions or cleanup assessments are `NA`.
- `preprocessing_overview(result)` returns a data frame with `status`, `cells`, `retained`, `excluded`, `mt_observed`. `plot_preprocessing_qc()` returns a ggplot.
