---
name: ligand-target-analysis
description: "Rank candidate ligands against a receiver target set using a supplied ligand-target prior."
---

# ligand target analysis

Run with the existing R execution tool. Examples use a run directory's archived Skill snapshot and inputs selected for the study.

```r
skill_root <- Sys.getenv("BDA_SKILL_ROOT", unset = "skills")
source(file.path(skill_root, "single-cell-visualization/scripts/common.R"))
source(file.path(skill_root, "ligand-target-analysis/scripts/ligand_target.R"))

l <- score_ligand_targets(prior, receiver_hits, receiver_tested)
top <- ligand_activities(l)
ligand_targets(l, top$ligand[1], limit = 10)
save_sc_plot(plot_ligand_activity(l), 'ligand_prior_scores')
```

Supply a versioned nonnegative ligand-by-target prior and receiver hits in a tested background. The score is Pearson correlation of prior weights with receiver hit membership over mapped background genes. Constant weights produce a missing score. This is the Pearson component, with no AUPR, sender inference, or causal validation.

[Method reference](https://github.com/saeyslab/nichenetr/blob/master/vignettes/ligand_activity_geneset.md)

## NicheNet and MultiNicheNet

Use nichenetr for native corrected-AUPR activity and ligand–target links. Its full Seurat wrapper uses native receiver differential expression and an expressed sender and receiver filter. Use MultiNicheNet for replicated multi-sample Sender–Receiver contrasts. The older supplied-prior Pearson helper remains separately named.

```r
source(file.path(skill_root, 'ligand-target-analysis/scripts/nichenet.R'))
fit <- run_nichenet(receiver_hits, tested_genes, receiver_expressed, sender_expressed)
nichenet_activities(fit)
nichenet_links(fit)
save_sc_plot(plot_nichenet_activities(fit), 'nichenet')
multi <- run_multinichenet(sce, 'cell_type', 'sample', 'condition', 'baseline', 'treated')
multinichenet_priorities(multi)
```

The default local human NicheNet v2 prior comes from Zenodo 7074291. Use `nichenet_priors('mouse')` with mouse symbols. The full Seurat wrapper also needs `weighted = TRUE`. Keep native activity/DE tables for results and report the reference and target. Match species and gene symbols between expression and priors. A priority or weighted link is a prediction. [Native prior source](https://zenodo.org/records/7074291) · [MultiNicheNet](https://github.com/saeyslab/multinichenetr)

The replicated MultiNicheNet fixture with the full human prior ran in isolation
with the existing `--memory-mb 8192` setting. It exceeded the default 4096 MiB
allocation. Larger inputs may need more memory.
