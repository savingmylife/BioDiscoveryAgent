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
        self.assertEqual(set(skills.index), {path.split("/")[0] for path, _ in operations.values()})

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
