# Donor-level differential expression

The fixed Python entry point is biodiscovery.differential_expression.run_skill.
Provide a local h5ad, existing output directory, observed cell-type, group and donor columns, and two distinct case and control labels. This implementation requires an unpaired design and a sparse raw count matrix. Inspect assay provenance before interpretation.

Aggregate counts within donor and cell type. Retain libraries with at least 20 cells and positive size, and require three eligible donors in each group. Retain genes reaching one count per million in at least three eligible libraries. Test the difference in mean log2(CPM + 1) between cases and controls with a two-sided Welch test. Apply Benjamini–Hochberg to finite tests across all analyzed cell types and genes. The effect column reports the difference on this transformed scale.

The sample summary includes library size and cell count before filtering. Gene results carry the donor-level matrix filename. Undefined tests carry a status and missing probability. Small donor groups, uncontrolled covariates, composition shifts, cell annotation error and selection after testing limit interpretation. Independent donor cohorts are needed for validation.

Version 2 also saves the finite signed Welch statistic from the same test in `welch_t` for downstream ranking. Nonfinite statistics are stored as missing.
