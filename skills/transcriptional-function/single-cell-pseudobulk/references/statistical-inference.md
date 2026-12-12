# Inference from pseudobulk RNA counts

## Models, normalization and filtering

For a cell type with informative replicated samples, model one column per
aggregate and account for the design. Compare the aggregate counts and sample
metadata after matching column IDs. Inspect per-sample library sizes and
whether a few genes dominate particular libraries.

- **edgeR** uses negative-binomial count models. Its quasi-likelihood framework
  accounts for uncertainty in dispersion. Effective library sizes can account
  for composition differences, for example with TMM normalization.
  `filterByExpr()` can use the groups or design pertinent to the comparison.
- **DESeq2** uses negative-binomial generalized linear models. The ordinary
  matrix input is nonnegative, unnormalized integer counts. Size factors
  normalize for library differences, with median-ratio estimation as the
  default. Independent filtering in `results()` is distinct from removing
  uninformative features before fitting. Report which genes were tested.
- **limma-voom** starts from counts with library-size information, optionally
  in a normalized edgeR `DGEList`. It models the log-count mean–variance
  relationship and supplies precision weights for linear modeling. A
  pre-normalized log-expression layer bypasses the count-to-log conversion and
  does not provide the inputs that ordinary `voom()` expects.

Filtering should account for expression across independent samples in the
comparison, rather than relying on numbers of cells or total reads alone.
Very low coverage can make a cell-type comparison unreliable for some samples.
Use context-appropriate criteria and report exclusions by condition and
donor. Standard normalization targets relative expression and usually relies
on assumptions about the distribution of changes. Interpret global shifts
in absolute RNA abundance only with appropriate calibration or evidence.

## Contrasts, effects and multiplicity

State which populations, conditions and time points are compared, which
covariates are held fixed, and which level is the reference. The design
matrix defines model coefficients, and a contrast defines the quantity tested.
For an interaction, a condition coefficient may describe the effect at the
reference time only. A difference of condition effects across times uses an
interaction contrast. Verify coefficient names from the fitted model and
confirm the direction with sample-level expression summaries.

Report signed log2 fold changes, uncertainty where available, raw P values
and multiplicity-adjusted results. Specify the family of tests for the
claimed FDR. Adjusting within each cell type or contrast does not establish
study-wide FDR across all genes, cell types and contrasts.

Testing a zero effect and filtering significant results by observed absolute
fold change differs from directly testing whether the true effect exceeds a
prespecified magnitude. For the latter, consider `edgeR::glmTreat()`,
`limma::treat()` or DESeq2 Wald results with `lfcThreshold` and
`altHypothesis = "greaterAbs"`, checking the installed version's help for
its null and test options. Choose the threshold on the log2 scale for the
scientific question. Fold-change shrinkage for estimation is a separate
operation.

## Interpretation and sensitivity

A differential-expression result is evidence of an expression difference
for the measured population and modeled comparison under stated assumptions.
It can reflect shifts in subtype proportions within a broad label or changes
in expression within cells. A coordinated expression pattern can support a
hypothesis about functional state without directly measuring function.
Mechanistic causal claims require design or evidence that identifies the
mechanism beyond the expression association.

Choose sensitivity analyses tied to specific uncertainties. Leave one donor
out to assess single-donor influence if the remaining design identifies the
same contrast. Vary justified low-expression or low-coverage criteria to
assess selection sensitivity. Compare models or normalization approaches to
assess modeling assumptions, while holding the biological contrast fixed.
Compare justified cell-type definitions to assess composition sensitivity,
and state when this changes the population being estimated. Agreement among
analyses of the same data does not provide independent replication.

## Sources

- [edgeR User's Guide, normalization, filtering, quasi-likelihood and glmTreat](https://bioconductor.org/packages/release/bioc/vignettes/edgeR/inst/doc/edgeRUsersGuide.pdf)
- [DESeq2 vignette, multi-factor designs, independent filtering and threshold-based Wald tests](https://bioconductor.org/packages/release/bioc/vignettes/DESeq2/inst/doc/DESeq2.html)
- [limma User's Guide, voom, contrasts and treat](https://bioconductor.org/packages/release/bioc/vignettes/limma/inst/doc/usersguide.pdf)
- [Crowell et al. (2020), multi-sample differential state analysis](https://doi.org/10.1038/s41467-020-19894-4)

## edgeR entry

`fit_pseudobulk_edger()` tests one target-minus-reference contrast on the
retained aggregates. Select the intended stratum explicitly if aggregation
included multiple cell populations. A positive logFC favors the target.
Choose paired analysis explicitly for within-unit designs. An unpaired model
rejects repeated unit IDs. The function aligns by stable aggregate ID before
building the design and checks rank, residual degrees of freedom and library
sizes before fitting. Use `tested_genes` when selecting an enrichment
background. See the [edgeR User's Guide](https://bioconductor.org/packages/release/bioc/vignettes/edgeR/inst/doc/edgeRUsersGuide.pdf).
