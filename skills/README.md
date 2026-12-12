# Skill Library V3

The repository groups 23 Skills by capability. Discovery continues to use each
Skill name. The isolated Kernel and Notebook replay use the same flat run
snapshot, with paths such as /skills/cell-composition/scripts/composition.R.

## data-understanding

- [dataset-profiling](data-understanding/dataset-profiling/SKILL.md)
- [metadata-query](data-understanding/metadata-query/SKILL.md)
- [expression-query](data-understanding/expression-query/SKILL.md)
- [single-cell-preprocessing](data-understanding/single-cell-preprocessing/SKILL.md)
- [data-conversion](data-understanding/data-conversion/SKILL.md)

## cellular-heterogeneity

- [single-cell-reclustering](cellular-heterogeneity/single-cell-reclustering/SKILL.md)
- [cell-composition](cellular-heterogeneity/cell-composition/SKILL.md)
- [differential-abundance](cellular-heterogeneity/differential-abundance/SKILL.md)

## transcriptional-function

- [differential-expression](transcriptional-function/differential-expression/SKILL.md)
- [single-cell-pseudobulk](transcriptional-function/single-cell-pseudobulk/SKILL.md)
- [functional-enrichment](transcriptional-function/functional-enrichment/SKILL.md)
- [gene-set-enrichment](transcriptional-function/gene-set-enrichment/SKILL.md)
- [gene-set-scoring](transcriptional-function/gene-set-scoring/SKILL.md)
- [gene-correlation](transcriptional-function/gene-correlation/SKILL.md)

## cell-fate-dynamics

- [pseudotime-analysis](cell-fate-dynamics/pseudotime-analysis/SKILL.md)
- [dynamic-expression](cell-fate-dynamics/dynamic-expression/SKILL.md)

## communication-regulation

- [cell-cell-communication](communication-regulation/cell-cell-communication/SKILL.md)
- [ligand-target-analysis](communication-regulation/ligand-target-analysis/SKILL.md)
- [transcription-factor-activity](communication-regulation/transcription-factor-activity/SKILL.md)
- [gene-coexpression-network](communication-regulation/gene-coexpression-network/SKILL.md)

## spatial-microenvironment

- [spatial-deconvolution](spatial-microenvironment/spatial-deconvolution/SKILL.md)
- [spatial-neighborhood](spatial-microenvironment/spatial-neighborhood/SKILL.md)

## visualization

- [single-cell-visualization](visualization/single-cell-visualization/SKILL.md)

## Offline tests

Run the new Skill regression from the repository root. Set the optional
BDA_TEST_OUTPUT environment variable to a fresh directory to retain CSV, PDF
and PNG fixtures. BDA_SKILL_ROOT can point to an archived Skill snapshot.

    Rscript --vanilla tests/skill_library_v3.R
    python -m unittest discover -s tests -p "test_skill_layout.py"

## Native method environments

The native adapters in the existing Skills use the installed methods directly.
R 4.5.3 and Bioconductor 3.22 were used for validation. The CellVoyager prefix
contains the standard non-spatial methods. CellVoyagerSpatial is a separate
compatible Conda prefix with sf, spdep, terra, Monocle3 and Giotto. Use Python
and R from the same prefix when starting the Agent. Existing CellVoyager
packages were preserved.

- NicheNet v2 human and mouse files belong in
  `$CONDA_PREFIX/share/biodiscovery/nichenet-v2` under the original Zenodo names.
  The human CollecTRI CSV belongs in
  `$CONDA_PREFIX/share/biodiscovery/collectri/CollecTRI_regulons.csv`.
  These resources are readable from the existing read-only Conda mount.
  [NicheNet v2](https://zenodo.org/records/7074291) ·
  [CollecTRI paper resource](https://zenodo.org/records/8192729)
- The local build of MiloR 2.6.0 applies a C++ and Matrix compatibility
  backport. The local build of Monocle 2.38.0 applies an igraph compatibility
  backport. Apply the corresponding patch to the matching upstream source
  before installation into an environment with these dependency versions.
  [MiloR patch](cellular-heterogeneity/differential-abundance/references/milor-2.6.0-compat.patch) ·
  [Monocle2 patch](cell-fate-dynamics/pseudotime-analysis/references/monocle-2.38.0-compat.patch)
- The `tests/native_*.R` scripts exercise the added native entry points.
  For local execution, set `BDA_TEST_OUTPUT` to an existing output directory
  and use the needed R environment. On replay use the run's archived scripts
  and a prefix with the corresponding packages and versioned priors.
