# Output contract

result.json contains schema_version, status (success, partial or failed), provenance and, on successful execution, query, counts, preview (at most 30 rows), artifacts and warnings. Failed results contain error. TSV files contain full summaries. Partial expression results identify missing genes and excluded layer cells.

Group counts and fractions use selected cells as denominator. For within-sample proportions, divide each count by the sum for that sample or query each sample separately. Absent combinations are not emitted; do not infer structural zeros. Numeric summaries exclude nonfinite values and report missingness. Output group_summary.tsv and optional numeric_summary.tsv. No differential abundance tests.

Use a new empty output directory per invocation. JSON null denotes unavailable numeric values.
