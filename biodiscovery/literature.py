"""On-demand bibliographic search adapters with a shared record and paging format."""
from base64 import urlsafe_b64decode, urlsafe_b64encode
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
from http.client import HTTPException
from io import BytesIO
import json
import re
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen
from uuid import uuid4
from xml.etree import ElementTree


EXCLUDED_TITLES = re.compile(r"conference abstracts|meeting abstracts|abstracts of the|abstract supplement", re.I)
PUBMED = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"


TIMEOUT_SECONDS = 8
SEARCH_SECONDS = 24
MAX_ATTEMPTS = 2
MAX_WAIT_SECONDS = 3
COOLDOWN_SECONDS = 30
MAX_RESPONSE_BYTES = 4 << 20


class LookupFailure(Exception):
    def __init__(self, status, message, *, http_status=None, retryable=False, retry_after=None):
        super().__init__(message)
        self.status = status
        self.http_status = http_status
        self.retryable = retryable
        self.retry_after = retry_after


def retry_after_seconds(value):
    if not value:
        return None
    try:
        if value.isascii() and value.isdecimal():
            return min(int(value), 86400)
        date = parsedate_to_datetime(value)
        return max(0, min(86400, (date - datetime.now(timezone.utc)).total_seconds()))
    except (ValueError, TypeError, OverflowError):
        return None


def _http_failure(error):
    code = error.code
    if code == 429:
        status, message = "rate_limited", "Provider rate limit reached."
    elif code in {400, 414, 422}:
        status, message = "invalid_query", "Provider rejected the submitted request."
    else:
        status, message = "service_unavailable", "Provider could not serve the request."
    try:
        body = json.loads(error.read(2048))
        provider_message = body.get("errMsg") or body.get("message") or body.get("error")
        if isinstance(provider_message, str):
            message += " " + " ".join(provider_message.split())[:240]
    except (AttributeError, OSError, ValueError, HTTPException):
        pass
    return LookupFailure(status, message, http_status=code,
                         retryable=code in {408, 425, 429} or 500 <= code <= 599,
                         retry_after=retry_after_seconds(error.headers.get("Retry-After")) if error.headers else None)


class ProviderRequest:
    def __init__(self, database, deadline, audit):
        self.database, self.deadline, self.audit = database, deadline, audit
        self.requests = []
        self.diagnostics = {}

    def __call__(self, endpoint, params, parse=json.load):
        for attempt in range(1, MAX_ATTEMPTS + 1):
            timeout = min(TIMEOUT_SECONDS, self.deadline - monotonic())
            if timeout <= 0:
                raise LookupFailure("connection_error", "Literature request time budget exhausted.", retryable=True)
            trace = dict(database=self.database, endpoint=endpoint, params=params, attempt=attempt,
                         timeout_seconds=round(timeout, 3), http_status=None,
                         time=datetime.now(timezone.utc).isoformat())
            error = None
            started = monotonic()
            try:
                with urlopen(endpoint + "?" + urlencode(params), timeout=timeout) as response:
                    trace["http_status"] = getattr(response, "status", 200)
                    # Bound both memory and elapsed time while consuming the response.
                    chunks, size = [], 0
                    read = getattr(response, "read1", response.read)
                    while chunk := read(min(65536, MAX_RESPONSE_BYTES + 1 - size)):
                        size += len(chunk)
                        if size > MAX_RESPONSE_BYTES:
                            raise LookupFailure("parse_error", "Provider response exceeds the size limit.")
                        if monotonic() >= self.deadline:
                            raise TimeoutError("Literature response time budget exhausted")
                        chunks.append(chunk)
                    result = parse(BytesIO(b"".join(chunks)))
            except HTTPError as exc:
                error = _http_failure(exc)
                exc.close()
            except (URLError, OSError, HTTPException) as exc:
                reason = exc.reason if isinstance(exc, URLError) else exc
                error = LookupFailure("connection_error", f"Provider connection failed ({type(reason).__name__}).",
                                      retryable=True)
            except (ValueError, ElementTree.ParseError) as exc:
                error = LookupFailure("parse_error", f"Invalid provider response ({type(exc).__name__}).")
            except LookupFailure as exc:
                error = exc
            trace["elapsed_seconds"] = round(monotonic() - started, 3)
            if error:
                if error.http_status is not None:
                    trace["http_status"] = error.http_status
                trace.update(status=error.status, message=str(error), retry_after_seconds=error.retry_after)
                delay = error.retry_after if error.retry_after is not None else 0.5 * 2 ** (attempt - 1)
                if (error.retryable and attempt < MAX_ATTEMPTS and delay <= MAX_WAIT_SECONDS
                        and delay < self.deadline - monotonic()):
                    trace["retry_wait_seconds"] = delay
            else:
                trace["status"] = "success"
            self.requests.append(trace)
            self.audit(dict(event="http_request", **trace))
            if error is None:
                return result
            if "retry_wait_seconds" not in trace:
                raise error
            sleep(trace["retry_wait_seconds"])


