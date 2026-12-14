import subprocess
import tempfile
from pathlib import Path
from unittest import TestCase
from biodiscovery.core.skills import Skills
from biodiscovery.core.skill_calls import catalog, compile_call


class StructuredSkills(TestCase):
    def test_archive_coverage_and_cross_skill_reuse(self):
        skills = Skills()
        scripts = [f"{name}/{path}" for name in skills.index for path in skills.resources(name)
                   if skills.is_r_script(path)]
        operations = catalog(skills, scripts)
        self.assertEqual(set(skills.index) - {"literature-investigation"}, {path.split("/")[0] for path, _ in operations.values()})

        def cell(function, args, key):
            operation, = [op for op in operations if op.endswith("::" + function)]
            return compile_call(operation, args, operations, scripts, key, lambda ref: ref)

        code = [
            'Sys.setenv(BDA_SKILL_ROOT = "skills")',
            'obj <- data.frame(group=rep(c("a","b"), each=300), sample=rep(1:6,each=100),',
            '                  type=unlist(lapply(c(18:20,48:50), function(n) rep(c("A","B"),c(n,100-n)))))',
            'rownames(obj) <- paste0("c", 1:600)',
            'obj <- SeuratObject::CreateSeuratObject(matrix(1,2,600,dimnames=list(c("a","b"),rownames(obj))),meta.data=obj)',
            cell("cell_composition", dict(object={"$ref": "obj"}, group_col="group",
                                          sample_col="sample", cell_type_col="type"), "X01"),
            cell("fit_differential_abundance", dict(composition={"$ref":"X01"},
                                                    reference="a", target="b"), "X02"),
            cell("abundance_results", dict(result={"$ref":"X02"}), "X03"),
            cell("plot_sample_composition", dict(result={"$ref": "X01"}), "X04"),
            'tab <- .bda_skill_results$X03',
            'bars <- ggplot2::ggplot_build(.bda_skill_results$X04)$data[[1]]',
            'stopifnot(isTRUE(all.equal(sort(bars$ymax-bars$ymin), sort(.bda_skill_results$X01$table$relative_freq))))',
            'stopifnot(nrow(tab)==2, abs(tab$target_mean[tab$cell_type=="A"]-0.49)<1e-8)',
        ]
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "skills"
            skills.snapshot_scripts(archive)
            # Ensure every listed operation exists in its own archived R source.
            checks = []
            for path, function in operations.values():
                checks.append(f'check_operation("skills/{path}", "{function}")')
            program = """
            check_operation <- function(path, name) {
              scope <- new.env()
              sys.source(path, envir=scope)
              stopifnot(is.function(get(name, envir=scope, inherits=FALSE)))
            }
            """ + "\n".join(checks)
            subprocess.run(["Rscript", "--vanilla", "-"], cwd=directory, input=program,
                           text=True, check=True)
            subprocess.run(["Rscript", "--vanilla", "-"], cwd=directory, input="\n".join(code),
                           text=True, check=True)

    def test_model_tool_schema_has_no_script_enums_or_skill_call(self):
        from types import SimpleNamespace

        from biodiscovery.core.context import context_limits
        from biodiscovery.core.workflow import build_scientific_session

        skills = Skills()
        scripts = {f"{name}/{path}": "" for name in skills.index for path in skills.resources(name)
                   if skills.is_r_script(path)}
        runtime = SimpleNamespace(mode="isolated", limits=SimpleNamespace(image_mb=1))
        manifest = dict(context_limits=context_limits(), skill_scripts_sha256=scripts, run_id="offline", budget=10)
        port = build_scientific_session(manifest, Path("."), runtime, skills, None)
        properties = {tool["name"]: tool["input_schema"]["properties"] for tool in port.tools}
        self.assertNotIn("skill_call", properties["execute_r"])
        for paths in (
            properties["execute_r"]["scripts"],
            properties["run_skill"]["dependencies"],
            properties["run_skill_sequence"]["steps"]["items"]["properties"]["dependencies"],
        ):
            self.assertEqual(paths["type"], "array")
            self.assertEqual(paths["items"], {"type": "string"})
            self.assertTrue(paths["uniqueItems"])

    def test_tabular_previews_are_readable_and_preserve_full_objects(self):
        with tempfile.TemporaryDirectory() as directory:
            relative = "example/scripts/preview.R"
            script = Path(directory) / "skills" / relative
            script.parent.mkdir(parents=True)
            script.write_text("""
            make_preview <- function(shape) {
                long <- paste0(strrep("x", 230L), "-full")
                tab <- data.frame(id = sprintf("row-%02d", 1:51), text = long,
                                  category = factor(long))
                tab$matches <- rep(list(c(long, "next", "third", "fourth")), nrow(tab))
                switch(shape, plain = tab, wrapped = list(table = tab),
                       nested = list(tables = list(feature_rows = tab)),
                       matrix = matrix(1:51, dimnames = list(tab$id, "value")))
            }
            """)
            operation = f"{relative}::make_preview"
            operations = {operation: (relative, "make_preview")}
            cases = ["plain", "wrapped", "nested", "matrix"]
            code = '\ncat("preview-case\\n")\n'.join(
                compile_call(operation, {"shape": shape}, operations, [relative], shape, str) for shape in cases
            )
            capture = subprocess.run(
                ["Rscript", "--vanilla", "-"], cwd=directory, input=code + """
                for (tab in list(.bda_skill_results$plain, .bda_skill_results$wrapped$table,
                                 .bda_skill_results$nested$tables$feature_rows)) {
                    stopifnot(nrow(tab) == 51L, nchar(tab$text[1]) == 235L, is.factor(tab$category),
                              length(tab$matches[[1]]) == 4L,
                              identical(tab$matches[[1]][1], tab$text[1]))
                }
                stopifnot(nrow(.bda_skill_results$matrix) == 51L)
                """, text=True, check=True, capture_output=True).stdout
            self.assertEqual(capture.count("row-50"), 2)
            self.assertEqual(capture.count("row-38"), 2)
            self.assertNotIn("row-51", capture)
            self.assertIn("Table feature_rows", capture)
            self.assertIn("[4]", capture)
            self.assertIn("x" * 77 + "...", capture)
            self.assertNotIn("x" * 81, capture)
            self.assertTrue(all(len(page) < 24_000 for page in capture.split("preview-case\n")))

    def test_explicit_failure_cannot_register_a_skill_object(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "skills/example/scripts/check.R"
            path.parent.mkdir(parents=True)
            path.write_text('check <- function(status) list(status=status, error="bad fit")\n')
            operation = "example/scripts/check.R::check"
            operations = {operation: ("example/scripts/check.R", "check")}
            failed = compile_call(operation, {"status": "failed"}, operations, (), "X01", str)
            empty = compile_call(operation, {"status": "no_testable_features"}, operations, (), "X02", str)
            program = f"""
            failed <- try({{ {failed} }}, silent=TRUE)
            stopifnot(inherits(failed, "try-error"), grepl("bad fit", failed),
                      !exists("X01", envir=.bda_skill_results, inherits=FALSE))
            {empty}
            stopifnot(.bda_skill_results$X02$status == "no_testable_features")
            """
            subprocess.run(["Rscript", "--vanilla", "-"], cwd=directory, input=program,
                           text=True, check=True)

    def test_vectors_never_silently_coerce_labels_or_drop_nulls(self):
        operation = "example/scripts/check.R::check"
        operations = {operation: ("example/scripts/check.R", "check")}
        for values in ([1, "2"], [True, 3], [1, None]):
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, "array argument"):
                compile_call(operation, {"values": values}, operations, (), "X01", str)
        self.assertIn("c(1, 2.5)", compile_call(
            operation, {"values": [1, 2.5]}, operations, (), "X01", str))

    def test_pseudobulk_rejects_a_different_declared_biological_unit(self):
        from biodiscovery.core.skill_calls import validate_design

        operation = "single-cell-pseudobulk/scripts/pseudobulk.R::fit_pseudobulk_edger"
        design = dict(unit_field="donor", group_field="condition")
        with self.assertRaisesRegex(ValueError, "unit_field"):
            validate_design(operation, dict(unit_col="sample", group_col="condition"), design)
        validate_design(operation, dict(unit_col="donor", group_col="condition"), design)

    def test_pseudobulk_allows_state_contrast_without_relaxing_unit_guard(self):
        from biodiscovery.core.skill_calls import validate_design

        operation = "single-cell-pseudobulk/scripts/pseudobulk.R::fit_pseudobulk_edger"
        design = dict(unit_field="donor_id", group_field="region")
        args = dict(unit_col="donor_id", group_col="Cell_subtype")
        validate_design(operation, dict(args, strata={"region": "border"}, paired=True), design)
        validate_design(operation, dict(args, strata={"region": ["border"]}), design)
        validate_design(operation, dict(args, paired=True), design)
        with self.assertRaisesRegex(ValueError, "group_field"):
            validate_design(operation, dict(args, strata={"region": ["border", "core"]}), design)
        with self.assertRaisesRegex(ValueError, "unit_field"):
            validate_design(operation, dict(args, unit_col="cell_id", paired=True), design)

    def test_sequence_rejects_forward_references_and_duplicate_ids(self):
        from biodiscovery.core.skill_calls import bind_sequence_references, validate_sequence

        operations = {"op": ("script", "function")}
        first = dict(id="first", operation="op", arguments={})
        second = dict(id="second", operation="op", arguments={"expr": {"$ref": "@first", "field": "table"}})
        validate_sequence([first, second], operations)
        self.assertEqual(bind_sequence_references(second["arguments"], {"first": "X01"}),
                         {"expr": {"$ref": "X01", "field": "table"}})
        with self.assertRaisesRegex(ValueError, "forward step"):
            validate_sequence([second, first], operations)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            validate_sequence([first, first], operations)

    def test_inspect_skill_result_pages_sparse_matrices_with_sample_ids(self):
        common = Skills().paths["single-cell-visualization"].parent / "scripts/common.R"
        source = f'''
        source("{common}")
        counts <- Matrix::Matrix(matrix(1:12, 3, dimnames=list(c("g1","g2","g3"),
                                                             c("s3","s2","s1","s4"))), sparse=TRUE)
        page <- inspect_skill_result(counts, 1L, 1L, c("s1","s3"))
        stopifnot(identical(rownames(page$table), "g2"), identical(colnames(page$table), c("s1","s3")),
                  page$summary$next_offset == 2L, page$table[1L, "s1"] == 8)
        stopifnot(inspect_skill_result(counts, 3L)$status == "end_of_output")
        '''
        subprocess.run(["Rscript", "--vanilla", "-"], input=source, text=True, check=True)

    def test_sequence_checks_argument_names_with_nested_defaults(self):
        from biodiscovery.core.skill_calls import check_named_arguments

        signature = 'result, colors = c("x,y", "red"), family = sc_font()'
        check_named_arguments("plot", {"result": {}, "family": "Arial"}, signature)
        with self.assertRaisesRegex(ValueError, "Step plot.*composition"):
            check_named_arguments("plot", {"composition": {}}, signature)

    def test_nested_table_preview_includes_twentieth_row_and_design(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "skills/example/scripts/profile.R"
            path.parent.mkdir(parents=True)
            path.write_text('profile <- function() list(design=list(unit="donor"), tables=list(metrics=data.frame(n=1:25)))\n')
            key = "example/scripts/profile.R::profile"
            program = compile_call(key, {}, {key: ("example/scripts/profile.R", "profile")}, (), "X01", str)
            result = subprocess.run(["Rscript", "--vanilla", "-"], cwd=directory, input=program,
                                    text=True, check=True, capture_output=True).stdout
            self.assertIn("Table metrics : 25 rows, 1 columns", result)
            self.assertIn('chr "donor"', result)
            self.assertRegex(result, r"(?m)^20\s+20$")
            self.assertNotRegex(result, r"(?m)^21\s+21$")

    def test_unknown_sequence_operation_suggests_registered_names(self):
        from biodiscovery.core.skill_calls import validate_sequence

        registered = "example/scripts/fit.R::fit"
        with self.assertRaisesRegex(ValueError, registered):
            validate_sequence([dict(id="fit", operation="example/scripts/fit.R::guess", arguments={})],
                              {registered: ("example/scripts/fit.R", "fit")})
