# Experimental design for single-cell comparisons

## Units and replication

Identify the unit assigned to a treatment, or independently sampled for an
observational comparison, from the study design. A donor may be the unit in a
between-person comparison. A matched ex vivo study may allocate interventions
to specimens from each donor, with donors providing independent replicated
within-donor contrasts. A condition label describes a treatment, exposure or
time point. A cell-type label identifies the population being compared. Neither
label identifies an independent replicate by itself.

Distinguish the donor, collected specimen, processing aliquot, sequencing
library and cell. Multiple biological specimens from one donor may be
informative but correlated. Library splits or repeated sequencing of the same
specimen improve technical precision. When the same molecules are represented
in multiple sequencing runs, reconcile them upstream to avoid counting a UMI
twice. Treating cells, aliquots or repeated measurements as independent
replicates can underestimate between-unit uncertainty and inflate significance.

Inspect the donor × condition and batch × condition tables for the retained
samples within each cell type. For complete within-donor pairs, a donor block
can account for donor baselines when estimating a common condition effect.
For repeated visits, crossed factors or multiple specimens per donor, choose a
representation of within-donor dependence that the sample size and design can
support. For between-donor conditions, donor fixed effects absorb the condition
indicator when each donor belongs to one condition. Adding a batch adjustment
cannot separate condition and batch if they coincide perfectly.

## Identifiability and limits

Use one metadata row per model observation. Examine factor levels, missing
values, cross-tabulations, and the model matrix for each analyzed subset.
A full-rank matrix means its columns are linearly independent. Check the
intended contrast, residual degrees of freedom, and independent replication
separately. Full rank alone gives no guarantee of adequate power or of the
absence of confounding.

For example, with complete matched pairs and a common within-donor condition
effect, inspect the design before fitting. Here `sample_meta` contains one row
per retained aggregate for one cell type, with donor and condition columns.

```r
local({
  m <- droplevels(sample_meta)
  print(with(m, table(donor, condition, useNA = "ifany")))
  X <- stats::model.matrix(~ factor(donor) + factor(condition), data = m)
  stopifnot(nrow(X) == nrow(m))
  print(colnames(X))
  r <- qr(X)$rank
  print(c(rank = r, columns = ncol(X), residual_df = nrow(X) - r))
})
```

With one donor per condition, differences can be reported for those donors.
With a single paired donor, a within-donor difference can be described.
In both cases, additional cells or random cell splits cannot estimate
between-donor variability in the condition effect. Population-level
differential-expression inference requires independent biological replication
and a design that identifies the comparison.

## Sources

- [Single-cell Best Practices, differential gene expression](https://www.sc-best-practices.org/conditions/differential-gene-expression/)
- [Squair et al. (2021), Confronting false discoveries in single-cell differential expression](https://doi.org/10.1038/s41467-021-25960-2)
- [Zimmerman et al. (2021), A practical solution to pseudoreplication bias in single-cell studies](https://doi.org/10.1038/s41467-021-21038-1)
- [DESeq2 vignette, model matrix rank and multi-factor designs](https://bioconductor.org/packages/release/bioc/vignettes/DESeq2/inst/doc/DESeq2.html)
