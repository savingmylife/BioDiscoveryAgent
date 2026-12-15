import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import httpx

from biodiscovery.core.context import compact_literature, context_limits
from biodiscovery.core.notebook import ResearchNotebook
from biodiscovery.core.workflow import build_scientific_session
from biodiscovery.memory import Memory


class LiteratureSession(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.book = ResearchNotebook(root, "ir")
        runtime = SimpleNamespace(mode="trusted", operations={}, limits=SimpleNamespace(image_mb=1), notebook=self.book)
        self.memory = Memory(root / "memory.sqlite", "dataset", "run")
        self.addCleanup(self.memory.db.close)
        manifest = dict(context_limits=dict(context_limits(), output_chars=30), run_id="run")
        self.manifest, self.runtime = manifest, runtime
        self.port = build_scientific_session(manifest, root, runtime, None, self.memory)
        self.state = dict(evidence=["computed"], loaded={})
        mock = patch("biodiscovery.core.literature.httpx.stream")
        self.stream = mock.start()
        self.addCleanup(mock.stop)
        ncbi = patch("biodiscovery.core.literature.NCBIClient.search", side_effect=ValueError("NCBI down"))
        self.ncbi_search = ncbi.start()
        self.addCleanup(ncbi.stop)
        ncbi_full = patch("biodiscovery.core.literature.NCBIClient.sections", side_effect=ValueError("NCBI down"))
        self.ncbi_full = ncbi_full.start()
        self.addCleanup(ncbi_full.stop)
        self.response = self.stream.return_value.__enter__.return_value
        row = dict(source="MED", id="123", pmid="123", pmcid="PMC123", title="Title",
                   doi="10.1234/test", abstractText="raw abstract " * 20, isOpenAccess="Y")
        self.response.status_code = 200
        self.response.iter_bytes.return_value = [json.dumps(dict(resultList=dict(result=[row]))).encode()]

    def call(self, name, error=False, **args):
        self.reply = self.port.execute(self.state, dict(name=name, id="call", input=args))
        result = self.reply["result"]
        self.assertEqual(result["is_error"], error, result)
        return json.loads(result["content"])

    def search(self):
        return self.call("search_literature", query="public", purpose="compare")["results"][0]

    def test_budget_history_cache_and_sections(self):
        row = self.search()
        self.assertEqual(row["next_offset"], 10)
        old = compact_literature(dict(replies=[self.reply]))
        self.assertNotIn("passage", str(old))
        self.assertIn(row["source_id"], str(old))
        self.assertEqual(self.stream.call_args.kwargs["params"]["query"], "public")
        self.assertEqual(self.search()["paper_id"], row["paper_id"])
        self.assertEqual(self.stream.call_count, 1)
        args = dict(paper_id=row["paper_id"], purpose="verify")
        self.response.iter_bytes.return_value = [
            b"<article><front><article-meta><article-id pub-id-type='pmc'>123</article-id></article-meta></front><body><sec><title>Methods</title><p>Design</p></sec></body></article>"]
        toc = self.call("read_literature", section="contents", **args)
        self.assertNotIn("source_id", toc)
        self.assertEqual(toc["contents"]["1"], "Methods")
        page = self.call("read_literature", section="1", offset=2, **args)
        self.assertEqual(page["passage"], "sign")
        self.assertEqual(self.stream.call_count, 2)
        self.call("read_literature", error=True, section="99", **args)

    def test_save_and_cite(self):
        row = self.search()
        note = dict(kind="finding", text="Extract", source_id=row["source_id"],
                    basis="reported", impact="Test alternative")
        self.call("write_research_notes", error=True, notes=[dict(note, source_id="fake")])
        result = self.call("write_research_notes", notes=[note])
        self.assertEqual(result["research_notes"][0]["literature_id"], "L01")
        saved = self.call("read_memory", record_id="L01")["records"][0]
        self.assertEqual(saved["literature"]["pmid"], "123")
        self.assertEqual(saved["literature"]["end"], 10)
        self.assertNotIn("passage", str(saved))
        self.assertIn("Test alternative", str(self.book.book))
        cells = [cell.metadata.get("kind") for cell in self.book.book.cells]
        self.assertEqual(cells, ["literature_knowledge"])
        self.assertNotIn("raw abstract", str(self.book.book))
        with patch("biodiscovery.core.workflow.verify"):
            self.call("write_research_notes", notes=[dict(kind="hypothesis", text="Compare",
                                                          evidence_ids=["E01", "L01"])])
        linked = self.call("read_memory", record_id="N01")["records"][0]
        self.assertEqual(linked["literature_ids"], ["L01"])
        self.assertEqual(linked["evidence_ids"], ["computed"])
        args = dict(status="PARTIAL", outcome="UNRESOLVED", limitations="limited", unresolved_questions=[])
        self.call("finish", error=True, evidence=["L01"], interpretation="L01", **args)
        self.call("finish", error=True, interpretation="L02", **args)

    def test_mixed_calculation_and_literature_notes_save_together(self):
        article = self.search()
        with patch("biodiscovery.core.workflow.verify"):
            saved = self.call("write_research_notes", notes=[
                dict(kind="finding", text="Dataset pattern", evidence_ids=["E01"],
                     basis="inference", impact="Check donor consistency"),
                dict(kind="methodology", text="External method", source_id=article["source_id"],
                     basis="reported", impact="Fit the donor-blocked model"),
            ])["research_notes"]
        self.assertTrue(saved[0]["record_id"])
        self.assertEqual(saved[1]["literature_id"], "L01")
        evidence_note = self.call("read_memory", record_id="N01")["records"][0]
        self.assertEqual(evidence_note["basis"], "inference")
        self.assertEqual(evidence_note["impact"], "Check donor consistency")
        self.assertEqual(evidence_note["evidence_ids"], ["computed"])

    def test_empty_primary_and_empty_or_timed_out_backup_are_not_tool_errors(self):
        self.ncbi_search.side_effect = None
        self.ncbi_search.return_value = []
        self.response.iter_bytes.return_value = [b'{"resultList":{"result":[]}}']
        empty = self.call("search_literature", query="public", purpose="compare")
        self.assertEqual(empty["results"], [])
        self.assertEqual(empty["query"], "public")
        self.stream.side_effect = [httpx.ReadTimeout("timeout"), httpx.ReadTimeout("timeout")]
        query = "macrophage fibrosis hypoxia single cell transcriptomics analysis"
        empty = self.call("search_literature", query=query, purpose="compare")
        self.assertEqual(empty, dict(results=[], query=query,
                                    hint="No matches found. Retry with 2-4 core English biological terms."))
        self.assertEqual(self.ncbi_search.call_args.args[0], "macrophage fibrosis hypoxia")
        self.assertEqual(self.stream.call_args.kwargs["params"]["query"], "macrophage fibrosis hypoxia")
        audit = json.loads((self.book.root / "tool_calls.jsonl").read_text().splitlines()[-1])["literature_http"]
        self.assertEqual([a["read_timeout_seconds"] for a in audit], [6, 8])

    def test_long_query_broadens_on_ncbi_before_backup_and_hints_at_fulltext(self):
        query = "macrophage fibrosis hypoxia tumor microenvironment single cell scRNA-seq analysis"
        meta = dict(source="MED", id="123", pmid="123", pmcid="PMC123", title="Title",
                    query="macrophage fibrosis hypoxia", searched_at="t1", provider="NCBI PubMed")
        self.ncbi_search.side_effect = [[], [(meta, "Primary abstract")]]
        result = self.call("search_literature", query=query, purpose="compare")["results"][0]
        self.assertEqual([c.args[0] for c in self.ncbi_search.call_args_list],
                         [query, "macrophage fibrosis hypoxia"])
        self.stream.assert_not_called()
        self.assertEqual(result["query"], query)
        self.assertEqual(result["broadened_query"], "macrophage fibrosis hypoxia")
        abstract = self.call("read_literature", paper_id=result["paper_id"], section=None, purpose="verify")
        for row in (result, abstract):
            self.assertTrue(row["fulltext_available"])
            self.assertIn("section='contents'", row["next_step_hint"])

    def test_reasoning_notes_can_cite_e_l_and_earlier_n_but_not_x(self):
        row = self.search()
        self.call("write_research_notes", notes=[dict(kind="finding", text="Literature",
            source_id=row["source_id"], basis="reported", impact="Check controls")])
        with patch("biodiscovery.core.workflow.verify"):
            self.call("write_research_notes", notes=[dict(kind="observation", text="Observation",
                evidence_ids=["E01", "L01"])])
            self.call("write_research_notes", notes=[dict(kind="hypothesis", text="Hypothesis",
                evidence_ids=["E01", "L01", "N01"])])
        note = self.call("read_memory", record_id="N02")["records"][0]
        self.assertEqual(note["evidence_ids"], ["computed"])
        self.assertEqual(note["literature_ids"], ["L01"])
        self.assertEqual(note["note_ids"], ["N01"])
        rejected = self.call("write_research_notes", error=True, notes=[
            dict(kind="finding", text="Invalid", evidence_ids=["X01"])])
        self.assertIn("record_evidence", rejected)

    def test_rebuilt_session_recovers_ids_and_saved_sources(self):
        row = self.search()
        note = dict(kind="finding", text="Extract", source_id=row["source_id"],
                    basis="reported", impact="Test alternative")
        first = self.call("write_research_notes", notes=[note])["research_notes"][0]
        normal = self.call("write_research_notes", notes=[
            dict(kind="hypothesis", text="Compare", evidence_ids=["L01"])])["research_notes"][0]
        self.state["reference_ids"]["X"] = ["prior-execution"]
        checkpoint = json.loads(json.dumps(self.state))
        self.memory.db.close()
        self.memory = Memory(self.book.root / "memory.sqlite", "dataset", "run")
        self.addCleanup(self.memory.db.close)
        self.port = build_scientific_session(self.manifest, self.book.root, self.runtime, None, self.memory)
        self.state = checkpoint
        self.assertEqual(self.port.resolve(self.state, "X01", "X"), "prior-execution")
        self.assertEqual(self.call("read_memory", record_id="N01")["records"][0]["record_id"],
                         normal["record_id"])
        revised = self.call("write_research_notes", notes=[
            dict(record_id="L01", reason="Correct interpretation", kind="finding", text="Corrected")])
        self.assertEqual(revised["research_notes"][0],
                         dict(record_id=first["record_id"], version=2, literature_id="L01"))
        saved = self.call("read_memory", record_id="L01", version=2)["records"][0]
        self.assertEqual(saved["literature"]["source_id"], row["source_id"])
        second = self.call("write_research_notes", notes=[dict(note, text="Separate observation")])
        self.assertEqual(second["research_notes"][0]["literature_id"], "L02")
        reread = self.call("read_literature", paper_id=row["paper_id"], purpose="verify")
        self.assertEqual(reread["pmid"], "123")
        self.assertEqual([c.metadata.get("kind") for c in self.book.book.cells], ["literature_knowledge"] * 3)

    def test_checkpoint_exchange_recovers_unsaved_passage(self):
        from copy import deepcopy

        row = self.search()
        self.state["exchanges"] = [dict(replies=[self.reply])]
        self.state = deepcopy(self.state)
        self.port = build_scientific_session(self.manifest, self.book.root, self.runtime, None, self.memory)
        note = dict(kind="finding", text="From checkpoint", source_id=row["source_id"],
                    basis="reported", impact="Test alternative")
        saved = self.call("write_research_notes", notes=[note])
        self.assertEqual(saved["research_notes"][0]["literature_id"], "L01")

    def test_failed_requests_are_recoverable_and_diagnostics_stay_local(self):
        self.response.raise_for_status.side_effect = None
        self.stream.side_effect = [httpx.ReadTimeout("secret proxy URL"),
                                   httpx.ConnectTimeout("secret proxy URL")]
        args = dict(query="public", purpose="compare", error=True)
        self.assertEqual(self.call("search_literature", **args),
                         "Europe PMC request failed or content unavailable")
        self.assertNotIn("literature_http", self.reply)
        rows = (self.book.root / "tool_calls.jsonl").read_text().splitlines()
        self.assertNotIn("secret proxy URL", rows[-1])
        audit = json.loads(rows[-1])["literature_http"]
        self.assertEqual([x["exception_type"] for x in audit], ["ReadTimeout", "ConnectTimeout"])
        self.assertIsNone(audit[0]["status_code"])
        self.assertGreaterEqual(audit[0]["elapsed_ms"], 0)
        self.stream.side_effect = None
        self.response.iter_bytes.return_value = [b"invalid"]
        self.call("search_literature", **args)
        self.assertEqual(self.stream.call_count, 3)

    def test_gateway_retry_records_both_status_codes(self):
        gateway = httpx.Response(503, request=httpx.Request("GET", "https://example.org"))
        from contextlib import nullcontext
        self.stream.side_effect = [nullcontext(gateway), self.stream.return_value]
        self.search()
        rows = (self.book.root / "tool_calls.jsonl").read_text().splitlines()
        audit = json.loads(rows[-1])["literature_http"]
        self.assertEqual([x["status_code"] for x in audit], [503, 200])
        self.assertEqual(audit[0]["detail"], "HTTP 503")

    def test_graph_shares_passage_budget_across_reads(self):
        from biodiscovery.agent import run_study
        from biodiscovery.core.model import ModelResponse

        class Driver:
            name = "offline"

            def turn(self, context, tools, previous):
                if previous is None:
                    return ModelResponse([dict(type="tool_use", id="search", name="search_literature",
                                               input=dict(query="public", purpose="verify"))], None, "tool_use")
                paper = json.loads(previous["result"]["content"])["results"][0]["paper_id"]
                return ModelResponse([
                    dict(type="tool_use", id=f"read-{i}", name="read_literature",
                         input=dict(paper_id=paper, purpose="verify", offset=i * 10, independent=True))
                    for i in range(3)], None, "tool_use")

        dataset = self.book.root / "batch.h5ad"
        dataset.touch()
        output = self.book.root / "batch"
        with patch.dict("os.environ", {"BDA_OUTPUT_CHARS": "30"}):
            run_study(dataset, output, "Offline", {}, Driver(), no_skills=True, budget=2)
        rows = [json.loads(line) for line in (output / "tool_calls.jsonl").read_text().splitlines()]
        reads = [json.loads(row["result"]["content"]) for row in rows if row["call"]["name"] == "read_literature"]
        self.assertEqual([len(row["passage"]) for row in reads], [10, 10, 10])
        self.assertEqual([row["next_offset"] for row in reads], [10, 20, 30])

    def test_offline_graph_preserves_source_through_finalization(self):
        from biodiscovery.agent import run_study
        from biodiscovery.core.model import ModelResponse

        class Driver:
            name = "offline"

            def turn(self, context, tools, previous):
                if previous is None:
                    name = "search_literature"
                    args = dict(query="public", purpose="compare")
                else:
                    source = json.loads(previous["result"]["content"])["results"][0]
                    name = "write_research_notes"
                    args = dict(notes=[dict(kind="methodology", text="Method limits",
                                            source_id=source["source_id"], basis="inference",
                                            impact="Check design")])
                return ModelResponse([dict(type="tool_use", id=name, name=name, input=args)], None, "tool_use")

            def summarize(self, context, **kwargs):
                self.context = context
                return "L01 suggests a design check.", {}

        driver = Driver()
        dataset = self.book.root / "fixture.h5ad"
        dataset.touch()
        output = self.book.root / "run"
        report = run_study(dataset, output, "Offline", {}, driver, budget=3, no_skills=True)
        self.assertEqual(report["summary"]["cited_literature"], ["L01"])
        self.assertFalse(report["evidence"])
        self.assertNotIn("raw abstract", str(driver.context))
        self.assertIn("10.1234/test", (output / "report.md").read_text())
        self.assertIn("Check design", (output / "research.ipynb").read_text())


class NCBILiteratureTest(TestCase):
    def test_primary_xml_cached_pages_and_cross_provider_identity(self):
        from biodiscovery.core.literature import Literature

        client = Literature(100)
        notebook = SimpleNamespace(write_markdown=lambda *args, **kwargs: None)
        search_xml = b"""<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>123</PMID>
        <Article><ArticleTitle>A <i>study</i></ArticleTitle><Abstract>
        <AbstractText Label="METHODS">A <b>structured</b> abstract.</AbstractText>
        </Abstract></Article></MedlineCitation><PubmedData><ArticleIdList>
        <ArticleId IdType="pmc">PMC456</ArticleId><ArticleId IdType="doi">10.1234/TEST</ArticleId>
        </ArticleIdList></PubmedData></PubmedArticle></PubmedArticleSet>"""
        full_xml = b"""<pmc-articleset><article><front><article-meta>
        <article-id pub-id-type="pmc">456</article-id></article-meta></front>
        <body><sec><title>Methods</title><p>Full text.</p></sec></body></article></pmc-articleset>"""
        query = dict(query="public", purpose="verify", limit=1)
        with patch.object(client.ncbi, "request", side_effect=[
                (b'{"esearchresult":{"idlist":["123"]}}', "t1"), (search_xml, "t2"), (full_xml, "t3")]) as request:
            row = client.run(query, notebook)["results"][0]
            self.assertEqual(row["passage"], "METHODS: A structured abstract.")
            self.assertEqual(row["doi"], "10.1234/test")
            ref = dict(paper_id=row["paper_id"], purpose="verify")
            self.assertEqual(client.run(ref, notebook)["fetched_at"], "t2")
            self.assertEqual(client.run(dict(ref, section="contents"), notebook)["contents"], {"1": "Methods"})
            self.assertEqual(client.run(dict(ref, section="1"), notebook)["content_provider"], "NCBI PMC")
            self.assertEqual([call.kwargs["db"] for call in request.call_args_list], ["pubmed", "pubmed", "pmc"])
        with patch.object(client.ncbi, "request", side_effect=ValueError("NCBI down")), patch.object(
                client, "backup_search", return_value=[(dict(
                    pmid="123", source="MED", id="123", title="A study", searched_at="t4",
                    provider="Europe PMC"), "Backup abstract")]) as fallback:
            same = client.run(dict(query, query="other"), notebook)["results"][0]
            self.assertEqual(same["paper_id"], row["paper_id"])
            self.assertEqual(same["content_provider"], "NCBI PubMed")
            fallback.assert_called_once_with("other", 1)

    def test_search_enriches_missing_abstract_and_caches_backup(self):
        from biodiscovery.core.literature import Literature

        client = Literature(100)
        book = SimpleNamespace(write_markdown=lambda *args, **kwargs: None)
        meta = dict(source="MED", id="42", pmid="42", title="Paper", searched_at="t1", query="public",
                    provider="NCBI PubMed")
        with patch.object(client.ncbi, "search", return_value=[(meta, "")]), patch.object(
                client, "backup_search", return_value=[(dict(meta, abstract_fetched_at="t2"), "Backup abstract")]) as backup:
            row = client.run(dict(query="public", purpose="verify"), book)["results"][0]
            self.assertEqual(row["passage"], "Backup abstract")
            self.assertEqual(row["content_provider"], "Europe PMC")
            client.run(dict(paper_id=row["paper_id"], purpose="verify"), book)
            backup.assert_called_once_with("EXT_ID:42 AND SRC:MED", 1)


    def test_primary_exception_or_empty_results_switch_to_backup(self):
        from biodiscovery.core.literature import Literature

        for failure in (RuntimeError("bad response"), []):
            with self.subTest(failure=failure):
                client = Literature(100)
                result = [(dict(source="MED", id="42", pmid="42"), "Abstract")]
                with patch.object(client.ncbi, "search", side_effect=[failure]), patch.object(
                        client, "backup_search", return_value=result) as backup:
                    self.assertEqual(client.find("public", 1)[0][1], "Abstract")
                    backup.assert_called_once_with("public", 1)
        with patch.object(client.ncbi, "search", side_effect=KeyboardInterrupt), patch.object(
                client, "backup_search") as backup:
            with self.assertRaises(KeyboardInterrupt):
                client.find("public", 1)
            backup.assert_not_called()

    def test_full_text_keeps_figure_captions_table_rows_and_notes(self):
        from biodiscovery.core.literature import parse_sections

        pages = parse_sections(b"""<article><front><article-meta>
            <article-id pub-id-type="pmc"> PMC123 
 </article-id>
            </article-meta></front><body><sec><title>Results</title><p>Main finding.</p>
            <fig><label>Figure 1</label><caption><p>Validation cohort.</p></caption></fig>
            <table-wrap><label>Table 2</label><caption>Measurements</caption><table>
            <tr><th>Group</th><th>N</th></tr><tr><td>Control</td><td>12</td></tr></table>
            <table-wrap-foot><p>Independent samples.</p></table-wrap-foot></table-wrap>
            </sec></body></article>""", "PMC123")
        self.assertIn("Main finding.", pages["1"][1])
        supplement = pages["figures-tables"][1]
        for text in ("Figure 1", "Validation cohort.", "Table 2", "Measurements", "Control | 12",
                     "Independent samples."):
            self.assertIn(text, supplement)

    def test_oversized_checkpoint_exchange_keeps_ids_without_all_passages(self):
        replies = []
        for i in range(3):
            body = dict(source_id=f"source-{i}", paper_id="paper", section="1", start=i*3000,
                        end=(i+1)*3000, next_offset=(i+1)*3000, passage="x"*3000)
            replies.append(dict(call=dict(name="read_literature"), result=dict(
                is_error=False, content=json.dumps(body))))
        view = compact_literature(dict(replies=replies), passage_budget=5000)
        self.assertEqual(sum(len(json.loads(r["result"]["content"]).get("passage", ""))
                             for r in view["replies"]), 3000)
        self.assertIn("source-2", view["replies"][2]["result"]["content"])
        self.assertIn("next_offset", view["replies"][2]["result"]["content"])
