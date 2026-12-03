# Output contract

result.json contains schema_version, status (success, partial or failed), provenance and, on successful execution, query, counts, preview (at most 30 rows), artifacts and warnings. Failed results contain error. TSV files contain full summaries. Partial expression results identify missing genes and excluded layer cells.

Specify exact feature identifiers, assay and layer. Do not infer raw-count provenance or silently join split layers. Report missing genes and selected cells absent from the layer. Mean is on the stored scale; fraction_positive is the fraction strictly above zero, not necessarily detection. No hypothesis tests. Output expression_summary.tsv contains group fields, gene, n_cells, mean_value, fraction_positive.

Use a new empty output directory per invocation. JSON null denotes unavailable numeric values.
