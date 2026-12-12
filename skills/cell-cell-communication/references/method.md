# Cell-cell communication method notes

For Ensembl assays, map to unambiguous species-matched symbols on a separate object or assay before calling CellChat. Retain one feature per symbol and record mapping losses. Use matching expression scales, database version, cell labels, annotations and minimum cells across groups. By default `population_size = TRUE` retains the original weighting; report sensitivity to group composition. The pathway comparison sums incoming or outgoing probabilities over shared named cell types on both axes. A missing cell type is excluded from comparison; a missing edge among comparable types has zero inferred probability. Differences and log2 fold changes with a small pseudocount are descriptive. A ligand-receptor edge query uses CellChat's per-group results; global ligand-receptor differential testing is outside this skill. Pooled CellChat inference does not prove physical interactions or between-donor significance. [CellChat tutorial](https://github.com/jinworks/CellChat/tree/main/tutorial).

Pass a character vector of pathway names as `signaling` to limit bubble plots to a readable subset of a computed result.

With `sample_col`, CellChat receives the supplied sample IDs within each group. Without it, the group is treated as a single pooled sample. Passing sample IDs does not turn the descriptive group comparison into an independent-sample test.
