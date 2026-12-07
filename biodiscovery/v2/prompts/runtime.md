# Runtime

## skill_note

Standalone Skill examples do not change these bindings.

## obj

The study's Seurat object is already loaded as the R variable obj. Analyze it directly.

## design

The R list design holds the user's complete declared experimental design, including any
role-to-column mappings.

## instructions

Use obj and design directly in this same live R session. Choose what to inspect. {skill_note}A
question ID is optional. Keep complete expression matrices, metadata and intermediate objects in R.
Inspect selected results as needed and page large outputs from local records.

## memory_access

Use read_memory when offered for earlier records, exact IDs and revisions.

## r_discovery

Use execute_r with intent=environment for live R inventory. Inspect selected rows of
installed.packages() (Package, Version, LibPath), packageDescription(), packageVersion(), and
.libPaths(). Use ls(envir=.GlobalEnv), class(), dim(), or bounded str() for session objects.
Use bda_inspect("binding") for a bounded summary of a named session object and
bda_check_keys(left, right) for aggregate key diagnostics without printing identifiers.
Set intent=environment to keep these observations as technical execution records.
Their timestamp and execution_id refer to that observation. Reinspect after later R code
when current state matters, including after an ordinary error.
Inspect /proc/self/limits for live process limits. Use local() for temporary bindings, and keep
research objects unchanged during discovery.

For optional pseudobulk aggregation, use
`pb <- bda_pseudobulk(counts, metadata, group_by = c("sample", "cell_type"))`
in execute_r. Supply raw feature-by-cell counts and the appropriate grouping
columns for your design. Cell IDs come from metadata row names or an explicit
`cell_id` column. Inspect `pb$counts`, `pb$metadata`, and `pb$diagnostics`.

## r_documentation

Use read_r_documentation for a package/topic preview. For more specialized queries,
use execute_r with intent=documentation. Find the installed package with find.package(pkg, quiet=TRUE).
For variable topic and package names, use h <- do.call(utils::help, list(topic=topic, package=pkg,
lib.loc=dirname(find.package(pkg)), help_type="text", try.all.packages=FALSE)).
If length(h) is nonzero, render with tools::Rd2txt(utils:::.getHelpFile(h), options=list(underline_titles=FALSE));
otherwise report no local help.
Use args(), getNamespaceExports(), methods(), and vignette(package=pkg) for other views. Read or
page installed text and examples without executing them. Continue large text with read_execution_output.

## skill_resources

Skill files are held by the controller. Use read_skill_resource for referenced text.
