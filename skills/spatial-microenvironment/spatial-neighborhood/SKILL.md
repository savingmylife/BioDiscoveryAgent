---
name: spatial-neighborhood
description: "Measure spatial k-nearest-neighbor contacts and test enrichment against within-block label permutations."
---

# spatial neighborhood

Run with the existing R execution tool. Examples use a run directory's archived Skill snapshot and inputs selected for the study.

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "spatial-neighborhood/scripts/neighborhood.R"))

space <- fit_spatial_neighborhood(coordinates, spot_type, blocks = slice, k = 6L)
spatial_neighbors(space)
save_sc_plot(plot_spatial_neighbors(space), 'neighbor_contacts')
```

Use spot-by-coordinate data and spot-named type and slice vectors. Coordinates must have comparable units within each slice. Observed and expected are directed edge counts. The one-sided p-value uses a plus-one permutation correction with FDR across ordered pairs. Labels must be exchangeable within blocks. Spatial proximity does not imply interaction or sample-level replication.

## Native Giotto proximity

Use a Giotto object with a spatial network and annotation column for native proximity enrichment. Giotto deduplicates edges and performs its own simulation. Use one physical slice or a network whose exchangeability assumptions are appropriate. Keep the separate FNN within-block method for a different null.

```r
source(file.path(skill_root, 'spatial-neighborhood/scripts/giotto.R'))
fit <- fit_giotto_proximity(giotto_object, 'cell_type', spatial_network = 'Delaunay_network')
giotto_proximity_results(fit)
save_sc_plot(plot_giotto_proximity(fit), 'giotto_proximity')
```

`original` is the observed contact count, `simulations` is the simulated baseline and `enrichm` the native enrichment/depletion. Adjusted higher and lower p-values remain separate. Use the retained Giotto model and native table for further spatial annotation. [Giotto function index](https://giottosuite.com/reference/)