def _record(database, source, article_id, title, year, journal, pmid, doi, abstract, url, **bibliography):
    return dict(id=article_id, source=source, title=title, year=str(year) if year else None,
                journal=journal or "", pmid=str(pmid).strip() if pmid else None,
                doi=doi.strip() if doi else None, abstract=abstract, url=url,
                provenance=[dict(database=DATABASE_NAMES[database], source=source, id=article_id, url=url)],
                **{key: value for key, value in bibliography.items() if value})


def _europe_pmc(query, limit, cursor, fetch):
    mark = cursor or "*"
    payload = fetch("https://www.ebi.ac.uk/europepmc/webservices/rest/search", {
        "query": query, "format": "json", "resultType": "core", "pageSize": limit, "cursorMark": mark,
    })
    items = payload["resultList"]["result"]
    records = [
        _record("europe_pmc", item["source"], item["id"], item["title"], item.get("pubYear"),
                item.get("journalInfo", {}).get("journal", {}).get("title"), item.get("pmid"),
                item.get("doi"), item.get("abstractText"), f"https://europepmc.org/article/{item['source']}/{item['id']}",
                authors=item.get("authorString"), publication_date=item.get("firstPublicationDate"),
                volume=item.get("journalInfo", {}).get("volume"), issue=item.get("journalInfo", {}).get("issue"),
                pages=item.get("pageInfo"), pmcid=item.get("pmcid"))
        for item in items
    ]
    next_cursor = payload.get("nextCursorMark")
    return records, int(payload["hitCount"]), next_cursor if items and next_cursor != mark else None


def _offset(cursor, ceiling):
    if cursor is None:
        return 0
    if not re.fullmatch(r"[0-9]{1,5}", cursor) or int(cursor) >= ceiling:
        raise LookupFailure("invalid_query", "Use the next_cursor returned by this database.")
    return int(cursor)


