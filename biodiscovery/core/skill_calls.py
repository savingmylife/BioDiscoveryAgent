"""Compile JSON Skill invocations to replayable R cells."""
import json
import re


def catalog(skills, scripts):
    operations = {}
    for name in skills.index:
        docs = ["SKILL.md", *(p for p in skills.resources(name) if p.endswith(".md"))]
        documented = set()
        for path in docs:
            text = skills.resource(name, path, limit=1_000_000)["text"]
            documented.update(re.findall(r"\b([A-Za-z][A-Za-z0-9_]*)\s*\(", text))
        for path in scripts:
            owner, relative = path.split("/", 1)
            if owner != name:
                continue
            text = skills.resource(name, relative, limit=1_000_000)["text"]
            for function in re.findall(r"^([A-Za-z][A-Za-z0-9_]*)\s*<-\s*function\s*\(", text, re.M):
                if function in documented and (relative != "scripts/common.R" or function == "inspect_skill_result"):
                    operations[f"{path}::{function}"] = (path, function)
    return operations


def validate_script_paths(paths, scripts):
    if any(path not in scripts for path in paths):
        raise ValueError("Script path is not in the archived Skill whitelist. Use a path from load_skill.")


def compile_call(operation, arguments, operations, scripts, execution_id, resolve_object, dependencies=()):
    validate_script_paths(dependencies, scripts)
    path, function = operations[operation]

    def literal(value):
        if isinstance(value, dict):
            if "$ref" in value:
                if set(value) - {"$ref", "field"} or not isinstance(value["$ref"], str):
                    raise ValueError("An object reference requires $ref and optionally field")
                ref = value["$ref"]
                if ref in {"obj", "design"}:
                    expr = ref
                else:
                    expr = f'.bda_skill_results[[{json.dumps(resolve_object(ref))}]]'
                if "field" in value:
                    field = value["field"]
                    if not isinstance(field, str):
                        raise ValueError("Object field must be a string")
                    expr = f'.bda_field({expr}, {json.dumps(field, ensure_ascii=False)})'
                return expr
            return named_list(value)
        if isinstance(value, list):
            types = {float if type(item) in (int, float) else type(item) for item in value}
            if not types <= {float, bool, str} or len(types) > 1:
                raise ValueError("An array argument must contain only numbers, only booleans, or only strings")
            return "c(" + ", ".join(literal(item) for item in value) + ")"
        if value is None:
            return "NULL"
        if isinstance(value, bool):
            return "TRUE" if value else "FALSE"
        return json.dumps(value, ensure_ascii=False, allow_nan=False)

    def named_list(values):
        return "stats::setNames(list(" + ", ".join(map(literal, values.values())) + "), c(" + ", ".join(
            json.dumps(key, ensure_ascii=False) for key in values) + "))"

    common = "single-cell-visualization/scripts/common.R"
    siblings = [p for p in scripts if p.split("/")[0] == path.split("/")[0] and p != path]
    paths = dict.fromkeys(([common] if common in scripts else []) + [*siblings, *dependencies, path])
    lines = [
        'if (!exists(".bda_skill_results", inherits = FALSE)) .bda_skill_results <- new.env(parent = emptyenv())',
        'local({',
        '  .bda_field <- function(x, name) {',
        '    if (!name %in% names(x)) stop("Unknown object field: ", name)',
        '    x[[name]]',
        '  }',
        '  skill <- new.env(parent = globalenv())',
    ]
    lines.extend(f'  sys.source(file.path(Sys.getenv("BDA_SKILL_ROOT", unset = "skills"), {json.dumps(p)}), envir = skill)'
                 for p in paths)
    lines.extend([
        f'  fun <- get({json.dumps(function)}, envir = skill, inherits = FALSE)',
        f'  args <- {named_list(arguments)}',
        '  unknown <- setdiff(names(args), names(formals(fun)))',
        '  if (length(unknown)) stop("Unknown argument: ", paste(unknown, collapse = ", "), ". Accepted: ", paste(names(formals(fun)), collapse = ", "))',
        # Keep full data objects out of the R call and its error traceback.
        *composition_design_checks(operation),
        '  call_args <- lapply(seq_along(args), function(i) substitute(args[[INDEX]], list(INDEX = i)))',
        '  names(call_args) <- names(args)',
        '  value <- eval(as.call(c(list(quote(fun)), call_args)))',
        '  if (is.list(value) && !is.data.frame(value)) {',
        '    status <- value[["status"]]',
        '    if (is.character(status) && length(status) == 1L && !is.na(status)) {',
        '      if (status %in% c("failed", "invalid_input")) {',
        '        detail <- value[["error"]]',
        '        if (!is.character(detail) || length(detail) != 1L) detail <- value[["message"]]',
        '        stop("Skill returned ", status, if (is.character(detail) && length(detail) == 1L) paste0(": ", detail))',
        '      }',
        '      cat("Skill result status:", status, "\\n")',
        '    }',
        '  }',
        '  if (is.list(value) && !is.data.frame(value) && is.list(value[["summary"]])) {',
        '    metrics <- Filter(function(x) is.atomic(x) && length(x) == 1L, value[["summary"]])',
        '    if (length(metrics)) print(utils::head(unlist(metrics), 20L))',
        '  }',
        '  preview_table <- function(x, rows, columns) {',
        '    page <- utils::head(x, rows)[, seq_len(min(ncol(x), columns)), drop = FALSE]',
        '    shorten <- function(y) {',
        '      idx <- which(nchar(y, type = "chars") > 80L)',
        '      if (length(idx)) y[idx] <- paste0(substr(y[idx], 1L, 77L), "...")',
        '      y',
        '    }',
        '    if (is.data.frame(page)) page <- as.data.frame(page)',
        '    if (is.matrix(page)) {',
        '      if (is.character(page)) page[] <- shorten(page)',
        '    } else for (i in seq_along(page)) {',
        '      column <- page[[i]]',
        '      if (is.character(column) || is.factor(column)) page[[i]] <- shorten(as.character(column))',
        '      else if (is.list(column)) page[[i]] <- vapply(column, function(item) {',
        '        if (!is.atomic(item) || !is.null(dim(item))) return(sprintf("<%s; %d items>", class(item)[1L], length(item)))',
        '        shown <- paste(shorten(as.character(utils::head(item, 3L))), collapse = ", ")',
        '        shorten(paste0("[", length(item), "] ", shown, if (length(item) > 3L) ", ..."))',
        '      }, character(1L))',
        '    }',
        '    print(page)',
        '  }',
        '  if (is.list(value) && !is.data.frame(value) && is.data.frame(value[["table"]])) {',
        '    tab <- value[["table"]]',
        '    cat("Result fields:", paste(names(value), collapse = ", "), "\\n")',
        '    cat("Table preview:", nrow(tab), "total rows,", ncol(tab), "total columns\\n")',
        f'    preview_table(tab, {30 if function == "inspect_skill_result" else 20}L, 16L)',
        '  } else if (is.list(value) && !is.data.frame(value) && is.list(value[["tables"]])) {',
        '    cat("Result fields:", paste(names(value), collapse = ", "), "\\n")',
        '    for (field in intersect(c("dataset", "design", "matrix_profiles"), names(value))) {',
        '      cat(field, "\\n")',
        '      utils::str(value[[field]], max.level = 2L, list.len = 12L, vec.len = 4L, give.attr = FALSE)',
        '    }',
        '    for (name in names(value[["tables"]])) {',
        '      tab <- value[["tables"]][[name]]',
        '      if (!is.data.frame(tab)) next',
        '      cat("Table", name, ":", nrow(tab), "rows,", ncol(tab), "columns\\n")',
        '      preview_table(tab, 20L, 12L)',
        '    }',
        '  } else if (inherits(value, c("ggplot", "patchwork"))) print(value)',
        '  else if (is.data.frame(value) || is.matrix(value)) {',
        '    if (nrow(value) > 50L || ncol(value) > 16L) cat("Preview of", nrow(value), "rows and", ncol(value), "columns; full object retained.\\n")',
        '    preview_table(value, 50L, 16L)',
        '  }',
        '  else if (is.atomic(value)) print(utils::head(value, 12L))',
        '  else utils::str(value, max.level = 1L, list.len = 18L, vec.len = 3L, give.attr = FALSE)',
        f'  assign({json.dumps(execution_id)}, value, envir = .bda_skill_results)',
        '})',
    ])
    return "\n".join(lines)


