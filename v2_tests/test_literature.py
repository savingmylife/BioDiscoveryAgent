"""Offline tests for provider formats and V2 literature evidence."""
from io import BytesIO
import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from biodiscovery.literature import search_literature
from biodiscovery.agent import run_study
from v2_tests.test_workflow import Actions, action, accept, incomplete


def response(payload):
    return BytesIO(payload if isinstance(payload, bytes) else json.dumps(payload).encode())


def europe_pmc_item(identifier, **fields):
    return {"id": identifier, "source": "MED", "title": "Fixture article", **fields}


class LiteratureAdaptersTest(unittest.TestCase):
    def test_europe_pmc_filters_and_deduplicates_before_returning_cursor(self):
        items = [
            europe_pmc_item("1", doi="https://doi.org/10.1000/Example"),
            europe_pmc_item("2", doi="10.1000/example", pmid="42"),
            europe_pmc_item("3", journalInfo={"journal": {"title": "Frontiers in Fixture"}}),
            europe_pmc_item("4", title="Meeting abstracts"),
        ]
        with patch("biodiscovery.literature.urlopen", side_effect=[
            response(dict(resultList={"result": items}, nextCursorMark="next+mark", hitCount=9)),
            response(dict(resultList={"result": []}, nextCursorMark="next+mark", hitCount=9)),
        ]) as fetch:
            page = search_literature('"example term"[Title/Abstract]', 5, "*")
            self.assertEqual(page["query"], 'TITLE_ABS:"example term"')
            matched, = page["records"]
            self.assertEqual(matched["pmid"], "42")
            self.assertEqual([origin["id"] for origin in matched["provenance"]], ["1", "2"])
            self.assertEqual(page["next_cursor"], "next+mark")
            final = search_literature(page["requested_query"], 5, page["next_cursor"])
            self.assertIsNone(final["next_cursor"])
            self.assertEqual(parse_qs(urlsplit(fetch.call_args.args[0]).query)["cursorMark"], ["next+mark"])

    def test_pubmed_uses_native_query_and_structured_abstract(self):
        xml = b"""<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>42</PMID><Article>
          <Journal><JournalIssue><PubDate><MedlineDate>2020 Dec-Jan</MedlineDate></PubDate></JournalIssue>
            <Title>Fixture Journal</Title></Journal><ArticleTitle>A <i>formatted</i> title</ArticleTitle>
          <Abstract><AbstractText Label="RESULTS">A recorded abstract.</AbstractText></Abstract>
        </Article></MedlineCitation><PubmedData><ArticleIdList><ArticleId IdType="doi">10.1000/test</ArticleId>
        </ArticleIdList></PubmedData></PubmedArticle></PubmedArticleSet>"""
        with patch("biodiscovery.literature.urlopen", side_effect=[
            response({"esearchresult": {"idlist": ["42"], "count": "8"}}), response(xml),
        ]) as fetch:
            page = search_literature("fixture[Title/Abstract]", 1, "2", database="pubmed")
        first, second = [urlsplit(call.args[0]) for call in fetch.call_args_list]
        self.assertEqual(parse_qs(first.query)["term"], ["fixture[Title/Abstract]"])
        self.assertEqual(parse_qs(first.query)["retstart"], ["2"])
        self.assertEqual(parse_qs(second.query)["id"], ["42"])
        record, = page["records"]
        self.assertEqual((record["title"], record["year"], record["doi"], record["pmid"]),
                         ("A formatted title", "2020", "10.1000/test", "42"))
        self.assertEqual(record["abstract"], "RESULTS: A recorded abstract.")
        self.assertEqual(page["next_cursor"], "3")

    def test_semantic_scholar_returns_next_cursor_after_filtered_page(self):
        with patch("biodiscovery.literature.urlopen", return_value=response({
            "total": 100, "next": 3, "data": [{"paperId": "one", "title": "Record",
                                               "journal": {"name": "Frontiers in Fixture"}}],
        })) as fetch:
            page = search_literature("fixture term", 1, "2", database="semantic_scholar")
        self.assertEqual(parse_qs(urlsplit(fetch.call_args.args[0]).query)["offset"], ["2"])
        self.assertEqual(page["records"], [])
        self.assertEqual(page["next_cursor"], "3")


class LiteratureWorkflowTest(unittest.TestCase):
    def test_cross_database_duplicates_keep_source_and_reference_existing_evidence(self):
        def read(ctx):
            return "read_memory", {"record_id": next(iter(ctx["evidence"]))}

        model = Actions([
            action("search_literature", query="example", limit=1),
            action("search_literature", query="example", limit=1, database="semantic_scholar"),
            action("search_literature", query="example", limit=1, database="semantic_scholar", cursor="1"),
            read, incomplete, accept,
        ])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "study.rds"
            data.touch()
            run = root / "run"
            with patch("biodiscovery.literature.urlopen", side_effect=[
                response({"resultList": {"result": [europe_pmc_item("42", doi="10.1000/test")]}, "hitCount": 1}),
                response({"total": 2, "next": 1, "data": [{"paperId": "a", "title": "Same article",
                                                          "externalIds": {"DOI": "DOI:10.1000/TEST", "PubMed": "42"}}]}),
                response({"total": 2, "data": [{"paperId": "b", "title": "Same article again",
                                                "externalIds": {"PubMed": "42"}}]}),
            ]) as fetch:
                report = run_study(data, run, "Assess fixture sources", {}, model, literature=True)
            key, = report["evidence"]
            for turn in (2, 3):
                result = json.loads(model.turns[turn][2]["result"]["content"])
                self.assertNotIn("evidence_id", result)
                self.assertEqual(result["records"], [])
                copy, = result["duplicates"]
                self.assertEqual(copy["evidence_ids"], [key])
                self.assertEqual(copy["provenance"][0]["database"], "Semantic Scholar")
                self.assertTrue((run / result["retrieval"]).is_file())
            row, = json.loads(model.turns[4][2]["result"]["content"])["records"]
            self.assertEqual((row["record_id"], row["kind"]), (key, "literature"))
            self.assertEqual(fetch.call_count, 3)
