# Functional enrichment method notes

The method is overrepresentation (clusterProfiler enricher, BH), with adjustment within each collection. It neither converts IDs automatically nor queries a database service. Use the genes eligible for selection in the upstream contrast, not a whole genome by default. Audit unmapped IDs and the effective intersection with the collection; identical identifier syntax does not prove the correct species. Arbitrary GMT files cannot self-authenticate their species, identifier type, source or version. Record those properties when preparing collections. Separate up/down analyses if useful and state how gene lists were selected. Enrichment is association, not proof of pathway activity. No GSEA or ReactomePA API is implemented.

To redraw the original cluster-annotation heatmap style, call `plot_cluster_enrichment_heatmap(expression, marker_groups, enrichments)`. Supply an existing feature × group average-expression matrix, named marker-to-group labels, and optionally one saved collection result per marker group. The plot row-standardizes expression and retains cluster splits and a diverging scale. It does not recompute markers or enrichments. Its grid object can be exported by `save_sc_plot`.

## Installed annotations and gene sets

The default identifier mapper reads the installed OrgDb package's SQLite data
through AnnotationDbi. It keeps the source database metadata and only returns
a nonmissing target when the input maps uniquely. Review unmapped and
ambiguous counts for both the query and the tested background.

Place legitimate, versioned GMT files under the active Conda prefix's
`share/biodiscovery/gene-sets` or provide another directory readable inside
the R session. The isolated Kernel can read the Conda prefix. A path visible
only in the host filesystem is unavailable there. Record the collection
release, species, identifier type and source before use. The human MSigDB
example uses the [2025.1 collection release](https://www.gsea-msigdb.org/gsea/msigdb/collections.jsp).
