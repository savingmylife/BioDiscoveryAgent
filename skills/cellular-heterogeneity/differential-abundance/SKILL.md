---
name: differential-abundance
description: "Compare sample-level cell-type proportions with arcsine-square-root limma."
---

# differential abundance

Run with the existing R execution tool. Examples use a run directory's archived Skill snapshot and inputs selected for the study.

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "differential-abundance/scripts/abundance.R"))

da <- fit_differential_abundance(composition, reference = 'baseline', target = 'treated')
abundance_results(da, max_fdr = 0.05)
save_sc_plot(plot_abundance(da, da$table$cell_type[1]), 'sample_abundance')
```

Use a sample-level cell_composition() result with one independent biological unit per sample, or set paired = TRUE for complete within-unit pairs. Samples have equal weight. difference is mean target minus reference fraction; transformed_effect is the fitted contrast on the arcsine-square-root scale. Untestable types have missing significance values. Fractions do not measure absolute abundance.

[Method reference](https://bioconductor.org/packages/release/bioc/vignettes/speckle/inst/doc/speckle.html)

## Native Propeller and MiloR

Use native Propeller for whole cell-type fractions across biological samples. MiloR tests overlapping neighborhoods of a chosen embedding, with graph-adjusted SpatialFDR. Choose the method by the scientific unit of the contrast. The existing arcsine limma interface remains separate.

```r
source(file.path(skill_root, 'differential-abundance/scripts/native_abundance.R'))
prop <- fit_propeller(composition, 'baseline', 'treated', transform = 'logit')
propeller_results(prop, max_fdr = 0.1)
save_sc_plot(plot_abundance(prop, prop$table$cell_type[1]), 'propeller')
milo <- fit_milo_abundance(sce, 'sample', 'condition', 'baseline', 'treated', d = 10L)
milo_abundance_results(milo)
save_sc_plot(plot_milo_abundance(milo), 'milo')
```

`composition` must contain sample-level counts; native Propeller supports logit or arcsine transforms and explicit complete pairs. Milo requires a SingleCellExperiment with a named embedding and replicated sample IDs in each group. Integrate Milo results by neighborhood ID in its retained model. A positive effect is target minus reference on the engine's reported scale. [MiloR reference](https://marionilab.github.io/miloR/) · [Propeller vignette](https://bioconductor.org/packages/release/bioc/vignettes/speckle/inst/doc/speckle.html)
