collectri_network <- function(file = NULL) {
  bundled <- is.null(file)
  if (is.null(file)) {
    prefix <- Sys.getenv("BDA_CONDA_PREFIX", unset = file.path(R.home(), "..", ".."))
    file <- file.path(prefix, "share", "biodiscovery", "collectri", "CollecTRI_regulons.csv")
  }
  if (!file.exists(file) || file.access(file, 4) != 0L) sc_input("The versioned human CollecTRI CSV is unavailable.")
  tab <- utils::read.csv(file, stringsAsFactors = FALSE)
  if (!all(c("source","target","weight") %in% names(tab)) || !is.numeric(tab$weight) ||
      any(!is.finite(tab$weight))) sc_input("Invalid CollecTRI regulon columns or weights.")
  tab$mor <- tab$weight
  if (bundled) {
    attr(tab, "release") <- "CollecTRI, Zenodo 8192729 (human)"
    attr(tab, "species") <- "human"
    attr(tab, "id_type") <- "SYMBOL"
  }
  tab
}

run_decoupler_tf <- function(expression, network = collectri_network(),
                             method = c("ulm","mlm","wsum","wmean","viper","consensus"),
                             min_targets = 5L, permutations = 100L, seed = 1L) {
  profile <- if (is.list(expression) && !is.null(expression[["expression"]])) expression else NULL
  if (!is.null(profile)) {
    if (!sc_scalar(profile$scale) || !profile$scale %in% c("normalized", "log_normalized")) {
      sc_input("TF inference from an expression profile requires normalized expression.")
    }
    if ((!is.null(attr(network, "species")) && !identical(profile$species, attr(network, "species"))) ||
        (!is.null(attr(network, "id_type")) && !identical(profile$id_type, attr(network, "id_type")))) {
      sc_input("Expression and regulons must use matching species and identifier types.")
    }
    expression <- profile$expression
    if (!is.data.frame(profile$metadata) || !identical(colnames(expression), rownames(profile$metadata))) {
      sc_input("Expression profile columns must match its sample metadata.")
    }
  }
  sc_check_matrix_ids(expression)
  sc_numeric_matrix(expression, nonnegative = FALSE)
  method <- match.arg(method)
  sc_require("decoupleR")
  if (!is.data.frame(network) || !all(c("source","target","mor") %in% names(network)) ||
      !is.numeric(network$mor) || any(!is.finite(network$mor)) ||
      anyNA(network[c("source","target")]) || anyDuplicated(network[c("source","target")]) ||
      length(min_targets) != 1L || !is.finite(min_targets) || min_targets < 1L) {
    sc_input("Provide a network with unique, finite weighted regulator-target pairs.")
  }
  release <- attr(network,"release")
  prior_targets <- table(network$source[network$mor != 0])
  sub <- network[network$target %in% rownames(expression) & network$mor != 0, , drop = FALSE]
  coverage <- table(sub$source)
  sub <- sub[sub$source %in% names(coverage)[coverage >= min_targets], , drop = FALSE]
  if (!nrow(sub)) return(list(status = "no_supported_regulators", table = data.frame(), coverage = coverage))
  params <- list(mat = expression, network = sub, .source = "source", .target = "target", minsize = min_targets)
  if (method %in% c("wsum","wmean")) params <- c(params, list(times = permutations, seed = seed))
  engine <- if (method == "consensus") decoupleR::decouple else getExportedValue("decoupleR", paste0("run_",method))
  if (method == "consensus") {
    params$args <- list(ulm = list(.mor = "mor"), mlm = list(.mor = "mor"),
                        wsum = list(.mor = "mor", times = permutations, seed = seed))
  } else params$.mor <- "mor"
  native <- sc_with_seed(seed, do.call(engine, params))
  list(status = "ok", table = as.data.frame(native), coverage = coverage, prior_targets = prior_targets, network = sub,
       method = method, release = release, seed = seed, metadata = profile$metadata)
}

decoupler_tf_results <- function(result, regulators = NULL, profiles = NULL, statistic = NULL, limit = 20L) {
  tab <- result$table
  if (!nrow(tab)) return(tab)
  if (!is.null(regulators)) tab <- tab[tab$source %in% regulators, , drop = FALSE]
  if (!is.null(profiles)) tab <- tab[tab$condition %in% profiles, , drop = FALSE]
  if (!is.null(statistic)) tab <- tab[tab$statistic %in% statistic, , drop = FALSE]
  sc_top(tab, order(-abs(tab$score)), limit)
}

plot_decoupler_tf <- function(result, regulator, statistic = NULL, family = sc_font()) {
  tab <- decoupler_tf_results(result, regulators = regulator, statistic = statistic, limit = NULL)
  if (!nrow(tab)) sc_input("Choose a scored regulator and statistic.")
  ggplot2::ggplot(tab, ggplot2::aes(condition, score)) + ggplot2::geom_col() +
    ggplot2::facet_wrap(~statistic, scales = "free_y") + ggplot2::labs(title = regulator, x = NULL, y = "Activity") +
    theme_sc_minimal(family = family)
}
