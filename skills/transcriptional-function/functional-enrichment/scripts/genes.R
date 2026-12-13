# Read the SQLite data without attaching the annotation package's R namespace.
gene_annotation <- function(species = c("human", "mouse"), sqlite = NULL) {
  species <- match.arg(species)
  sc_require("AnnotationDbi")
  version <- NULL
  if (is.null(sqlite)) {
    package <- switch(species, human = "org.Hs.eg.db", mouse = "org.Mm.eg.db")
    location <- find.package(package, quiet = TRUE)
    if (!length(location)) sc_input(paste("Annotation package is unavailable:", package))
    version <- utils::packageDescription(package, lib.loc = dirname(location[1]), fields = "Version")
    if (is.na(version) || utils::compareVersion(version, "3.22.0") < 0L) {
      sc_input(paste("Install", package, "from the matching current Bioconductor release.",
                     "The default annotation requires OrgDb 3.22.0 or newer.",
                     "Use sqlite only to select an intentional custom reference."))
    }
    sqlite <- file.path(location[1], "extdata", paste0(sub("[.]db$", "", package), ".sqlite"))
  }
  if (!file.exists(sqlite) || file.access(sqlite, 4) != 0L) {
    sc_input(paste("Annotation SQLite is unreadable in this R session:", sqlite))
  }
  db <- suppressPackageStartupMessages(AnnotationDbi::loadDb(sqlite))
  expected <- switch(species, human = "Homo sapiens", mouse = "Mus musculus")
  if (!inherits(db, "OrgDb") || !identical(AnnotationDbi::species(db), expected)) {
    if (inherits(db, "AnnotationDb")) DBI::dbDisconnect(AnnotationDbi::dbconn(db))
    sc_input("Annotation database organism does not match species.")
  }
  attr(db, "orgdb_version") <- version
  db
}

map_gene_ids <- function(ids, from, to, species = c("human", "mouse"), sqlite = NULL) {
  species <- match.arg(species)
  if (!is.character(ids) || !length(ids)) sc_input("Supply a nonempty character vector of gene IDs.")
  db <- gene_annotation(species, sqlite)
  on.exit(DBI::dbDisconnect(AnnotationDbi::dbconn(db)), add = TRUE)
  if (!from %in% AnnotationDbi::keytypes(db) || !to %in% AnnotationDbi::columns(db)) {
    sc_input("Unsupported input or output identifier type for the selected database.")
  }
  keys <- if (identical(from, "ENSEMBL")) sub("[.][0-9]+$", "", ids) else ids
  requested <- unique(keys[!is.na(keys) & nzchar(keys)])
  valid <- intersect(requested, AnnotationDbi::keys(db, keytype = from))
  hits <- if (!length(valid)) list() else if (identical(from, to)) stats::setNames(as.list(valid), valid) else {
    suppressMessages(AnnotationDbi::mapIds(db, valid, column = to, keytype = from, multiVals = "list"))
  }
  target <- lapply(hits[match(keys, names(hits))], function(x) unique(x[!is.na(x) & nzchar(x)]))
  n <- lengths(target)
  table <- data.frame(input_id = ids, key = keys, target_id = vapply(target, function(x) {
    if (length(x) == 1L) x else NA_character_
  }, character(1)), status = ifelse(n == 0L, "unmapped", ifelse(n == 1L, "unique", "ambiguous")),
  row.names = NULL)
  table$matches <- unname(target)
  metadata <- AnnotationDbi::metadata(db)
  if (!is.null(attr(db, "orgdb_version"))) {
    metadata <- rbind(metadata, data.frame(name = "ORGDBVERSION", value = attr(db, "orgdb_version")))
  }
  list(table = table, species = species, from = from, to = to,
       database = basename(AnnotationDbi::dbfile(db)), metadata = metadata,
       status = if (any(table$status == "unique")) "ok" else "no_mapped_features")
}

gene_mapping_overview <- function(mapping) {
  as.data.frame(table(status = factor(mapping$table$status, levels = c("unique", "unmapped", "ambiguous"))))
}

mapped_gene_ids <- function(mapping, ids = mapping$table$input_id) {
  stats::setNames(mapping$table$target_id[match(ids, mapping$table$input_id)], ids)
}

