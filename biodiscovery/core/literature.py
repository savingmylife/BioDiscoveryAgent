"""Run-local literature pages and controller-issued citation locators."""
from datetime import datetime, timezone
from functools import lru_cache, partial
from html import escape
import json
from os import getenv, strerror
import re
import ssl
from threading import Lock
from time import monotonic, sleep
from uuid import uuid4
import xml.etree.ElementTree as ET

import httpx

from .model import schema, TEXT, PAGE

BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest/"
NCBI = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
CONVERTER = "https://pmc.ncbi.nlm.nih.gov/tools/idconv/api/v1/articles/"
_NCBI_LOCK = Lock()
_NCBI_LAST_REQUEST = 0.0


def pace_ncbi(has_key):
    global _NCBI_LAST_REQUEST
    with _NCBI_LOCK:
        sleep(max(0, (0.11 if has_key else 0.35) - (monotonic() - _NCBI_LAST_REQUEST)))
        _NCBI_LAST_REQUEST = monotonic()


SEARCH = schema("search_literature", "Search public literature using only 2–4 core English biological terms per query. Returns abstract pages.",
                dict(query={**TEXT, "maxLength": 500}, purpose=TEXT,
                     limit=dict(type="integer", minimum=1, maximum=5)), optional=("limit",))
READ_PAPER = schema("read_literature", "Use a returned paper_id. The default is the abstract. Use section=contents to find Results, Figures & Tables, then read a returned section ID.",
                    dict(paper_id=TEXT, purpose=TEXT, section={"anyOf": [TEXT, {"type": "null"}]}, offset=PAGE), optional=("section", "offset"))


def fetch(path, *, audit=None, service="Europe PMC", base=BASE, **params):
    timeouts = (6, 8) if service == "Europe PMC" else (12, 20)
    for attempt, read_timeout in enumerate(timeouts, 1):
        if base == NCBI:
            pace_ncbi(bool(params.get("api_key")))
        started = monotonic()
        status = None
        endpoint = (path or "idconv") if service == "NCBI" else (
            "search" if path == "search" else "fullTextXML")
        diagnostic = dict(service=service, endpoint=endpoint,
                          database=params.get("db"),
                          attempt=attempt, read_timeout_seconds=read_timeout)
        try:
            with httpx.stream("GET", base + path, params=params,
                              timeout=httpx.Timeout(read_timeout, connect=5)) as response:
                status = response.status_code
                response.raise_for_status()
                data = bytearray()
                for chunk in response.iter_bytes(65536):
                    data.extend(chunk)
                    if len(data) > 8_000_000:
                        raise ValueError(f"{service} response too large")
                return bytes(data), datetime.now(timezone.utc).isoformat()
        except httpx.HTTPError as exc:
            diagnostic["exception_type"] = type(exc).__name__
            # Transport exceptions can contain proxy URLs or credentials.
            if isinstance(exc, httpx.HTTPStatusError):
                detail = f"HTTP {status}"
            elif isinstance(exc, httpx.TimeoutException):
                if isinstance(exc, httpx.ConnectTimeout):
                    detail = "Timed out establishing connection"
                elif isinstance(exc, httpx.ReadTimeout):
                    detail = "Timed out waiting for response headers" if status is None else "Timed out reading response body"
                else:
                    detail = "Timed out during HTTP transfer"
            elif isinstance(exc, httpx.ProxyError):
                detail = "Proxy negotiation failed"
            else:
                detail = "HTTP transport failed"
                cause = exc
                while cause:
                    if isinstance(cause, OSError) and cause.errno is not None:
                        diagnostic["errno"] = cause.errno
                        if isinstance(cause, ssl.SSLError):
                            detail = "TLS handshake or certificate verification failed"
                        elif isinstance(cause.errno, int):
                            detail = strerror(cause.errno)
                        break
                    cause = cause.__cause__
            diagnostic["detail"] = detail
            transient = isinstance(exc, (httpx.TimeoutException, httpx.NetworkError,
                                         httpx.RemoteProtocolError, httpx.ProxyError))
            if attempt == 2 or not (transient or status in {408, 429, 502, 503, 504}):
                raise ValueError(f"{service} request failed or content unavailable") from exc
            if status == 429:
                retry_after = exc.response.headers.get("Retry-After", "") if isinstance(exc, httpx.HTTPStatusError) else ""
                delay = int(retry_after) if retry_after.isascii() and retry_after.isdigit() and len(retry_after) <= 6 else 1
                if delay > (1 if service == "Europe PMC" else 20):
                    raise ValueError(f"{service} rate limit exceeded") from exc
                sleep(max(1, delay))
        except ValueError as exc:
            diagnostic.update(exception_type=type(exc).__name__, detail=str(exc))
            raise
        finally:
            if audit is not None:
                audit.append(dict(diagnostic, status_code=status,
                                  elapsed_ms=round((monotonic() - started) * 1000)))


