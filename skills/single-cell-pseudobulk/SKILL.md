---
name: single-cell-pseudobulk
description: "Use for single-cell differential expression, experimental design, donor replication, paired samples, or pseudoreplication. Pseudobulk sums raw counts per sample and cell type while preserving the experimental unit for inference. 单细胞差异表达、实验设计、供者重复、生物学重复、配对设计、伪重复、伪批量、拟批量。"
---

# Single-cell experimental design and pseudobulk

Pseudobulk is an option for comparing expression within a cell type across
conditions in a multi-sample study. Sum raw RNA counts across cells belonging to
each analysis sample and cell type, then use a model that reflects the actual
replication and dependence. A sample-level or cell-level model that accounts
for the experimental design can also be appropriate. Cell-type abundance and
cluster-marker discovery address different questions.

- Identify where treatment or exposure varies independently. More cells
  improve measurement of a sample and cannot create independent biological
  replicates. Keep donor, specimen, condition, time and batch distinct.
- Select aggregation units from the design. Preserve within-donor contrasts
  across conditions or time. Pool technical splits only when justified.
- Match assay columns to metadata by identifier. Use raw counts appropriate to
  the count-based model and retain the link between aggregates and source cells.
- Interpret effect sizes and uncertainty for the stated contrast. Without
  biological replication, present descriptive differences and their limits.

Read only the reference relevant to the current question.

- [Experimental design](references/experimental-design.md) covers replication,
  pairing, confounding and model identifiability.
- [Aggregation](references/aggregation.md) covers count layers, grouping,
  alignment and checks using existing R tools.
- [Statistical inference](references/statistical-inference.md) covers model
  options, contrasts, effect thresholds and sensitivity analyses.
- [Troubleshooting](references/troubleshooting.md) covers object, matrix and
  model diagnostics.

Method overview and benchmarking sources are available in
[Single-cell Best Practices](https://www.sc-best-practices.org/conditions/differential-gene-expression/)
and [Crowell et al. (2020)](https://doi.org/10.1038/s41467-020-19894-4).
