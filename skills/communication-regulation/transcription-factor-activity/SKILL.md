---
name: transcription-factor-activity
description: "Estimate relative TF activity from signed regulon weights by univariate linear-model scoring."
---

# transcription factor activity

Run with the existing R execution tool. Examples use a run directory's archived Skill snapshot and inputs selected for the study.

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "transcription-factor-activity/scripts/tf_activity.R"))

activity <- estimate_tf_activity(profiles, regulon)
top <- tf_activities(activity)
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
save_sc_plot(plot_decoupler_tf(activity, top$source[1]), 'decoupler_tf')
```

The output preserves the native statistic name, regulator, profile, score and method-specific significance columns. The overlap count describes tested targets. Query weighted-method statistics separately. Use a matching offline network for other organisms. Activity is an inference from the target profiles. [CollecTRI resource](https://zenodo.org/records/8192729)