def sections(pmc, *, request=fetch):
    raw, when = request(pmc + "/fullTextXML")
    return parse_sections(raw, pmc), when


def parse_sections(raw, pmc):
    root = parse_xml(raw)
    article = root if root.tag == "article" else root.find("./article")
    if article is None:
        raise ValueError("No accessible PMC article XML")
    root = article
    ids = [node_text(n) for n in root.findall("./front/article-meta/article-id")
           if n.get("pub-id-type") in ("pmc", "pmcid")]
    if not ids or not any(i in (pmc, pmc[3:]) for i in ids):
        raise ValueError("Mismatched PMC identifier")
    pages = {}
    for i, node in enumerate(root.findall("./body/sec"), 1):
        title = "".join(node.find("title").itertext()) if node.find("title") is not None else str(i)
        content = "\n".join("".join(p.itertext()) for p in node.iter("p"))
        if content.strip():
            pages[str(i)] = (title[:160], content)
    body = root.find("./body")
    if body is not None:
        paragraphs = ["".join(p.itertext()) for p in body.findall("./p")]
        if any(p.strip() for p in paragraphs):
            pages["0"] = ("Body", "\n".join(paragraphs))
    supplements = []
    if body is not None:
        for node in body.iter():
            if node.tag == "fig":
                text = " ".join(filter(None, (node_text(node.find("label")), node_text(node.find("caption")))))
            elif node.tag == "table-wrap":
                rows = [" | ".join(node_text(cell) for cell in row) for row in node.iter("tr")]
                text = "\n".join(filter(None, (node_text(node.find("label")), node_text(node.find("caption")),
                                                "\n".join(rows), node_text(node.find("table-wrap-foot")))))
            else:
                continue
            if text:
                supplements.append(text)
    if supplements:
        pages["figures-tables"] = ("Figures & Tables", "\n\n".join(supplements))
    if not pages:
        raise ValueError("No readable body sections")
    return pages


def search(query, limit, *, request=fetch):
    raw, when = request("search", query=query, resultType="core", format="json", pageSize=limit)
    try:
        rows = json.loads(raw)["resultList"]["result"]
        if not isinstance(rows, list):
            raise TypeError
        papers = []
        for row in rows[:limit]:
            meta = {k: str(row[k])[:500] for k in (
                "source", "id", "pmid", "pmcid", "doi", "title", "pubYear", "authorString",
                "journalTitle", "isOpenAccess", "pubType") if row.get(k)}
            if not meta.get("title") or not re.fullmatch("[A-Za-z0-9_.-]+", meta["source"] + meta["id"]):
                raise ValueError
            meta.update(query=query, searched_at=when, provider="Europe PMC", abstract_provider="Europe PMC",
                        abstract_fetched_at=when,
                        url=f'https://europepmc.org/article/{meta["source"]}/{meta["id"]}')
            papers.append((meta, re.sub("<[^>]+>", " ", row.get("abstractText") or "").strip()))
        return papers
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ValueError("Invalid Europe PMC search response") from exc


def parse_xml(raw):
    try:
        root = ET.fromstring(raw)
    except (ET.ParseError, LookupError) as exc:
        raise ValueError("Invalid literature XML") from exc
    for node in root.iter():
        node.tag = node.tag.split("}")[-1]
    return root


def node_text(node):
    return "".join(node.itertext()).strip() if node is not None else ""


