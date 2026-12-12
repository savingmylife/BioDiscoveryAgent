# Read the SQLite data without attaching the annotation package's R namespace.
gene_annotation <- function(species = c("human", "mouse"), sqlite = NULL) {
  species <- match.arg(species)
  sc_require("AnnotationDbi")
  if (is.null(sqlite)) {
    package <- switch(species, human = "org.Hs.eg.db", mouse = "org.Mm.eg.db")
    location <- find.package(package, quiet = TRUE)
    if (!length(location)) sc_input(paste("Annotation package is unavailable:", package))
    sqlite <- file.path(location[1], "extdata", paste0(sub("[.]db$", "", package), ".sqlite"))
  }
  if (!file.exists(sqlite) || file.access(sqlite, 4) != 0L) {
    sc_input(paste("Annotation SQLite is unreadable in this R session:", sqlite))
  }
  db <- suppressPackageStartupMessages(AnnotationDbi::loadDb(sqlite))
  expected <- switch(species, human = "Homo sapiens", mouse = "Mus musculus")
  if (!inherits(db, "OrgDb") || !identical(AnnotationDbi::species(db), expected)) {
    sc_input("Annotation database organism does not match species.")
  }
  db
}

map_gene_ids <- function(ids, from, to, species = c("human", "mouse"), sqlite = NULL) {
  species <- match.arg(species)
  if (!is.character(ids) || !length(ids)) sc_input("Supply a nonempty character vector of gene IDs.")
  db <- gene_annotation(species, sqlite)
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
  }, character(1)), status = ifelse(n == 0L, "unmapped", ifelse(n == 1L, "unique", "ambiguous")))
  table$matches <- unname(target)
  list(table = table, species = species, from = from, to = to,
       database = basename(AnnotationDbi::dbfile(db)), metadata = AnnotationDbi::metadata(db))
}

gene_mapping_overview <- function(mapping) {
  as.data.frame(table(status = factor(mapping$table$status, levels = c("unique", "unmapped", "ambiguous"))))
}

mapped_gene_ids <- function(mapping, ids = mapping$table$input_id) {
  stats::setNames(mapping$table$target_id[match(ids, mapping$table$input_id)], ids)
}

local_gmt_collections <- function(files, species, id_type, directory = file.path(
                                    Sys.getenv("BDA_CONDA_PREFIX", unset = file.path(R.home(), "..", "..")),
                                    "share", "biodiscovery", "gene-sets")) {
  if (!is.character(files) || !length(files) || is.null(names(files)) || anyDuplicated(names(files)) ||
      !all(names(files) %in% c("GO", "KEGG", "Reactome"))) {
    sc_input("Supply named GO, KEGG or Reactome GMT paths relative to directory.")
  }
  paths <- file.path(directory, files)
  missing <- !file.exists(paths) | file.access(paths, 4) != 0L
  if (any(missing)) sc_input(paste("GMT unavailable in this R session:", paste(paths[missing], collapse = ", ")))
  stats::setNames(lapply(paths, function(path) {
    list(species = species, id_type = id_type, terms = normalizePath(path, mustWork = TRUE))
  }), names(files))
}
