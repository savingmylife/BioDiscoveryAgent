---
name: expression-query
description: Query gene expression in an explicit Seurat assay and layer across selected cells and metadata groups. Use for exploratory expression summaries, not differential expression.
compatibility: R 4.4 or later, SeuratObject 5, Matrix and jsonlite; trusted local RDS files.
---

# expression-query

## Execution

Run from the skill directory with a fresh output directory:

```sh
Rscript scripts/query_expression.R input.rds output_dir query.json
```

Create the query from actual dataset identifiers and the human-provided research direction. Example only:

```json
{"assay":"RNA","layer":"data","genes":["GENE_A","GENE_B"],"filters":{"condition":["case","control"]},"group_by":["donor","condition"]}
```

Filters are AND across columns and OR within a column; omit filters to select all cells. Missing filter values are excluded. Omit group_by for a pooled summary. Missing grouping values require explicit resolution. Never modify the source object.

## Interpretation

Specify exact feature identifiers, assay and layer. Do not infer raw-count provenance or silently join split layers. Report missing genes and selected cells absent from the layer. Mean is on the stored scale; fraction_positive is the fraction strictly above zero, not necessarily detection. No hypothesis tests. Output expression_summary.tsv contains group fields, gene, n_cells, mean_value, fraction_positive.

Read result.json and relevant TSV rows before reasoning. Do not treat descriptive summaries as independent biological evidence or prescribe a fixed next analysis.

## Failure handling

Inspect status and error in result.json. A nonzero exit indicates failure; dependency or output-directory errors may occur before JSON is written. Never reuse stale output. See [output contract](references/output-schema.md).
