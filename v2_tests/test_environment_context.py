import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from biodiscovery.agent import run_study
from biodiscovery.v2.context import estimate_request_tokens, prepare_context
from biodiscovery.v2.environment import ScientificEnvironment
from biodiscovery.v2.model import EXECUTE, LITERATURE, SKILL, SKILL_RESOURCE, request_messages, research_system_prompt
from biodiscovery.v2.skills import Skills
from v2_tests.test_workflow import Actions, accept, action, incomplete


def basic_context(**values):
    return dict(goal="Compare study groups", constraints="Use aggregate data", phase="research",
                questions={}, evidence={}, research_notes=[], history=[], **values)


class EnvironmentContextTests(unittest.TestCase):
    def test_pseudobulk_skill_is_recommended_for_specific_english_and_chinese_tasks(self):
        name = "single-cell-pseudobulk"
        skills = Skills()
        environment = ScientificEnvironment(SimpleNamespace(mode="reviewed"), skills)
        tools = [EXECUTE, SKILL, SKILL_RESOURCE]
        for goal in (
            "Which experimental design supports this contrast?",
            "How should we account for donor replication?",
            "Would pseudobulk work for this dataset?",
            "Compare single-cell differential expression across conditions",
            "如何评估这个单细胞实验设计？",
            "如何处理供者重复并估计不确定性？",
            "如何对各细胞类型做伪批量聚合？",
            "能否检验不同条件的单细胞差异表达？",
        ):
            with self.subTest(goal=goal):
                recommended = environment.catalog(tools, goal, {})["suggested_resources"]["skills"]
                result = next(item for item in recommended if item["name"] == name)
                self.assertIn("raw counts per sample and cell type", result["description"])
                self.assertIn("Matched terms:", result["match_reason"])
        for goal in ("Evaluate a model for rainfall or drought", "Assess group data analysis", "检查数据分组与分析模型"):
            with self.subTest(goal=goal):
                recommended = environment.catalog(tools, goal, {}).get("suggested_resources", {}).get("skills", [])
                self.assertNotIn(name, [item["name"] for item in recommended])
        hidden = ScientificEnvironment(SimpleNamespace(mode="reviewed"), None).catalog([EXECUTE], "伪批量", {})
        self.assertNotIn("skills", hidden)
        self.assertNotIn("suggested_resources", hidden)

    def test_pseudobulk_skill_body_and_references_load_on_demand(self):
        name = "single-cell-pseudobulk"
        resources = [f"references/{topic}.md" for topic in (
            "aggregation", "experimental-design", "statistical-inference", "troubleshooting",
        )]
        skills = Skills()
        self.assertEqual(skills.resources(name), resources)
        model = Actions([
            action("load_skill", name=name),
            *(action("read_skill_resource", name=name, path=path, offset=0) for path in resources),
            incomplete, accept,
        ])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "fixture.rds"
            data.touch()
            with patch("biodiscovery.v2.runtime.RRuntime.initialize_study"):
                report = run_study(data, root / "run", "Consider pseudobulk", {}, model,
                                   mode="reviewed", budget=7)
        self.assertEqual(report["status"], "INSUFFICIENT_DATA")
        first = model.turns[0][0]
        self.assertEqual(first["skill_index"][name], skills.index[name])
        self.assertEqual(first["guides"], {})
        self.assertNotIn(resources[0], json.dumps(first))
        loaded = json.loads(model.turns[1][2]["result"]["content"])
        self.assertEqual(loaded["body"], skills.load(name))
        self.assertEqual(loaded["resource_roles"], dict.fromkeys(resources, "reference"))
        for turn, path in enumerate(resources, start=2):
            result = model.turns[turn][2]["result"]
            self.assertFalse(result["is_error"])
            page = json.loads(result["content"])
            self.assertEqual(page["path"], path)
            self.assertTrue(page["text"].startswith("# "))
            self.assertEqual(page["text"], skills.resource(name, path, limit=len(page["text"]))["text"])

    def test_catalog_recommends_installed_and_indexed_resources_without_filtering_tools(self):
        runtime = SimpleNamespace(mode="isolated", software_libraries=[
            dict(name="actualPkg", version="1.2", description="Distribution graphics"),
            dict(name="otherPkg", version="1.0", description="Time series utilities"),
        ])
        skills = Skills()
        environment = ScientificEnvironment(runtime, skills)
        tools = [EXECUTE, SKILL, SKILL_RESOURCE, LITERATURE]
        catalog = environment.catalog(tools, "Inspect Seurat cell metadata", {
            "Q01": dict(question="Can we use package actualPkg?", status="investigating"),
        })
        bundles = catalog["suggested_resources"]
        self.assertEqual(catalog["agent_tools"], [item["name"] for item in tools])
        self.assertEqual(catalog["scientific_tools"], [])
        self.assertIn("metadata-query", [item["name"] for item in bundles["skills"]])
        self.assertEqual(bundles["software_libraries"][0]["name"], "actualPkg")
        self.assertEqual(bundles["software_libraries"][0]["version"], "1.2")
        self.assertEqual(bundles["software_libraries"][0]["status"], "installed")
        self.assertEqual(bundles["software_libraries"][0]["match_reason"], "Explicit name: actualPkg")
        self.assertEqual(catalog["data_resources"]["literature"], "external_services")
        disabled = ScientificEnvironment(runtime, None).catalog([EXECUTE], "Read skill metadata", {})
        self.assertNotIn("skills", disabled)
        self.assertNotIn("external_services", disabled)

    def test_software_names_and_bilingual_capabilities_match_installed_packages(self):
        environment = ScientificEnvironment(SimpleNamespace(mode="isolated", software_libraries=[
            dict(name=name, version="1.0", description=f"Title for {name}")
            for name in ("SeuratObject", "Seurat", "edgeR", "Matrix", "lme4", "data.table", "dplyr", "fgsea")
        ]), None)
        examples = (
            ("Check SeuratObject.", ["SeuratObject"]),
            ("Use data.table.", ["data.table"]),
            ("Use Matrix::sparseMatrix.", ["Matrix"]),
            ("针对稀疏矩阵检查存储", ["Matrix"]),
            ("用负二项模型做估计", ["edgeR"]),
            ("Estimate a mixed-effects model with a random intercept", ["lme4"]),
            ("试用ＤＰＬＹＲ汇总", ["dplyr"]),
            ("检查预排序GSEA的结果", ["fgsea"]),
            ("检查预排序GSEAx的结果", []),
            ("Try package DESeq2", []),
            ("Summarize stats for an expression matrix", []),
            ("Use mySeuratObject and data.table.extra", []),
        )
        for goal, expected in examples:
            with self.subTest(goal=goal):
                catalog = environment.catalog([EXECUTE], goal, {})
                packages = catalog.get("suggested_resources", {}).get("software_libraries", [])
                self.assertEqual([package["name"] for package in packages], expected)
                for package in packages:
                    self.assertEqual(package["title"], f"Title for {package['name']}")
                    self.assertTrue(package["source"].startswith("https://"))
                    self.assertTrue(package["match_reason"])
        catalog = environment.catalog([EXECUTE], "Study design", {
            "Q1": dict(question="Use DESeq2 for negative binomial models?", status="unresolved"),
            "Q2": dict(question="Would data.table help?", status="abandoned"),
        })
        packages = catalog["suggested_resources"]["software_libraries"]
        self.assertEqual([item["name"] for item in packages], ["edgeR"])
        self.assertEqual(packages[0]["match_reason"], "Matched terms: negative binomial")

    def test_generic_terms_and_se01_titles_do_not_fill_software_recommendations(self):
        environment = ScientificEnvironment(SimpleNamespace(mode="reviewed", software_libraries=[
            dict(name="SeuratObject", version="5.4.0", description="Data Structures for Single Cell Data"),
            dict(name="warp", version="0.2.3", description="Group Dates"),
            dict(name="e1071", version="1.7-17", description="Misc Functions of the Department of Statistics"),
        ]), None)
        catalog = environment.catalog(
            [EXECUTE], "Assess SeuratObject cell metadata and sample-level replication using installed R documentation.",
            {"Q1": dict(question="Which experimental units and batches support the group contrast?",
                        status="investigating")},
        )
        self.assertEqual([item["name"] for item in catalog["suggested_resources"]["software_libraries"]],
                         ["SeuratObject"])
        for goal in ("group data analysis model", "分组 数据 分析 模型", "Group Dates"):
            with self.subTest(goal=goal):
                catalog = environment.catalog([EXECUTE], goal, {})
                self.assertNotIn("suggested_resources", catalog)
                self.assertIn("r_packages", catalog)
                self.assertIn("documentation", catalog)
                self.assertEqual(catalog["agent_tools"], ["execute_r"])

    def test_software_recommendations_are_bounded_and_droppable(self):
        environment = ScientificEnvironment(SimpleNamespace(mode="isolated", software_libraries=[
            dict(name=name, version="1.0", description="Fixture title")
            for name in ("SeuratObject", "Matrix", "edgeR", "DESeq2", "limma")
        ]), None)
        goal = "Use SeuratObject, Matrix::Matrix, DESeq2 and limma for negative binomial comparisons"
        catalog = environment.catalog([EXECUTE], goal, {})
        packages = catalog["suggested_resources"]["software_libraries"]
        self.assertEqual([item["name"] for item in packages], ["DESeq2", "Matrix", "SeuratObject"])
        bare_catalog = {key: value for key, value in catalog.items() if key != "suggested_resources"}
        bare = basic_context(capabilities=bare_catalog)
        char_limit = len(json.dumps([bare, [EXECUTE], None], ensure_ascii=False))
        prepared, _, _ = prepare_context(basic_context(capabilities=catalog), {}, [EXECUTE],
                                         char_limit, 65536, 100, configured=False)
        self.assertEqual(prepared["capabilities"], bare_catalog)
        self.assertIn("suggested_resources", catalog)
        unavailable = environment.catalog([], goal, {})
        self.assertNotIn("suggested_resources", unavailable)
        self.assertNotIn("r_packages", unavailable)

    def test_retrieval_failure_keeps_tool_selection_and_request_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "empty.rds"
            data.touch()
            driver = Actions([incomplete, accept])
            with patch("biodiscovery.v2.environment.select_resources", side_effect=OSError("fixture")), patch(
                "biodiscovery.v2.runtime.RRuntime.initialize_study"
            ):
                report = run_study(data, root / "run", "Inspect coverage", {}, driver, budget=2,
                                   mode="reviewed", no_skills=True)
            self.assertEqual(report["status"], "INSUFFICIENT_DATA")
            self.assertEqual(json.loads((root / "run/usage.json").read_text())["calls"], 2)
            for context, tools, _ in driver.turns:
                self.assertNotIn("suggested_resources", context["capabilities"])
                self.assertEqual(context["capabilities"]["agent_tools"], [tool["name"] for tool in tools])
                self.assertEqual(context["capabilities"]["r_packages"]["access"], "execute_r")
                self.assertEqual(context["capabilities"]["documentation"]["access"], "execute_r")

    def test_token_estimate_includes_rendered_prompt_schemas_and_images(self):
        context = basic_context()
        tool = dict(type="tool_use", id="paired", name="execute_r", input={"code": "plot(1:3)", "purpose": "Plot"})
        archived = dict(status="completed", evidence_id="E01", execution_id="X01", cell_id="cell",
                        attached_image=dict(name="plot.png"))
        content = [dict(type="text", text=json.dumps(archived)),
                   dict(type="image", source=dict(type="base64", media_type="image/png", data="eA=="))]
        response = dict(type="tool_result", tool_use_id="paired", content=content, is_error=False)
        exchange = dict(blocks=[tool], replies=[dict(call=tool, result=response)])
        system = research_system_prompt("research", [EXECUTE])
        self.assertIn("# Research Notebook", system)
        base = estimate_request_tokens(system, [EXECUTE], request_messages(context))
        state = {"exchanges": [exchange]}
        prepared, history, omitted = prepare_context(context, state, [EXECUTE], 100000, base + 550, 100,
                                                     configured=True)
        self.assertFalse(history)
        self.assertEqual((omitted, prepared["omitted_tool_exchanges"]), (1, 1))
        self.assertEqual(state["exchanges"][0]["replies"][0]["result"]["content"], content)
        _, history, omitted = prepare_context(context, state, [EXECUTE], 100000, base + 4000, 100,
                                              configured=True)
        self.assertEqual((history, omitted), ([exchange], 0))

        unarchived = {**response, "content": [dict(type="text", text='{"status": "completed"}'), content[1]]}
        original = {**exchange, "replies": [dict(call=tool, result=unarchived)]}
        prepared, history, omitted = prepare_context(context, {"exchanges": [original]}, [EXECUTE],
                                                     100000, base + 550, 100, configured=True)
        self.assertIsNone(prepared)
        self.assertEqual((history, omitted), ([original], 0))

    def test_context_pressure_drops_routine_notes_before_caveats_and_questions(self):
        context = basic_context()
        context["questions"] = {"Q01": dict(question="Is the comparison identifiable?", status="unresolved")}
        context["evidence"] = {"E01": dict(execution_id="X01", limitations=["Uneven coverage"])}
        caveat = dict(record_id="N01", kind="counterevidence", evidence_ids=["E01"], text="Coverage differs by group.")
        routine = dict(record_id="N02", kind="finding", evidence_ids=[], text="Routine text. " * 300)
        context["research_notes"] = [caveat, routine]
        prepared, _, _ = prepare_context(context, {}, [], 1100, 65536, 100, configured=False)
        self.assertEqual(prepared["research_notes"], [caveat])
        self.assertEqual(prepared["omitted_records"]["research_notes"], 1)
        self.assertEqual(prepared["questions"]["Q01"]["status"], "unresolved")
        self.assertEqual(prepared["evidence"]["E01"]["execution_id"], "X01")