def signatures(skills, operations, name):
    """Display archived formal arguments without evaluating R defaults."""
    sources = {}
    result = {}
    for key, (path, function) in operations.items():
        owner, relative = path.split("/", 1)
        if owner != name:
            continue
        if relative not in sources:
            sources[relative] = skills.resource(name, relative, limit=1_000_000)["text"]
        source = sources[relative]
        start = re.search(rf"^{function}\s*<-\s*function\s*\(", source, re.M).end()
        depth = 1
        for token in re.finditer(r"""#[^\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[()]""", source[start:]):
            if token.group() == "(":
                depth += 1
            elif token.group() == ")":
                depth -= 1
                if depth == 0:
                    result[key] = source[start:start + token.start()].strip()
                    break
    return result


# Known resources are resolved by their owners in the R kernel.
LOCAL_RESOURCES = {
    "human_gene_sets": "functional-enrichment/scripts/genes.R::local_gmt_collections",
    "gene_annotation": "functional-enrichment/scripts/genes.R::map_gene_ids",
    "human_tf_regulons": "transcription-factor-activity/scripts/decoupler.R::collectri_network",
    "ligand_target_priors": "ligand-target-analysis/scripts/nichenet.R::nichenet_priors",
}


DESIGN_FIELDS = {
    "single-cell-pseudobulk/scripts/pseudobulk.R::pseudobulk_seurat":
        {"unit_col": "unit_field", "group_col": "group_field"},
    "single-cell-pseudobulk/scripts/pseudobulk.R::fit_pseudobulk_edger":
        {"unit_col": "unit_field", "group_col": "group_field"},
    "differential-abundance/scripts/native_abundance.R::fit_milo_abundance":
        {"sample_col": "unit_field", "group_col": "group_field"},
    "gene-coexpression-network/scripts/wgcna.R::wgcna_trait_association":
        {"unit_col": "unit_field"},
}


