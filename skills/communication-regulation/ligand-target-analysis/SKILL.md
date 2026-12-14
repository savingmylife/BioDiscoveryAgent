---
name: ligand-target-analysis
description: "Prioritize ligands that may explain a receiver gene response. Use NicheNet corrected AUPR and target links from gene lists or annotated Seurat contrasts, MultiNicheNet for replicated sample-level contrasts, or Pearson scoring with a supplied prior. Native workflows need readable species-matched priors. The tested human MultiNicheNet run needed more than 4 GiB."
---

# ligand target analysis

Use column names and group labels verified in the dataset and declared design.

## Interface at a glance

Use `ligand_activities()` for supplied-prior Pearson scores (`ligand`, `score`). Native `nichenet_activities()` uses `test_ligand` and `aupr_corrected`. `nichenet_links()` returns `ligand`, `target`, `weight`. `multinichenet_priorities()` returns a separate sender/receiver table. These queries return tabular rows directly.

`nichenet_signal_overlap()` links selected CellChat ligand–receptor rows to independently fitted NicheNet activity and target scores for exploration.

[Inputs, return fields and result states](references/interfaces.md).

Supply a versioned nonnegative ligand-by-target prior and receiver hits in a tested background. The score is Pearson correlation of prior weights with receiver hit membership over mapped background genes. Constant weights produce a missing score. This is the Pearson component, with no AUPR, sender inference, or causal validation.

[Method reference](https://github.com/saeyslab/nichenetr/blob/master/vignettes/ligand_activity_geneset.md)

## NicheNet and MultiNicheNet

Use nichenetr for native corrected-AUPR activity and ligand–target links. Its full Seurat wrapper uses native receiver differential expression and an expressed sender and receiver filter. Use MultiNicheNet for replicated multi-sample Sender–Receiver contrasts. The older supplied-prior Pearson helper remains separately named.

The default local human NicheNet v2 prior comes from Zenodo 7074291. Use `nichenet_priors('mouse')` with mouse symbols. The full Seurat wrapper also needs `weighted = TRUE`. Keep native activity/DE tables for results and report the reference and target. Match species and gene symbols between expression and priors. A priority or weighted link is a prediction. [Native prior source](https://zenodo.org/records/7074291) · [MultiNicheNet](https://github.com/saeyslab/multinichenetr)

The replicated MultiNicheNet fixture with the full human prior ran in isolation
with the existing `--memory-mb 8192` setting. It exceeded the default 4096 MiB
allocation. Larger inputs may need more memory.

## Reuse a CellChat sender–receiver result

From the CellChat Skill, query ligand–receptor edges for a chosen condition, sender and receiver. Filter the native NicheNet prior to those exact ligand–receptor pairs, after reconciling identifier systems. Multi-subunit or complex labels need explicit mapping to comparable IDs before use.

`sender_expressed` and `receiver_expressed` are character gene sets from the matching original **cell-level** expression and population/condition annotations. Use `cellchat_inputs()` to recover aligned feature symbols and cell metadata if needed, then apply the study's chosen expression prevalence. `receiver_hits` and `receiver_tested` come from the receiver response contrast, such as its own sample-level edgeR fit. The edge table supplies candidates and direction. It carries neither the receiver response hits nor its tested background.

NicheNet v2's `nichenet_priors(species)` supplies matching human or mouse symbol resources. Reuse an existing `map_gene_ids()` result for sender/receiver gene lists and response/background IDs. Inspect the candidate mappings and record exclusions before taking unique mapped symbols for each gene set. Preserve the same mapping policy for the receiver response and its tested background.

Plot saved results with `plot_ligand_activity()`, `plot_nichenet_activities()`.
