---
name: spatial-neighborhood
description: "Test whether annotated cell types or spots are spatially enriched or depleted as neighbors. Use directed k-nearest neighbors with within-block label permutations on coordinates, or native Giotto proximity enrichment on an existing annotated Giotto spatial network. The latter requires Giotto."
---

# spatial neighborhood

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

Both queries return data frames. For coordinate permutations, `spatial_neighbors()` reports `source`, `target`, `observed`, `expected`, `excess`, `p_enrichment`, `FDR`. For Giotto use `giotto_proximity_results()` and read `unified_int` and the separate upper and lower adjusted p-values.

Use `spatial_neighbor_composition()` for observed edge proportions by block and `spatial_abundance_colocation()` for continuous weights on an existing graph.

[Inputs, return fields and result states](references/interfaces.md).

Use spot-by-coordinate data and spot-named type and slice vectors. Coordinates must have comparable units within each slice. Observed and expected are directed edge counts. The one-sided p-value uses a plus-one permutation correction with FDR across ordered pairs. Labels must be exchangeable within blocks. Spatial proximity does not imply interaction or sample-level replication.

## Native Giotto proximity

Use a Giotto object with a spatial network and annotation column for native proximity enrichment. Giotto deduplicates edges and performs its own simulation. Use one physical slice or a network whose exchangeability assumptions are appropriate. Keep the separate FNN within-block method for a different null.

`original` is the observed contact count, `simulations` is the simulated baseline and `enrichm` the native enrichment/depletion. Adjusted higher and lower p-values remain separate. Use the retained Giotto model and native table for further spatial annotation. [Giotto function index](https://giottosuite.com/reference/)

## Reuse continuous RCTD weights

The coordinate rows and spot × cell-type weights are matched by fitted spot ID. `mean_product` summarizes continuous abundance at either end of directed neighbor edges. This is a descriptive graph summary. For categorical permutation tests, use `fit_spatial_neighborhood()` with independently assigned labels. For multiple slices, summarize separately or use unique spot IDs and explicit slice blocks.

[Continuous abundance fields and scale](references/interfaces.md).

Plot saved results with `plot_spatial_colocation()`.