def _pubmed(query, limit, cursor, fetch):
    offset = _offset(cursor, 10000)
    response = fetch(PUBMED + "esearch.fcgi", {
        "db": "pubmed", "term": query, "retmode": "json", "retstart": offset, "retmax": min(limit, 10000 - offset),
    })
    if response.get("error"):
        fetch.diagnostics["error"] = str(response["error"])[:300]
        raise LookupFailure("invalid_query", "PubMed rejected the query.")
    payload = response["esearchresult"]
    for key in ("querytranslation", "warninglist", "errorlist"):
        if key in payload:
            fetch.diagnostics[key] = payload[key]
    ids, total = payload["idlist"], int(payload["count"])
    if not ids:
        if payload.get("errorlist", {}).get("fieldsnotfound"):
            raise LookupFailure("invalid_query", "PubMed reported a query error.")
        return [], total, None
    root = fetch(PUBMED + "efetch.fcgi", {"db": "pubmed", "id": ",".join(ids), "retmode": "xml"},
                 lambda stream: ElementTree.parse(stream).getroot())
    if root.tag != "PubmedArticleSet":
        raise LookupFailure("parse_error", "PubMed did not return an article set.")

    def text(node):
        return "".join(node.itertext()).strip() if node is not None else None

    records = {}
    for entry in root:
        citation = entry.find("MedlineCitation")
        article = citation.find("Article") if citation is not None else entry.find("BookDocument")
        if article is None:
            continue
        pmid = citation.findtext("PMID") if citation is not None else article.findtext("PMID")
        if not pmid:
            continue
        doi = entry.findtext("PubmedData/ArticleIdList/ArticleId[@IdType='doi']") or article.findtext("ELocationID[@EIdType='doi']")
        abstract = [
            f"{node.attrib['Label']}: {text(node)}" if node.get("Label") else text(node)
            for node in article.findall("Abstract/AbstractText")
        ]
        date = article.findtext("Journal/JournalIssue/PubDate/Year") or article.findtext("ArticleDate/Year")
        if not date and (date_text := article.findtext("Journal/JournalIssue/PubDate/MedlineDate")):
            match = re.search(r"\b\d{4}\b", date_text)
            date = match[0] if match else None
        records[pmid] = _record(
            "pubmed", "MED", pmid, text(article.find("ArticleTitle")) or text(article.find("Book/BookTitle")),
            date, article.findtext("Journal/Title"), pmid, doi, "\n".join(filter(None, abstract)) or None,
            f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            authors=[a.findtext("CollectiveName") or " ".join(filter(None, (
                a.findtext("ForeName"), a.findtext("LastName")))) for a in article.findall("AuthorList/Author")],
            volume=article.findtext("Journal/JournalIssue/Volume"),
            issue=article.findtext("Journal/JournalIssue/Issue"),
            pages=article.findtext("Pagination/MedlinePgn"),
            pmcid=entry.findtext("PubmedData/ArticleIdList/ArticleId[@IdType='pmc']"),
        )
    next_offset = offset + len(ids)
    if not records or any(key not in records for key in ids):
        raise LookupFailure("parse_error", "PubMed did not return all requested article IDs.")
    return [records[key] for key in ids], total, (
        str(next_offset) if next_offset < min(total, 10000) else None
    )


def _semantic_scholar(query, limit, cursor, fetch):
    offset = _offset(cursor, 1000)
    payload = fetch("https://api.semanticscholar.org/graph/v1/paper/search", {
        "query": query, "offset": offset, "limit": min(limit, 1000 - offset),
        "fields": "title,year,journal,venue,externalIds,abstract,url,authors,publicationDate",
    })
    records = []
    for item in payload.get("data", []):
        article_id = item["paperId"]
        ids = item.get("externalIds") or {}
        journal = item.get("journal") or {}
        records.append(_record(
            "semantic_scholar", "S2", article_id, item["title"], item.get("year"),
            journal.get("name") or item.get("venue"), ids.get("PubMed"), ids.get("DOI"),
            item.get("abstract"), item.get("url") or f"https://www.semanticscholar.org/paper/{article_id}",
            authors=[a["name"] for a in item.get("authors") or [] if a.get("name")],
            publication_date=item.get("publicationDate"), volume=journal.get("volume"), pages=journal.get("pages"),
        ))
    next_offset = payload.get("next")
    return records, int(payload["total"]), str(next_offset) if offset < (next_offset or 0) < 1000 else None


def publication_keys(record):
    """Use every supplied identifier so records can match on either DOI or PMID."""
    keys = []
    if doi := record.get("doi"):
        doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", doi.strip(), flags=re.I).casefold()
        if doi:
            keys.append(f"doi:{doi}")
    if pmid := record.get("pmid"):
        if (pmid := pmid.strip()).isdigit():
            keys.append(f"pmid:{int(pmid)}")
    return keys


def paper_keys(record):
    return [*publication_keys(record), *(
        f"source:{item['database']}:{item['source']}:{item['id']}" for item in record["provenance"]
    )]


