---
name: differential-abundance
description: "Test changes in abundance across replicated samples. Use limma with arcsine-square-root fractions or native Propeller via speckle for annotated cell types, including complete pairs. Use miloR with a SingleCellExperiment embedding and sample labels to test overlapping neighborhoods."
---

# differential abundance

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

Pass a sample-level `cell_composition()` result and two group labels to limma or Propeller. Each row of `abundance_results()` is one cell type. The fractions are `reference_mean` and `target_mean`, and `difference` is target minus reference. The fit's top-level `reference` and `target` are group labels. Propeller and Milo return their own columns.

Use `milo_neighborhood_overview()` to inspect neighborhood cell composition, per-condition sample coverage and centroid coordinates alongside native logFC and SpatialFDR.

[Inputs, return fields and result states](references/interfaces.md).

Use a sample-level cell_composition() result with one independent biological unit per sample, or set paired = TRUE for complete within-unit pairs. Samples have equal weight. difference is mean target minus reference fraction; transformed_effect is the fitted contrast on the arcsine-square-root scale. Untestable types have missing significance values. Fractions do not measure absolute abundance.

[Method reference](https://bioconductor.org/packages/release/bioc/vignettes/speckle/inst/doc/speckle.html)

## Native Propeller and MiloR

Use native Propeller for whole cell-type fractions across biological samples. MiloR tests overlapping neighborhoods of a chosen embedding, with graph-adjusted SpatialFDR. Choose the method by the scientific unit of the contrast. The existing arcsine limma interface remains separate.

`composition` must contain sample-level counts; native Propeller supports logit or arcsine transforms and explicit complete pairs. Milo requires a SingleCellExperiment with a named embedding and replicated sample IDs in each group. Integrate Milo results by neighborhood ID in its retained model. A positive effect is target minus reference on the engine's reported scale. [MiloR reference](https://marionilab.github.io/miloR/) · [Propeller vignette](https://bioconductor.org/packages/release/bioc/vignettes/speckle/inst/doc/speckle.html)

Plot saved results with `plot_milo_neighborhoods()`.
