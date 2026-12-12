# Single-cell visualization method notes

Group annotations are aligned to embedding row IDs, including reductions covering a subset. Labels use the observed point closest to coordinate medians, not a refitted embedding. The dot plot reuses Seurat's summaries and distinguishes scaled group summaries from mean expression. The dot size is percent expressing and fill is the selected scale. Use exact normalized-layer feature identifiers. Absent reductions or invalid feature sets raise input errors. Significant inference is outside these descriptive plots. The [shared script](../scripts/common.R) holds base validation, palette, theme and file export.

Use a named color vector or one of the shared palettes: npg, muted, vivid, retro, classic, elegant, vibrant, deep, scientific_balanced, scientific_deep, or hue.