def _deduplicate(records):
    # A record carrying both identifiers can connect previously disjoint matches.
    groups = []
    for record in records:
        keys = set(paper_keys(record))
        matches = [group for group in groups if group[0] & keys]
        if not matches:
            groups.append((keys, record))
            continue
        known, first = matches[0]
        known.update(keys)
        for other_keys, other in [*matches[1:], (keys, record)]:
            known.update(other_keys)
            for field in ("title", "year", "journal", "pmid", "doi", "abstract", "authors",
                          "publication_date", "volume", "issue", "pages", "pmcid"):
                if not first.get(field) and other.get(field):
                    first[field] = other[field]
            for source in other["provenance"]:
                if source not in first["provenance"]:
                    first["provenance"].append(source)
        for group in matches[1:]:
            groups.remove(group)
    return [record for _, record in groups]


_DATABASES = {
    "europe_pmc": ("Europe PMC", _europe_pmc),
    "pubmed": ("PubMed", _pubmed),
    "semantic_scholar": ("Semantic Scholar", _semantic_scholar),
}
DATABASE_NAMES = {key: name for key, (name, _) in _DATABASES.items()}


DEFAULT_ORDER = ("pubmed", "europe_pmc", "semantic_scholar")
UNAVAILABLE = frozenset({"rate_limited", "service_unavailable", "connection_error", "parse_error"})
PAGE_STATUSES = frozenset({"success", "no_results"})


def search_key(database, query, limit, cursor):
    identity = json.dumps([database, query, limit, cursor], ensure_ascii=False, separators=(",", ":"))
    return sha256(identity.encode()).hexdigest()


def _page_token(database, query, limit, native):
    if native is None:
        return None
    data = json.dumps([database, search_key(database, query, limit, None), native], separators=(",", ":"))
    return urlsafe_b64encode(data.encode()).decode()


def _decode_cursor(cursor, query, limit, database):
    try:
        if not re.fullmatch(r"[A-Za-z0-9_=-]{1,2048}", cursor):
            raise ValueError
        owner, fingerprint, native = json.loads(urlsafe_b64decode(cursor))
        if (owner not in _DATABASES or (database is not None and owner != database)
                or fingerprint != search_key(owner, query, limit, None)
                or not isinstance(native, str) or not native):
            raise ValueError
        return owner, native
    except (ValueError, TypeError, UnicodeError) as error:
        raise LookupFailure("invalid_query", "Use the returned cursor with the same database, query and limit.") from error


