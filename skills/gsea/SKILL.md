# Cell-type Hallmark GSEA

The GSEA Skill accepts the same H5AD and design JSON as the fixed DE Skill. Use human gene symbols and independent, unpaired case and control donors. The bundled resource is the complete 50-set MSigDB human Hallmark v2024.1.Hs collection. Its SHA-256 is checked before enrichment.

For a full discovery run, the entry point is `python -m biodiscovery.gsea DATASET NEW_OUTPUT --design DESIGN.json`. It saves the upstream donor-level DE artifacts under `de/` and then passes pathway results to Evidence Discovery. The existing DE entry point retains its default behavior.

For offline computation from an **existing complete DE table**, use the following Python calls. Supply the original full table, including nonsignificant genes, and a new output directory. This path uses local files only.

```python
from pathlib import Path
from biodiscovery import gsea
from biodiscovery.discovery_v1 import fingerprint

output = Path("outputs/hallmark-offline")
output.mkdir(exist_ok=False)
analysis = gsea.run_prerank(Path("de-run/all_tested_genes.csv.gz"), output, fingerprint)
results = gsea.open_results(output, analysis)
page = results.query_pathways(limit=10)
facts = results.verify([page["records"][0]["row"]])
```

Each cell type has its own ranked universe. Use finite signed Welch t statistics and exclude blank symbols. Historical tables lacking the t column use their signed mean log-expression difference for the entire analysis, recorded as `rank_statistic=effect`. For duplicate symbols retain the largest absolute statistic, preferring positive in an exact tie. Sort descending, breaking tied scores by symbol. Genes outside Hallmark remain in the ranked background. Eligible sets overlap 15–500 genes and cover less than the full ranked universe. Constant rankings and cell types without an eligible set carry a reason in the coverage summary.

GSEApy 1.1.8 runs weighted prerank with 1,000 gene-set permutations, one thread and seed 42. The table contains one row per tested cell type and pathway, with ES, NES, nominal P, within-cell-type GSEA FDR, overlap count and leading-edge genes. Positive NES indicates enrichment toward the case end of the ranking. Evidence is scoped to the selected rows. Enrichment uses the original donors and does not supply independent validation.

The GMT file is an unmodified copy from MSigDB, © Broad Institute, Massachusetts Institute of Technology and Regents of the University of California. Hallmark collection credit: Liberzon et al., *Cell Systems* (2015). [Official release file](https://data.broadinstitute.org/gsea-msigdb/msigdb/release/2024.1.Hs/h.all.v2024.1.Hs.symbols.gmt) · [MSigDB license terms](https://www.gsea-msigdb.org/gsea/msigdb_license_terms.jsp) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