gene_mapping_rows <- function(mapping, ids = mapping$table$input_id) {
  if (!is.character(ids)) sc_input("Supply character gene IDs.")
  idx <- match(ids, mapping$table$input_id)
  rows <- mapping$table[idx, , drop = FALSE]
  rownames(rows) <- NULL
  rows$input_id <- ids
  rows$status[is.na(idx)] <- "not_in_mapping"
  unique_match <- rows$status == "unique"
  distinct <- unique(rows[unique_match, c("input_id", "key", "target_id")])
  source_keys <- table(unique(distinct[c("key", "target_id")])$target_id)
  features <- table(distinct$target_id)
  rows$many_to_one <- rows$duplicate_target <- rep(FALSE, nrow(rows))
  rows$many_to_one[unique_match] <- source_keys[rows$target_id[unique_match]] > 1L
  rows$duplicate_target[unique_match] <- features[rows$target_id[unique_match]] > 1L
  rows
}

gene_mapping_coverage <- function(rows) {
  mapped <- rows$status == "unique"
  list(input = nrow(rows), mapped = sum(mapped),
       mapped_fraction = if (nrow(rows)) mean(mapped) else NA_real_,
       unmapped = sum(rows$status == "unmapped"), one_to_many = sum(rows$status == "ambiguous"),
       not_in_mapping = sum(rows$status == "not_in_mapping"),
       many_to_one = sum(rows$many_to_one), duplicate_target = sum(rows$duplicate_target))
}

annotate_gene_table <- function(data, mapping, id_col = "gene") {
  if (!is.data.frame(data) || !sc_scalar(id_col) || !id_col %in% names(data) ||
      "mapped_id" %in% names(data)) {
    sc_input("Supply a gene data frame and ID column, with mapped_id available for annotation.")
  }
  rows <- gene_mapping_rows(mapping, data[[id_col]])
  data$mapped_id <- rows$target_id
  list(table = data, mapping = rows, summary = gene_mapping_coverage(rows))
}

map_gene_matrix <- function(expression, mapping, scale, duplicates = c("error", "drop", "sum")) {
  scale <- match.arg(scale, c("counts", "normalized", "log_normalized"))
  duplicates <- match.arg(duplicates)
  sc_check_matrix_ids(expression)
  sc_numeric_matrix(expression, counts = scale == "counts", nonnegative = scale == "counts")
  if (duplicates == "sum" && scale != "counts") {
    sc_input("Duplicate-feature summation requires raw integer counts.")
  }
  rows <- gene_mapping_rows(mapping, rownames(expression))
  if (duplicates == "error" && any(rows$duplicate_target)) {
    sc_input("Shared target IDs require an explicit drop policy or raw-count summation. Inspect gene_mapping_rows().")
  }
  keep <- rows$status == "unique" & !(duplicates == "drop" & rows$duplicate_target)
  kept <- rows[keep, , drop = FALSE]
  if (duplicates == "sum" && anyDuplicated(kept$key)) {
    sc_input("Several input rows represent the same source gene. Resolve version aliases before summing counts.")
  }
  out <- expression[keep, , drop = FALSE]
  target_ids <- unique(kept$target_id)
  if (duplicates == "sum" && any(kept$duplicate_target)) {
    membership <- Matrix::sparseMatrix(i = match(kept$target_id, target_ids), j = seq_len(nrow(kept)),
                                        x = 1, dims = c(length(target_ids), nrow(kept)))
    out <- membership %*% out
  }
  dimnames(out) <- list(target_ids, colnames(expression))
  rows$action <- ifelse(keep, ifelse(rows$duplicate_target, "summed", "retained"),
                        ifelse(rows$duplicate_target, "excluded_duplicate", rows$status))
  summary <- gene_mapping_coverage(rows)
  summary$excluded <- sum(!keep)
  summary$output_features <- nrow(out)
  summary$collapsed <- sum(keep) - nrow(out)
  list(expression = out, mapping = rows, summary = summary, scale = scale, duplicates = duplicates,
       status = if (nrow(out)) "ok" else "no_mapped_features")
}

