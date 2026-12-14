---
name: dataset-profiling
description: "Profile an unfamiliar Seurat dataset before choosing analyses. Inspect assays, layers, matrix sparsity, count-like values and missing annotations. Use confirmed metadata roles to inspect sample or donor replication and cell composition. Layer value profiling supports dense R matrices and dgCMatrix."
---

# Dataset profiling

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

`profile_sc_dataset()` returns a list with `dataset`, `matrix_profiles`, `metadata` and named `tables`. Use `dataset_profile_rows(profile)` for a data frame of annotation coverage, or pass a specific name such as `"donor_group.tsv"` when the corresponding roles were supplied.

For structured calls, pass the dataset as `obj`. The optional `mapping` uses role keys `donor`, `sample`, `group`, `cell_type`, `batch` and `time`. Values are confirmed metadata column names. For example, use `{"donor":"donor_id","group":"disease"}` if those roles are confirmed. Omit `mapping` to inspect available columns.

[Inputs, return fields and result states](references/interfaces.md).

## Inspect structure and metadata

Inspect dimensions, assays, exact layer names, reductions, spatial image names, and the uniqueness and alignment of cell and feature identifiers. Summarize metadata types, cardinality, missingness, finite numeric distributions and frequencies of relevant low-cardinality categories. Follow the user's data authorization. Page individual records when they are needed for the analysis.

Use the `matrix_profiles` output to check layer dimensions, range, sparsity and integer-like values. Verify raw-count provenance separately. Preserve sparse and split layers.

## Check the declared design

Resolve metadata roles against user declarations and actual columns. For example, `design$unit_field` and `design$group_field` identify the declared experimental-unit and group columns when provided. Confirm what each unit represents before calling it a donor. Keep unknown roles unresolved and seek confirmation when they affect inference.

- Inspect sample-to-donor, donor-to-group and group-to-batch relationships when the corresponding roles are confirmed. Report replication, missing design information and potential confounding. Verify pairing against the declared design and sampling scheme. Group overlap alone leaves pairing unresolved. Cells from the same experimental unit contribute to its description and cannot supply independent biological replicates.
- Summarize cell-type composition within samples and donors when the annotations and mappings support it. Include zero cell counts for assessed combinations within observed units and the defined category set. Report missing annotations and denominators separately. Pooled proportions describe the observed cells. Differential abundance and causal conclusions require separate supporting evidence.
