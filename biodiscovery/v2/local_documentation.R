report <- function(status, version = NULL) {
  cat("BDA_R_DOC ", jsonlite::toJSON(list(status=status, package=pkg, topic=topic, version=version),
                                    auto_unbox=TRUE, null="null"), "\n", sep="")
}
path <- find.package(pkg, quiet=TRUE)
if (!length(path)) {
  report("package_not_installed")
} else {
  lib <- dirname(path[[1L]])
  version <- as.character(utils::packageVersion(pkg, lib.loc=lib))
  h <- tryCatch(suppressWarnings(do.call(utils::help, list(topic=topic, package=pkg,
                lib.loc=lib, help_type="text", try.all.packages=FALSE))), error=identity)
  if (inherits(h, "error")) {
    report("documentation_unavailable", version)
  } else if (!length(h)) {
    ns <- tryCatch(suppressWarnings(loadNamespace(pkg, lib.loc=lib)), error=identity)
    status <- if (inherits(ns, "error") || exists(topic, envir=ns, inherits=FALSE)) {
      "documentation_unavailable"
    } else {
      "topic_not_found"
    }
    report(status, version)
  } else {
    rendered <- tryCatch(utils::capture.output(
      tools::Rd2txt(utils:::.getHelpFile(h[1L]), options=list(underline_titles=FALSE))
    ), error=identity)
    if (inherits(rendered, "error") || !length(rendered)) {
      report("documentation_unavailable", version)
    } else {
      report("available", version)
      cat(rendered, sep="\n")
    }
  }
}