class LiteratureSearch:
    """Provider availability for one run. Successful pages can be supplied by an archive."""

    def __init__(self, audit=None):
        self.audit = audit if audit is not None else lambda event: None
        self.cooldowns = {}
        self.available = set()

    def availability(self, selected):
        now = monotonic()
        return {key: (dict(status="cooldown", reason=failure.status,
                           retry_in_seconds=max(1, int(until - now + 0.999)))
                      if (until := self.cooldowns.get(key, (0, None))[0]) > now
                      and (failure := self.cooldowns[key][1]) is not None
                      else dict(status="available" if key in self.available else "unknown"))
                for key in DEFAULT_ORDER if key != selected}

    def search(self, query, limit=10, cursor=None, *, database=None, cached=None):
        native = None
        requested = database
        requests, attempts = [], []
        deadline = monotonic() + SEARCH_SECONDS
        lookup_id = uuid4().hex

        def audit(event):
            self.audit({**event, "lookup_id": lookup_id})

        def finish(page):
            page = {**page, "requested_query": query, "requested_database": requested,
                    "cursor": cursor, "limit": limit, "requests": requests, "request_count": len(requests),
                    "database_attempts": attempts, "alternatives": self.availability(page.get("database_id")),
                    "lookup_id": lookup_id}
            audit(dict(event="search_result", time=datetime.now(timezone.utc).isoformat(), **{key: page[key] for key in (
                "status", "requested_query", "requested_database", "query", "database_id", "limit", "cursor",
                "request_count", "database_attempts", "cache_hit", "hit_count", "returned_count", "duplicate_count",
            )}))
            return page

        def failed(key, error, diagnostics=None):
            return dict(status=error.status, database=DATABASE_NAMES.get(key), database_id=key, query=query,
                        diagnostics={**(diagnostics or {}), "http_status": error.http_status,
                                     "message": str(error), "retryable": error.retryable},
                        records=[], hit_count=None, next_cursor=None, cache_hit=False,
                        returned_count=0, duplicate_count=0)

        try:
            if not isinstance(query, str) or not query.strip() or type(limit) is not int or not 1 <= limit <= 25:
                raise LookupFailure("invalid_query", "Expected a nonblank query and limit in 1..25.")
            if database is not None and database not in _DATABASES:
                raise LookupFailure("invalid_query", "Unknown literature database.")
            if cursor is not None:
                database, native = _decode_cursor(cursor, query, limit, database)
        except LookupFailure as error:
            return finish(failed(database, error))

        candidates = (database,) if database else DEFAULT_ORDER
        cached_pages = {}
        for key in candidates:
            cache_key = search_key(key, query, limit, native)
            if cached is not None and (page := cached(cache_key)) is not None:
                if database or key == DEFAULT_ORDER[0] or page["requested_database"] is None:
                    attempts.append(dict(database=key, status=page["status"], cache_hit=True))
                    return finish({**page, "cache_hit": True})
                cached_pages[key] = page
        page = failed(candidates[0], LookupFailure("connection_error", "Literature request time budget exhausted.",
                                                  retryable=True))
        for key in candidates:
            cache_key = search_key(key, query, limit, native)
            if key in cached_pages:
                page = cached_pages[key]
                attempts.append(dict(database=key, status=page["status"], cache_hit=True))
                return finish({**page, "cache_hit": True})
            until, error = self.cooldowns.get(key, (0, None))
            if until > monotonic():
                attempts.append(dict(database=key, status=error.status, skipped="cooldown"))
                page = failed(key, error)
                page["diagnostics"]["cooldown_remaining_seconds"] = max(1, int(until - monotonic() + 0.999))
                continue
            if monotonic() >= deadline:
                attempts.append(dict(database=key, skipped="time_budget"))
                break

            request = ProviderRequest(key, deadline, audit)
            try:
                records, total, next_cursor = _DATABASES[key][1](query, limit, native, request)
                filtered = [record for record in records
                            if not record["journal"].strip().casefold().startswith("frontiers")
                            and not EXCLUDED_TITLES.search(record["title"] or "")]
                papers = _deduplicate(filtered)
            except LookupFailure as exc:
                error = exc
            except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
                error = LookupFailure("parse_error", f"Unexpected provider response structure ({type(exc).__name__}).")
            else:
                error = None
            requests.extend(request.requests)
            http_status = request.requests[-1]["http_status"] if request.requests else None
            if error:
                if error.http_status is None:
                    error.http_status = http_status
                attempts.append(dict(database=key, status=error.status, http_status=error.http_status))
                page = failed(key, error, request.diagnostics)
                if page["status"] not in UNAVAILABLE:
                    return finish(page)
                self.available.discard(key)
                self.cooldowns[key] = (monotonic() + max(COOLDOWN_SECONDS, error.retry_after or 0), error)
                continue

            self.available.add(key)
            self.cooldowns.pop(key, None)
            status = "success" if total else "no_results"
            attempts.append(dict(database=key, status=status, http_status=http_status))
            return finish(dict(status=status, database=DATABASE_NAMES[key], database_id=key, query=query,
                               retrieved=datetime.now(timezone.utc).isoformat(), cache_key=cache_key,
                               records=papers, next_cursor=_page_token(key, query, limit, next_cursor),
                               hit_count=total, returned_count=len(papers), duplicate_count=len(filtered)-len(papers),
                               filtered_count=len(records)-len(filtered), cache_hit=False,
                               diagnostics=dict(request.diagnostics, http_status=http_status, retryable=False),
                               filter="Excluded journals starting with Frontiers and conference or abstract supplements "
                                      "from retrieved page"))
        return finish(page)


def search_literature(query: str, limit: int = 10, cursor: str | None = None, *, database: str | None = None):
    return LiteratureSearch().search(query, limit, cursor, database=database)
