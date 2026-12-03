---
name: dataset-profiling
description: Inspect a local Seurat RDS object to establish its structure, expression layers, metadata, biological replication, cellular composition and analysis prerequisites. Use when encountering an unfamiliar dataset or when its experimental design or expression representation is uncertain.
compatibility: R 4.4 or later, SeuratObject 5, Matrix and jsonlite; local trusted RDS files.
---

# Dataset profiling

Inspect the dataset before selecting analyses. Do not modify the source object or assume a disease, organism, gene or research hypothesis.

## Execution

Run from the skill directory:

```sh
Rscript scripts/profile_dataset.R /path/data.rds /path/output
```

Optional confirmed metadata mappings may be supplied as a third argument, a JSON file:

```json
{"donor":"patient_id","sample":"orig.ident","group":"condition","cell_type":"cell.type","batch":"batch","time":"time"}
```

These names are examples, not defaults. Inspect metadata first if roles are unknown. Never equate `orig.ident` with biological donor without confirmation. Only use trusted RDS inputs.

## Procedure

1. Inspect dimensions, assays, layers, reductions, spatial image names and identifiers.
2. Characterize each expression layer numerically. Distinguish count-like values from verified raw-count provenance. Never join layers, normalize or densify sparse matrices.
3. Summarize metadata cardinality, missingness, numerical distributions and low-cardinality category frequencies.
4. With confirmed mappings, inspect donor/group, sample/donor and group/batch relationships; quantify cellular composition by sample and donor, including observed zero-count combinations.
5. Report missing design information and potential confounding. Donor overlap across groups does not prove pairing. Cells are not independent biological replicates.
6. Read `dataset_profile.json` and inspect relevant TSV files before deciding on further analysis. See [output contract](references/output-schema.md).

## Interpretation and safeguards

- Pooled proportions are descriptive, not differential abundance evidence.
- Count-like layers are not proof of raw counts.
- Do not filter cells or samples, infer causal mechanisms, or prescribe a fixed downstream workflow.
- Unknown metadata roles must remain unknown. Request confirmation where necessary.
- Unsupported matrix backends or failed sections must be reported, not silently skipped.
- Use the human-provided research direction only in subsequent reasoning; this skill is research-direction agnostic.
