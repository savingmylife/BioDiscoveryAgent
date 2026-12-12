# differential-abundance interfaces

## limma and Propeller

- `fit_differential_abundance(composition, reference, target, paired = FALSE)` requires a sample-stratified composition list and distinct observed group labels. Each group needs at least two biological units and an estimable design. Set `paired = TRUE` only for complete pairs with the same unit ID in both groups.
- `fit_propeller(composition, reference, target, paired = FALSE, transform = "logit", robust = TRUE)` has the same design requirements and needs integer cell counts in `composition$table$n`. The other transform is `"asin"`.
- Both return lists with `samples` (one row per group and unit, columns `group`, `sample`, `condition`, `unit`), `proportions` (numeric cell type × sample fraction matrix), `design` (numeric sample × coefficient matrix), `table` (one row per cell type), comparison-label strings and a `paired` flag. The matrices align by sample IDs. Limma retains `fit` or `NULL`. Propeller retains integer-valued `counts` in the same orientation, the transform and method.
- `abundance_results(result, cell_types = NULL, max_fdr = NULL, limit = 20L)` returns a data frame with character `cell_type`, numeric `reference_mean`, `target_mean`, `transformed_effect`, `p_value`, `FDR`, `difference`, and logical `tested`. The means and difference are on the raw 0–1 fraction scale. The coefficient is target minus reference on the arcsine-square-root scale. Constant rows have `tested = FALSE` and missing inference fields. When all are constant the fit is `NULL`. An empty FDR-filtered table can also mean that tested rows missed the threshold.
- `propeller_results(result, cell_types = NULL, max_fdr = NULL, limit = 20L)` returns a data frame with `cell_type` and numeric `PropMean.conditionreference`, `PropMean.conditiontarget`, `PropRatio`, `Tstatistic`, `P.Value`, `FDR`. `PropMean.conditionreference` and `PropMean.conditiontarget` describe the fitted fractions, and `PropRatio` is target divided by reference. A positive `Tstatistic` favors the target on the transformed scale. Use `plot_abundance(result, cell_type)` with either fit.

## Milo

`fit_milo_abundance(sce, sample_col, group_col, reference, target, ...)` takes a SingleCellExperiment with cells in columns and a named cell × dimension reduction. Optional arguments are `reduction`, `k`, `d`, `prop`, `seed`, `covariates`, `sample_metadata` and `robust`. One condition per biological sample is required. Sample metadata for covariates is row-named by sample ID.

The list retains the native Milo `model`, sample-level `design` data frame, formula, contrast labels and settings. `milo_abundance_results(result, max_fdr = NULL, limit = 20L)` returns the neighborhood-level data frame with `Nhood`, `logFC`, `logCPM`, `F`, `PValue`, `FDR` and `SpatialFDR`. Positive logFC favors the target. SpatialFDR accounts for overlapping graph neighborhoods. Use `plot_milo_abundance()` for the neighborhood plot.

Invalid designs and engine failures raise errors. Successful native fits expose their own test statistics. A filtered table can have zero rows after a valid fit.

## Locate and inspect Milo neighborhoods

`milo_neighborhood_overview(result, cell_type_col = NULL, neighborhoods = NULL, max_fdr = NULL, limit = 12L, include_sample_counts = FALSE, sample_limit = 60L)` reads native neighborhood membership and sample counts. The main table retains the native statistics and adds cell count, reference/target sample coverage (samples with a nonzero count), and centroid of member cells in the first two axes of the fitted reduction. Use the original annotation field to obtain a `composition` table of cell types, counts and within-neighborhood fractions, including missing labels. Set `include_sample_counts = TRUE` for the optional bounded long table. Neighborhoods overlap and coverage counts are descriptive. Positive logFC favors the target. The plot uses centroid coordinates, membership size and signed logFC.
