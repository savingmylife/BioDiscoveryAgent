# Output contract (v1.0)

`dataset_profile.json` is the primary result. Status is success, partial or failed. Success means inspection completed, not that downstream analyses are valid. Unknown metadata roles are listed in unresolved_roles. Matrix profiles contain numerical characteristics and unverified provenance. Unsupported backends are reported in warnings. Metadata includes low-cardinality frequencies and numeric quantiles; inspect QC columns through these summaries. No automatic metadata role inference is performed.

TSV artifacts are listed in artifacts. Cross-tabulations count cells, not independent replicates. Composition proportions use the complete-case cells in each row as denominator. Missing mapping values are excluded and their counts are recorded in design. Donor/group overlap requires design confirmation. Group/batch cross-tabulations require human or agent review for confounding. Spatial image names alone do not establish spatial analysis feasibility.

This implementation supports ordinary dense matrices and dgCMatrix layers; other backends are explicitly unassessed. Matrix statistics are exact for supported layers. Large dense layers may require substantial memory. No plots, automatic outlier calls, or formal statistical tests are produced.
