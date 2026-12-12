---
name: transcription-factor-activity
description: "Estimate transcription-factor activity from expression profiles or signed contrasts with signed target regulons. Use univariate regression or decoupleR native ULM, MLM, weighted sum or mean, VIPER, and consensus. Requires a readable local human CollecTRI resource or supplied species-matched regulons."
---

# transcription factor activity

## Interface at a glance

`tf_activities()` and `decoupler_tf_results()` return data frames. The first uses `regulator`, `sample`, `activity`. Native decoupleR uses `source`, `condition` (input profile ID), `statistic`, `score` and method-specific statistics.

Use `summarize_tf_activity()` to compare profile-level scores by donor or condition and inspect the signed targets and their coverage.

[Inputs, return fields and result states](references/interfaces.md).

Run with the existing R execution tool. Examples use a run directory's archived Skill snapshot and inputs selected for the study.

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "transcription-factor-activity/scripts/tf_activity.R"))

activity <- estimate_tf_activity(profiles, regulon)
top <- tf_activities(activity)
if (nrow(top)) print(top[, c("regulator", "sample", "activity")])
if (nrow(top)) save_sc_plot(plot_tf_activity(activity, top$regulator[1]), 'tf_activity')
```

Use gene-by-sample or gene-by-contrast profiles and a regulon with regulator, target and signed weight columns. Non-target genes have zero weights in a regression. The score is the coefficient t-statistic. FDR is per profile, with missing values for degenerate fits. The output estimates regulon-associated activity, not binding or TF expression.

[Method reference](https://decoupler.scverse.org/en/v1.9.2/generated/decoupler.run_ulm.html)

## Native decoupleR with CollecTRI

Select ULM, MLM, WSUM, WMEAN, VIPER or consensus according to the desired activity statistic. Default CollecTRI is the versioned human paper resource read from the local Conda prefix. Scores use signed weights and gene IDs must match.

```r
source(file.path(skill_root, 'transcription-factor-activity/scripts/decoupler.R'))
activity <- run_decoupler_tf(profiles, method = 'ulm')
top <- decoupler_tf_results(activity)
if (nrow(top)) {
  print(top[, c("source", "condition", "statistic", "score")])
  p <- plot_decoupler_tf(activity, top$source[1])
  save_sc_plot(p, "decoupler_tf")
}
```

The output preserves the native statistic name, regulator, profile, score and method-specific significance columns. The overlap count describes tested targets. Query weighted-method statistics separately. Use a matching offline network for other organisms. Activity is an inference from the target profiles. [CollecTRI resource](https://zenodo.org/records/8192729)

## Reuse donor profiles

When a pseudobulk aggregate object already exists, source its Skill script and call `pseudobulk_profiles(pb, strata = list(celltype = selected_type), scale = "logCPM", normalization = "TMM")`. Pass `profiles$expression` directly to `run_decoupler_tf()`. Use a gene identifier system shared by the expression matrix and the regulon. `decoupler_tf_results(fit)$condition` contains the input **aggregate IDs**. Look up the original condition, donor or pair in `profiles$metadata` by those IDs. For `tf_activities()` the corresponding column is `sample`. Per-profile activity scoring uses the expression and regulon. Testing group differences requires the corresponding biological-unit design.

The default `collectri_network()` is the human symbol regulon from Zenodo 8192729. For Ensembl profiles, reuse the functional-enrichment Skill's `map_gene_matrix()` with the declared expression scale. For normalized pseudobulk profiles, an explicit `duplicates = "drop"` retains the existing values for unambiguous symbols. Review the returned coverage and pass the symbol matrix directly to `run_decoupler_tf()`. Use a matching signed regulon from the study for other species.

## Interpret TF activity by biological unit

```r
activity_summary <- summarize_tf_activity(activity, regulator = selected_regulator,
    metadata = profile_metadata, group_col = condition_col, unit_col = donor_col,
    reference = reference, target = target)
activity_summary$contrast
activity_summary$targets
save_sc_plot(plot_tf_activity_summary(activity_summary), "tf_activity_groups")
```
