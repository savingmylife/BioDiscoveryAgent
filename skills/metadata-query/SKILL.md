---
name: metadata-query
description: Filter and summarize Seurat cell metadata using arbitrary columns. Use to inspect sample representation, cell composition, cross-tabulations and numeric metadata.
compatibility: R 4.4 or later, SeuratObject 5, Matrix and jsonlite; trusted local RDS files.
---

# metadata-query

## Execution

Run from the skill directory with a fresh output directory:

```sh
Rscript scripts/query_metadata.R input.rds output_dir query.json
```

Create the query from actual dataset identifiers and the human-provided research direction. Example only:

```json
{"filters":{"condition":["case","control"]},"group_by":["sample","cell_type"],"numeric_columns":["nCount_RNA"]}
```

Filters are AND across columns and OR within a column; omit filters to select all cells. Missing filter values are excluded. Omit group_by for a pooled summary. Missing grouping values require explicit resolution. Never modify the source object.

## Interpretation

Group counts and fractions use selected cells as denominator. For within-sample proportions, divide each count by the sum for that sample or query each sample separately. Absent combinations are not emitted; do not infer structural zeros. Numeric summaries exclude nonfinite values and report missingness. Output group_summary.tsv and optional numeric_summary.tsv. No differential abundance tests.

Read result.json and relevant TSV rows before reasoning. Do not treat descriptive summaries as independent biological evidence or prescribe a fixed next analysis.

## Failure handling

Inspect status and error in result.json. A nonzero exit indicates failure; dependency or output-directory errors may occur before JSON is written. Never reuse stale output. See [output contract](references/output-schema.md).
