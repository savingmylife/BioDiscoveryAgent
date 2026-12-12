fit_gene_regression <- function(expression, response, predictors, covariates = NULL) {
  sc_check_matrix_ids(expression)
  ids <- colnames(expression)
  if (!is.numeric(expression[1,1]) || length(response) != 1L || !length(predictors) ||
      anyDuplicated(predictors) || response %in% predictors ||
      !all(c(response, predictors) %in% rownames(expression))) {
    sc_input("Choose one measured response gene and distinct measured predictor genes.")
  }
  if (is.null(covariates)) covariates <- data.frame(row.names = ids)
  if (!is.data.frame(covariates) || !sc_strings(names(covariates)) && ncol(covariates) ||
      !setequal(rownames(covariates), ids)) {
    sc_input("Covariates must have unique column names and exact observation row IDs.")
  }
  features <- as.data.frame(t(as.matrix(expression[c(response, predictors), ids, drop = FALSE])))
  names(features) <- c("outcome", paste0("gene", seq_along(predictors)))
  cov_names <- names(covariates)
  names(covariates) <- paste0("covariate", seq_len(ncol(covariates)))[seq_len(ncol(covariates))]
  model_data <- cbind(features, covariates[ids, , drop = FALSE])
  finite <- vapply(model_data, is.numeric, logical(1))
  available <- stats::complete.cases(model_data)
  if (any(finite)) available <- available & rowSums(!is.finite(as.matrix(model_data[, finite, drop = FALSE]))) == 0
  model_data <- droplevels(model_data[available, , drop = FALSE])
  if (nrow(model_data) < 4L ||
      any(vapply(model_data, function(x) length(unique(x)) < 2L, logical(1)))) {
    sc_input("Use at least four complete observations and nonconstant terms.")
  }
  fit <- stats::lm(outcome ~ ., data = model_data, singular.ok = FALSE, na.action = stats::na.fail)
  if (stats::df.residual(fit) < 1L) sc_input("The requested model has no residual degrees of freedom.")
  coefficients <- coef(summary(fit))
  tab <- data.frame(term = rownames(coefficients), estimate = coefficients[,1], std_error = coefficients[,2],
                    t = coefficients[,3], p_value = coefficients[,4], row.names = NULL)
  tab$label <- tab$term
  matrix <- stats::model.matrix(fit)
  assignment <- attr(matrix, "assign")[match(tab$term, colnames(matrix))]
  keep <- which(assignment > 0L)
  sources <- names(model_data)[-1][assignment[keep]]
  externals <- c(predictors, cov_names)[assignment[keep]]
  tab$label[keep] <- paste0(externals, substring(tab$term[keep], nchar(sources) + 1L))
  list(table = tab, fit = fit, response = response, predictors = predictors, covariates = cov_names,
       omitted = ids[!available], n = nrow(model_data),
       diagnostics = data.frame(observation = rownames(model_data), fitted = unname(fitted(fit)),
                                residual = unname(residuals(fit))))
}

gene_regression_terms <- function(result, terms = NULL, limit = 20L) {
  tab <- result$table
  if (!is.null(terms)) tab <- tab[tab$label %in% terms, , drop = FALSE]
  sc_top(tab, order(tab$p_value), limit)
}

plot_gene_regression <- function(result, family = sc_font()) {
  ggplot2::ggplot(result$diagnostics, ggplot2::aes(fitted, residual)) +
    ggplot2::geom_hline(yintercept = 0, linetype = 2) + ggplot2::geom_point() +
    ggplot2::labs(title = result$response, x = "Fitted expression", y = "Residual") +
    theme_sc_minimal(family = family)
}