def pseudobulk_within_unit_or_stratum(arguments, declared_group):
    group = arguments.get("group_col")
    if not isinstance(group, str) or not group.strip():
        return False
    # The R fit validates the metadata column and exactly one aggregate per side of each pair.
    if arguments.get("paired") is True:
        return True
    strata = arguments.get("strata")
    level = strata.get(declared_group) if isinstance(strata, dict) else None
    if isinstance(level, list) and len(level) == 1:
        level = level[0]
    return isinstance(level, str) and bool(level.strip())


def validate_design(operation, arguments, design):
    for argument, declared in DESIGN_FIELDS.get(operation, {}).items():
        if declared in design and arguments.get(argument) != design[declared]:
            if (operation == "single-cell-pseudobulk/scripts/pseudobulk.R::fit_pseudobulk_edger"
                    and argument == "group_col" and pseudobulk_within_unit_or_stratum(arguments, design[declared])):
                continue
            raise ValueError(
                f"{argument} must match the study design's {declared} ({design[declared]}). "
                "Use the declared biological units and grouping column."
            )


def composition_design_checks(operation):
    if operation not in {
        "differential-abundance/scripts/abundance.R::fit_differential_abundance",
        "differential-abundance/scripts/native_abundance.R::fit_propeller",
    }:
        return []
    return [
        '  if (exists("design", envir = globalenv(), inherits = FALSE)) {',
        '    roles <- args[["composition"]][["grouping"]]',
        '    stated <- get("design", envir = globalenv(), inherits = FALSE)',
        '    if (!is.null(stated$unit_field) && !identical(roles$unit_col, stated$unit_field))',
        '      stop("Composition must use the biological unit declared in design$unit_field.")',
        '    if (!is.null(stated$group_field) && !identical(roles$group_col, stated$group_field))',
        '      stop("Composition must use the grouping column declared in design$group_field.")',
        '  }',
    ]