def canonical(meta):
    for key, pattern in (("pmid", r"[0-9]+"), ("pmcid", r"PMC[0-9]+")):
        if not re.fullmatch(pattern, meta.get(key, "")):
            meta.pop(key, None)
    if doi := meta.get("doi"):
        meta["doi"] = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", doi.strip(), flags=re.I).lower()
    if pmid := meta.get("pmid"):
        meta.update(source="MED", id=pmid, url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/")
    elif pmcid := meta.get("pmcid"):
        meta.update(source="PMC", id=pmcid, url=f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/")
    return meta


class NCBIClient:
    def __init__(self, audit):
        self.audit = audit
        self.key = getenv("NCBI_API_KEY", "").strip()
        self.email = getenv("NCBI_EMAIL", "").strip()

    def request(self, endpoint, **params):
        if self.key:
            params["api_key"] = self.key
        if self.email:
            params["email"] = self.email
        return fetch(endpoint, audit=self.audit, service="NCBI", base=NCBI,
                     tool="BioDiscoveryAgent", **params)

    def search(self, query, limit):
        raw, searched_at = self.request("esearch.fcgi", db="pubmed", term=query, retmax=limit, retmode="json")
        try:
            result = json.loads(raw)["esearchresult"]
            ids = result["idlist"]
            if (not isinstance(ids, list) or result.get("errorlist") or
                    any(not isinstance(i, str) or not re.fullmatch(r"[0-9]+", i) for i in ids)):
                raise ValueError
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            raise ValueError("Invalid NCBI search response") from exc
        if not ids:
            return []
        raw, when = self.request("efetch.fcgi", db="pubmed", id=",".join(ids[:limit]), retmode="xml")
        root = parse_xml(raw)
        records = {}
        for record in root.findall("./PubmedArticle"):
            citation = record.find("MedlineCitation")
            if citation is None:
                continue
            pmid = citation.findtext("PMID", "")
            article = citation.find("Article")
            if article is None or pmid not in ids or not node_text(article.find("ArticleTitle")):
                continue
            identifiers = {n.get("IdType"): node_text(n) for n in record.findall("./PubmedData/ArticleIdList/ArticleId")}
            doi = identifiers.get("doi") or next((node_text(n) for n in article.findall("ELocationID")
                                                 if n.get("EIdType") == "doi"), "")
            meta = canonical(dict(pmid=pmid, pmcid=identifiers.get("pmc", ""), doi=doi,
                                  title=node_text(article.find("ArticleTitle")), query=query, searched_at=searched_at,
                                  pubYear=article.findtext("./Journal/JournalIssue/PubDate/Year", ""),
                                  journalTitle=article.findtext("./Journal/Title", ""),
                                  pubType="; ".join(map(node_text, article.findall("./PublicationTypeList/PublicationType"))),
                                  authorString=", ".join(node_text(n.find("CollectiveName")) or
                                                         " ".join(filter(None, (n.findtext("LastName"), n.findtext("Initials"))))
                                                         for n in article.findall("./AuthorList/Author")),
                                  provider="NCBI PubMed", abstract_provider="NCBI PubMed", abstract_fetched_at=when))
            abstract = "\n".join((f"{n.get('Label')}: " if n.get("Label") else "") + node_text(n)
                                 for n in article.findall("./Abstract/AbstractText") if node_text(n))
            records[pmid] = ({k: v[:500] for k, v in meta.items() if v}, abstract)
        if not records:
            raise ValueError("PubMed returned no usable citation records")
        return [records[i] for i in ids[:limit] if i in records]

    def convert(self, meta):
        identifier = next((meta[k] for k in ("pmid", "doi") if meta.get(k)), None)
        if not identifier:
            return {}
        raw, _ = fetch("", audit=self.audit, service="NCBI", base=CONVERTER,
                       ids=identifier, format="json", tool="BioDiscoveryAgent",
                       **({"email": self.email} if self.email else {}))
        try:
            records = json.loads(raw)["records"]
            if len(records) != 1 or records[0].get("status") == "error":
                return {}
            row = records[0]
            key = "pmid" if meta.get("pmid") else "doi"
            return canonical({k: str(row[k]) for k in ("pmid", "pmcid", "doi") if row.get(k)}) if (
                str(row.get(key, "")).lower() == identifier.lower()) else {}
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ValueError("Invalid PMC ID Converter response") from exc

    def sections(self, pmc):
        raw, when = self.request("efetch.fcgi", db="pmc", id=pmc[3:], retmode="xml")
        return parse_sections(raw, pmc), when, "NCBI PMC"


def citation(source):
    identifiers = " · ".join(f"{key.upper()} {source[key]}" for key in ("pmid", "pmcid", "doi") if source.get(key))
    location = source.get("heading", source["section"])
    if "start" in source:
        location += f" [{source['start']}, {source['end']})"
    query = escape(source["query"])
    if broadened := source.get("broadened_query"):
        query += f" → {escape(broadened)}"
    return (f"- [文献来源]({source['url']}) · {escape(source['title'])} · {escape(identifiers)}  \n"
            f"  {escape(location)} · {source.get('content_provider', source.get('provider', 'Europe PMC'))} · {source['fetched_at']}  \n"
            f"  检索词 {query} · {source['searched_at']}")



_QUERY_MODIFIERS = re.compile(
    r"\b(?:tumou?r[ -]+microenvironment|single[ -]+cell|scrna[ -]?seq|transcriptomics|analysis|"
    r"positive|associated|cells?|and|or|not)\b", re.I)


def broaden_query(query):
    plain = re.sub(r"\[[^\]]+\]", " ", query)
    tokens = re.compile(r"[A-Za-z0-9]+(?:[-/][A-Za-z0-9]+)*")
    words = tokens.findall(plain)
    if sum(w.lower() not in {"and", "or", "not"} for w in words) <= 4:
        return None
    core = []
    seen = set()
    for term in tokens.findall(_QUERY_MODIFIERS.sub(" ", plain)):
        if term.lower() not in seen:
            seen.add(term.lower())
            core.append(term)
        if len(core) == 3:
            break
    return " ".join(core) if core else None

def literature_passage_budget(output_chars):
    """Bound text before creating source IDs and continuation offsets."""
    return min(3600, output_chars)


class Literature:
    def __init__(self, budget):
        self.budget = literature_passage_budget(budget)
        self.audit = []
        request = partial(fetch, audit=self.audit)
        self.backup_search = partial(search, request=request)
        self.backup_sections = partial(sections, request=request)
        self.ncbi = NCBIClient(self.audit)
        self.search = lru_cache(12)(self.find)
        self.sections = lru_cache(3)(self.full_text)
        self.backup_record = lru_cache(12)(self.find_backup_record)
        self.convert = lru_cache(24)(self.find_ids)
        self.paper_ids = {}
        self.papers = {}
        self.sources = {}

    def note_failure(self, start, error):
        if len(self.audit) > start and "exception_type" not in self.audit[-1]:
            self.audit[-1].update(exception_type=type(error.__cause__ or error).__name__,
                                  detail="Literature provider could not supply usable content")

    def find(self, query, limit):
        effective_query = query
        primary_empty = False
        start = len(self.audit)
        try:
            results = self.ncbi.search(query, limit)
            if results:
                return results
            primary_empty = True
            if shorter := broaden_query(query):
                effective_query = shorter
                results = self.ncbi.search(shorter, limit)
                if results:
                    return [(dict(meta, query=query, broadened_query=shorter), text)
                            for meta, text in results]
        except Exception as exc:
            self.note_failure(start, exc)
        start = len(self.audit)
        try:
            rows = self.backup_search(effective_query, limit)
        except Exception as exc:
            self.note_failure(start, exc)
            if primary_empty:
                return []
            raise
        return [(dict(canonical(meta), query=query, broadened_query=effective_query)
                 if effective_query != query else canonical(meta), text) for meta, text in rows]

    def find_ids(self, pmid, doi):
        start = len(self.audit)
        try:
            return self.ncbi.convert(dict(pmid=pmid, doi=doi))
        except Exception as exc:
            self.note_failure(start, exc)
            return {}

    def full_text(self, pmc):
        start = len(self.audit)
        try:
            return self.ncbi.sections(pmc)
        except Exception as exc:
            self.note_failure(start, exc)
            pages, when = self.backup_sections(pmc)
            return pages, when, "Europe PMC"

    def find_backup_record(self, pmid):
        rows = self.backup_search(f"EXT_ID:{pmid} AND SRC:MED", 1)
        return next(((canonical(meta), text) for meta, text in rows if meta.get("pmid") == pmid), None)

    def restore(self, row):
        if source_id := row.get("source_id"):
            self.sources.setdefault(source_id, {k: v for k, v in row.items() if k != "passage"})
        paper = row.get("paper_id")
        if not paper:
            return
        meta = canonical({k: v for k, v in row.items() if k not in {
            "paper_id", "source_id", "section", "contents", "passage", "start", "end",
            "next_offset", "fetched_at", "content_provider", "heading", "unavailable",
            "fulltext_available", "next_step_hint"}})
        if not {"source", "id", "searched_at"} <= meta.keys():
            return
        abstract = (row["passage"] if row.get("section") == "abstract" and row.get("start") == 0
                    and row.get("next_offset") is None and "passage" in row else None)
        if paper not in self.papers or (self.papers[paper][1] is None and abstract is not None):
            self.register(meta, abstract, paper=paper)

    def register(self, meta, abstract, *, paper=None):
        meta = canonical(dict(meta))
        keys = [(k, meta[k]) for k in ("pmid", "pmcid", "doi") if meta.get(k)]
        keys.append((meta["source"], meta["id"]))
        paper = paper or next((self.paper_ids[key] for key in keys if key in self.paper_ids), None) or uuid4().hex
        for key in keys:
            self.paper_ids[key] = paper
        if paper in self.papers:
            prior, prior_abstract = self.papers[paper]
            for key, value in prior.items():
                if key != "broadened_query":
                    meta.setdefault(key, value)
            if prior_abstract:
                abstract = prior_abstract
                for key in ("abstract_provider", "abstract_fetched_at"):
                    meta[key] = prior[key]
        self.papers[paper] = meta, abstract
        return paper

    def page(self, paper, section, offset, size):
        if paper not in self.papers:
            raise ValueError("Use a returned paper_id")
        meta, content = self.papers[paper]
        result = dict(meta, paper_id=paper, section=section,
                      fetched_at=meta.get("abstract_fetched_at", meta["searched_at"]),
                      content_provider=meta.get("abstract_provider", meta.get("provider")))
        if section == "abstract" and re.fullmatch(r"PMC[0-9]+", meta.get("pmcid", "")):
            result.update(fulltext_available=True, next_step_hint=(
                "Call read_literature with section='contents' to inspect Results, Figures & Tables."))
        if section == "abstract" and content is None and meta.get("pmid"):
            if meta.get("abstract_provider") != "Europe PMC":
                rows = self.search(f'{meta["pmid"]}[uid]', 1)
                for current, abstract in rows:
                    if current.get("pmid") == meta["pmid"] and abstract:
                        content = abstract
                        result.update(fetched_at=current["abstract_fetched_at"],
                                      content_provider=current["abstract_provider"])
                        meta.update(abstract_provider=result["content_provider"],
                                    abstract_fetched_at=result["fetched_at"])
                        self.papers[paper] = meta, content
                        break
        if section == "abstract" and not content and meta.get("pmid") and (
                meta.get("provider") == "NCBI PubMed" or content is None):
            start = len(self.audit)
            try:
                backup = self.backup_record(meta["pmid"])
            except Exception as exc:
                self.note_failure(start, exc)
                backup = None
            if backup:
                source, content = backup
                result.update(fetched_at=source["abstract_fetched_at"], content_provider="Europe PMC")
                result["abstract_fetched_at"] = result["fetched_at"]
                result["abstract_provider"] = "Europe PMC"
        if section != "abstract":
            pmc = meta.get("pmcid", "")
            if not pmc:
                ids = self.convert(meta.get("pmid", ""), meta.get("doi", ""))
                pmc = ids.get("pmcid", "")
                if not pmc and meta.get("pmid") and meta.get("provider") == "NCBI PubMed":
                    backup = self.backup_record(meta["pmid"])
                    if backup:
                        ids = backup[0]
                        pmc = ids.get("pmcid", "")
                for key in ("pmid", "pmcid", "doi"):
                    if ids.get(key):
                        meta.setdefault(key, ids[key])
                        self.paper_ids[(key, meta[key])] = paper
                        result[key] = meta[key]
            if not re.fullmatch("PMC[0-9]+", pmc):
                raise ValueError("No open PMC full text")
            pages, result["fetched_at"], result["content_provider"] = self.sections(pmc)
            if section == "contents":
                items = list(pages.items())[offset:offset+20]
                end = offset + len(items)
                return dict(result, contents={k: v[0] for k, v in items},
                            next_offset=end if end < len(pages) else None)
            if section not in pages:
                raise ValueError("Use section=contents for valid IDs")
            result["heading"], content = pages[section]
        if not content:
            return dict(result, unavailable=True)
        if offset >= len(content):
            raise ValueError("Offset outside content")
        if size <= 0:
            return dict(result, next_offset=offset)
        end = min(offset + size, len(content))
        result.update(start=offset, end=end, next_offset=end if end < len(content) else None)
        result["source_id"] = uuid4().hex
        self.sources[result["source_id"]] = result
        return dict(result, passage=content[offset:end])

    def run(self, args, notebook=None, *, passage_budget=None):
        self.audit.clear()
        budget = self.budget if passage_budget is None else min(self.budget, passage_budget)
        try:
            return self._run(args, budget)
        except ValueError as exc:
            self.note_failure(0, exc)
            raise

    def _run(self, args, budget):
        if "query" in args:
            query = " ".join(args["query"].split())
            if not query:
                raise ValueError("Empty query")
            limit = args.get("limit", 3)
            results = []
            for meta, abstract in self.search(query, limit):
                paper = self.register(meta, abstract)
                if any(row["paper_id"] == paper for row in results):
                    continue
                size = min(1200, max(0, (budget - sum(len(row.get("passage", "")) for row in results))
                                              // (limit - len(results))))
                results.append(self.page(paper, "abstract", 0, size))
            if not results:
                return dict(results=[], query=query, hint="No matches found. Retry with 2-4 core English biological terms.")
            return dict(results=results)
        return self.page(args["paper_id"], args.get("section") or "abstract", args.get("offset", 0), budget)
