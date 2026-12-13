---
name: dataset-profiling
description: "Profile an unfamiliar Seurat dataset before choosing analyses. Inspect assays, layers, matrix sparsity, count-like values and missing annotations. Use confirmed metadata roles to inspect sample or donor replication and cell composition. Layer value profiling supports dense R matrices and dgCMatrix."
---

# Dataset profiling

## Interface at a glance

`profile_sc_dataset()` returns a list with `dataset`, `matrix_profiles`, `metadata` and named `tables`. Use `dataset_profile_rows(profile)` for a data frame of annotation coverage, or pass a specific name such as `"donor_group.tsv"` when the corresponding roles were supplied.

For structured calls, pass the dataset as `obj`. The optional `mapping` uses role keys `donor`, `sample`, `group`, `cell_type`, `batch` and `time`. Values are confirmed metadata column names. For example, use `{"donor":"donor_id","group":"disease"}` if those roles are confirmed. Omit `mapping` to inspect available columns.

[Inputs, return fields and result states](references/interfaces.md).

Use `execute_r` in the current persistent R session. Inspect the loaded Seurat object `obj` and the user-declared design `design` directly and preserve both bindings. Select checks that address the current uncertainty. Profiling can inform the next decision without prescribing an analysis sequence.

## Inspect structure and metadata

Inspect dimensions, assays, exact layer names, reductions, spatial image names, and the uniqueness and alignment of cell and feature identifiers. Summarize metadata types, cardinality, missingness, finite numeric distributions and frequencies of relevant low-cardinality categories. Follow the user's data authorization. Page individual records when they are needed for the analysis.

For expression layers relevant to the question, use `SeuratObject::LayerData(obj[[assay]], layer = layer)` after matching the exact assay and layer names. Check dimensions, identifiers, backend, non-finite values, range and fractions of zeros and integer-like values. With a `dgCMatrix`, inspect stored entries and include implicit zeros in the appropriate totals. Preserve sparse storage and split layers. Leave normalization and filtering to a separate justified analysis. Report unsupported backends and failed checks along with the scope assessed. Nonnegative integer-like values establish a count-like representation. Verify raw-count provenance separately from processing records or the data provider.

## Check the declared design

Resolve metadata roles against user declarations and actual columns. For example, `design$unit_field` and `design$group_field` identify the declared experimental-unit and group columns when provided. Confirm what each unit represents before calling it a donor. Keep unknown roles unresolved and seek confirmation when they affect inference.

- Inspect sample-to-donor, donor-to-group and group-to-batch relationships when the corresponding roles are confirmed. Report replication, missing design information and potential confounding. Verify pairing against the declared design and sampling scheme. Group overlap alone leaves pairing unresolved. Cells from the same experimental unit contribute to its description and cannot supply independent biological replicates.
- Summarize cell-type composition within samples and donors when the annotations and mappings support it. Include zero cell counts for assessed combinations within observed units and the defined category set. Report missing annotations and denominators separately. Pooled proportions describe the observed cells. Differential abundance and causal conclusions require separate supporting evidence.

## Optional resources

Use `read_skill_resource` to consult [profile_dataset.R](scripts/profile_dataset.R) for reusable checks. The standalone workflow expects a trusted local RDS and has its own [output contract](references/output-schema.md). Inspect the current execution output and any relevant artifact rows before drawing conclusions.

## Persistent R session

Source the helpers and implementation in `execute_r`. The examples use a Seurat
object `obj` and existing columns as indicated. Use the exact study labels.

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "dataset-profiling/scripts/profile_dataset.R"))

profile <- profile_sc_dataset(obj, list(donor = "unit", group = "condition",
                                       cell_type = "celltype"))
profile$dataset
schema_rows <- dataset_profile_rows(profile, limit = 8)
schema_rows[, c("column", "unique_nonmissing", "missing")]
dataset_profile_rows(profile, "donor_group.tsv")
save_sc_plot(plot_dataset_missingness(profile), "metadata_missingness")
```

`$tables` stores reusable TSV-shaped data frames. `missing` counts cells with
missing annotations. Count-like matrix values do not establish raw-count
provenance. The standalone command retains its JSON/TSV output contract.