def bind_sequence_references(value, available):
    if isinstance(value, dict):
        ref = value.get("$ref")
        if isinstance(ref, str) and (ref.startswith("@") or ref in available):
            name = ref.removeprefix("@")
            if name not in available:
                raise ValueError(f"Unknown or forward step reference {ref}")
            return {**value, "$ref": available[name]}
        return {key: bind_sequence_references(item, available) for key, item in value.items()}
    if isinstance(value, list):
        return [bind_sequence_references(item, available) for item in value]
    return value


def validate_sequence(steps, operations):
    previous = {}
    names = {step["id"] for step in steps}
    if any(name in {"obj", "design"} or re.fullmatch(r"X[0-9]+", name) for name in names):
        raise ValueError("Step IDs cannot shadow dataset bindings or X references.")
    for step in steps:
        name = step["id"]
        if name in previous:
            raise ValueError(f"Duplicate step ID {name}")
        if step["operation"] not in operations:
            raise UnregisteredOperation(f"Step {name}: {operation_hint(step['operation'], operations)}")
        def validate_refs(value):
            if isinstance(value, dict):
                ref = value.get("$ref")
                if isinstance(ref, str) and ref in names and ref not in previous:
                    raise ValueError(f"Unknown or forward step reference {ref}")
                for item in value.values():
                    validate_refs(item)
            elif isinstance(value, list):
                for item in value:
                    validate_refs(item)

        validate_refs(step["arguments"])
        bind_sequence_references(step["arguments"], previous)
        previous[name] = "X01"


def check_named_arguments(step, arguments, signature):
    """Check top-level formal names before a sequence performs any computation."""
    names = set()
    depth = 0
    expect_name = True
    tokens = re.finditer(r"""#[^\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`[^`]*`|[\[\]{}(),]|[^\W\d][\w.]*|\.[\w.]*""", signature)
    for match in tokens:
        token = match.group()
        if token.startswith("#"):
            continue
        if expect_name and depth == 0:
            names.add(token.strip("`"))
            expect_name = False
        if token in ("(", "[", "{"):
            depth += 1
        elif token in (")", "]", "}"):
            depth -= 1
        elif token == "," and depth == 0:
            expect_name = True
    if extras := set(arguments) - names:
        raise ValueError(f"Step {step}: unknown argument(s) {', '.join(sorted(extras))}. Signature: ({signature})")


def operation_provenance(invocation):
    arguments = invocation["arguments"]
    scalar_fields = {"unit_col", "sample_col", "group_col", "cell_type_col", "reference",
                     "target", "paired", "scale", "assay", "layer", "species", "id_type",
                     "method", "transform", "fdr", "seed"}
    return dict(path="catalog", operation=invocation["operation"], parameters={
        field: value for field, value in arguments.items()
        if field in scalar_fields and type(value) in {str, bool, int, float}
    })



class UnregisteredOperation(ValueError):
    """Catalog operation needs correction by the caller."""


def operation_hint(operation, operations):
    prefix = operation.split("/", 1)[0].split("::", 1)[0]
    available = sorted(key for key in operations if key.startswith(prefix + "/"))
    message = f"Unregistered operation {operation}."
    return message + (" Available: " + ", ".join(available) if available else " Use load_skill to inspect registered operations.")
