---
name: dataset-profiling
description: Inspect a Seurat object in the current R session to establish its structure, expression layers, metadata, biological replication, cellular composition and analysis prerequisites. Use when the dataset, experimental design or expression representation is unfamiliar.
---

# Dataset profiling

Use `execute_r` in the current persistent R session. Inspect the loaded Seurat object `obj` and the user-declared design `design` directly and preserve both bindings. Select checks that address the current uncertainty. Profiling can inform the next decision without prescribing an analysis sequence.

## Inspect structure and metadata

Inspect dimensions, assays, exact layer names, reductions, spatial image names, and the uniqueness and alignment of cell and feature identifiers. Summarize metadata types, cardinality, missingness, finite numeric distributions and frequencies of relevant low-cardinality categories. Follow the user's data authorization. Page individual records when they are needed for the analysis.

```r
local({
  md <- obj[[]]
  assays <- SeuratObject::Assays(obj)
  print(list(
    dimensions = dim(obj),
    layers = setNames(lapply(assays, function(a) SeuratObject::Layers(obj[[a]])), assays),
    reductions = SeuratObject::Reductions(obj),
    images = names(obj@images),
    aligned_metadata = identical(rownames(md), colnames(obj)),
    duplicated_cells = anyDuplicated(colnames(obj)) > 0L,
    duplicated_default_features = anyDuplicated(rownames(obj)) > 0L
  ))
  print(utils::head(data.frame(
    field = names(md),
    missing = vapply(md, function(x) sum(is.na(x)), numeric(1)),
    distinct = vapply(md, function(x) length(unique(x[!is.na(x)])), integer(1))
  ), 20L))
})
```

For expression layers relevant to the question, use `SeuratObject::LayerData(obj[[assay]], layer = layer)` after matching the exact assay and layer names. Check dimensions, identifiers, backend, non-finite values, range and fractions of zeros and integer-like values. With a `dgCMatrix`, inspect stored entries and include implicit zeros in the appropriate totals. Preserve sparse storage and split layers. Leave normalization and filtering to a separate justified analysis. Report unsupported backends and failed checks along with the scope assessed. Nonnegative integer-like values establish a count-like representation. Verify raw-count provenance separately from processing records or the data provider.

## Check the declared design

Resolve metadata roles against user declarations and actual columns. For example, `design$unit_field` and `design$group_field` identify the declared experimental-unit and group columns when provided. Confirm what each unit represents before calling it a donor. Keep unknown roles unresolved and seek confirmation when they affect inference.

```r
local({
  md <- obj[[]]
  fields <- c(design$unit_field, design$group_field)
  if (length(fields) != 2L || !all(fields %in% names(md))) {
    stop("Experimental-unit or group field is unresolved")
  }
  unit_group <- md[, fields, drop = FALSE]
  complete <- stats::complete.cases(unit_group)
  observed_pairs <- unique(unit_group[complete, , drop = FALSE])
  print(list(
    cells_missing_unit_or_group = sum(!complete),
    units_per_group = table(as.character(observed_pairs[[2L]])),
    units_in_multiple_groups = sum(table(observed_pairs[[1L]]) > 1L)
  ))
})
```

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
dataset_profile_rows(profile, limit = 8)
save_sc_plot(plot_dataset_missingness(profile), "metadata_missingness")
```

`$tables` stores reusable TSV-shaped data frames. `missing` counts cells with
missing annotations. Count-like matrix values do not establish raw-count
provenance. The standalone command retains its JSON/TSV output contract.