local_gmt_collections <- function(files = NULL, species = "human", id_type = "SYMBOL", directory = file.path(
                                    Sys.getenv("BDA_CONDA_PREFIX", unset = file.path(R.home(), "..", "..")),
                                    "share", "biodiscovery", "gene-sets")) {
  bundled <- is.null(files) && missing(directory)
  if (is.null(files)) {
    if (!identical(species, "human") || !identical(id_type, "SYMBOL")) {
      sc_input("Bundled MSigDB collections use human gene symbols. Supply a matching GMT for other identifiers.")
    }
    files <- stats::setNames(file.path("msigdb-2025.1.Hs", paste0("msigdb-", c("go", "kegg", "reactome"), ".gmt")),
                             c("GO", "KEGG", "Reactome"))
  }
  if (!is.character(files) || !length(files) || is.null(names(files)) || anyDuplicated(names(files)) ||
      !all(names(files) %in% c("GO", "KEGG", "Reactome"))) {
    sc_input("Supply named GO, KEGG or Reactome GMT paths relative to directory.")
  }
  paths <- file.path(directory, files)
  missing <- !file.exists(paths) | file.access(paths, 4) != 0L
  if (any(missing)) sc_input(paste("GMT unavailable in this R session:", paste(paths[missing], collapse = ", ")))
  stats::setNames(lapply(paths, function(path) {
    list(species = species, id_type = id_type, terms = normalizePath(path, mustWork = TRUE),
         release = if (bundled) "MSigDB 2025.1.Hs" else NULL)
  }), names(files))
}


map_gene_ranks <- function(ranks, mapping, duplicates = c("error", "drop"), min_coverage = 0) {
  duplicates <- match.arg(duplicates)
  if (!is.numeric(ranks) || !length(ranks) || !sc_strings(names(ranks)) || any(!is.finite(ranks))) {
    sc_input("Supply nonempty finite ranks with unique source gene IDs.")
  }
  if (!is.numeric(min_coverage) || length(min_coverage) != 1L ||
      !is.finite(min_coverage) || min_coverage < 0 || min_coverage > 1) {
    sc_input("Minimum coverage must be a fraction between 0 and 1.")
  }
  rows <- gene_mapping_rows(mapping, names(ranks))
  usable <- rows$status == "unique"
  if (duplicates == "error" && any(rows$duplicate_target)) {
    sc_input("Several source genes share a target ID. Inspect mapping or explicitly drop all collisions.")
  }
  usable <- usable & !rows$duplicate_target
  summary <- gene_mapping_coverage(rows)
  summary$retained <- sum(usable)
  summary$retained_fraction <- mean(usable)
  if (!any(usable) || summary$retained_fraction < min_coverage) {
    sc_input(sprintf("Rank conversion retained %d of %d inputs, below usable coverage.",
                     summary$retained, summary$input))
  }
  mapped <- sort(stats::setNames(unname(ranks[usable]), rows$target_id[usable]), decreasing = TRUE)
  rows$retained <- usable
  list(ranks = mapped, mapping = rows, summary = summary, species = mapping$species,
       id_type = mapping$to)
}


read_gmt_gene_sets <- function(collection, pathways = NULL) {
  if (!is.list(collection) || !sc_scalar(collection$terms) ||
      !sc_scalar(collection$species) || !sc_scalar(collection$id_type)) {
    sc_input("Select one GMT collection from local_gmt_collections().")
  }
  if (!is.null(pathways) && !sc_strings(pathways)) sc_input("Use unique pathway IDs.")
  records <- strsplit(readLines(collection$terms, warn = FALSE), "\t", fixed = TRUE)
  if (!length(records) || any(lengths(records) < 3L)) sc_input("GMT has no sets or contains malformed rows.")
  ids <- vapply(records, `[[`, character(1), 1L)
  if (!sc_strings(ids)) sc_input("GMT pathway identifiers must be nonempty and unique.")
  if (!is.null(pathways) && !all(pathways %in% ids)) sc_input("A requested pathway is absent from the collection.")
  sets <- stats::setNames(lapply(records, function(row) unique(row[-c(1L, 2L)])), ids)
  if (!is.null(pathways)) sets <- sets[pathways]
  list(gene_sets = sc_gene_sets(sets), species = collection$species, id_type = collection$id_type,
       release = collection$release)
}


map_expression_profile <- function(profile, mapping, duplicates = c("error", "drop", "sum")) {
  if (!is.list(profile) || !is.data.frame(profile$metadata) || is.null(profile$expression) ||
      !identical(colnames(profile$expression), rownames(profile$metadata))) {
    sc_input("Use an expression profile with sample metadata aligned to its columns.")
  }
  scales <- c(counts = "counts", CPM = "normalized", logCPM = "log_normalized")
  if (!sc_scalar(profile$scale) || !profile$scale %in% names(scales)) {
    sc_input("Use an expression profile labeled counts, CPM or logCPM.")
  }
  mapped <- map_gene_matrix(profile$expression, mapping, unname(scales[profile$scale]),
                            duplicates = match.arg(duplicates))
  mapped$metadata <- profile$metadata
  mapped$source_scale <- profile$scale
  mapped$species <- mapping$species
  mapped$id_type <- mapping$to
  mapped
}
