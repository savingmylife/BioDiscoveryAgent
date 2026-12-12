# dataset-profiling interfaces

`profile_sc_dataset(obj, mapping = list())` takes an in-memory Seurat object with feature × cell assay layers. `mapping` names confirmed metadata roles `donor`, `sample`, `group`, `cell_type`, `batch`, or `time`. Each value is one metadata column name. With no mapping, structure and coverage are still available.

The result list has `schema_version`, `status`, `dataset` (cell and feature counts, assay/reduction/image names, duplicate counts), `confirmed_metadata`, `unresolved_roles`, `metadata` (per-column type, missingness, distinct values and optional quantiles/frequencies), `matrix_profiles`, `design`, `analysis_prerequisites`, `tables`, `artifacts` and `warnings`. Matrix profiles are keyed by assay/layer and include dimensions, finite-value checks, range, zero/integer fractions and characteristics. `count_like` is a numerical classification and provenance remains `unverified`.

`dataset_profile_rows(result, table = "metadata_summary.tsv", limit = 20L)` returns a data frame. Available tables depend on the layers and the role mapping.

- `metadata_summary.tsv` has character `column`, `type` and numeric `unique_nonmissing`, `missing`.
- `matrix_summary.tsv` has `matrix`, `status`, `n_features`, `n_cells`, `characteristics`. An unsupported backend yields missing numerical fields and a warning. Profiles support dense R and dgCMatrix layers.
- Cross-tabs such as `donor_group.tsv` have two role columns and integer `n_cells`. Cross-tabs ending in `_cell_type.tsv` also have numeric `proportion` within the first role. Single-role summaries have `level`, `n_cells`.
- `plot_dataset_missingness()` returns a ggplot of counts of missing annotations.

`success` means inspection completed, `partial` means at least one layer assessment failed and other results are available. Invalid input can raise an error in-session and the CLI can record it as `failed`. These are descriptive outputs.
