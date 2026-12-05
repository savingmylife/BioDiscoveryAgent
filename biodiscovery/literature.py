"""On-demand bibliographic search adapters with a shared record and paging format."""
from datetime import datetime, timezone
import json
import re
from urllib.parse import urlencode
from urllib.request import urlopen
from xml.etree import ElementTree


EXCLUDED_TITLES = re.compile(r"conference abstracts|meeting abstracts|abstracts of the|abstract supplement", re.I)
PUBMED = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"


def _fetch(endpoint, params, parse=json.load):
    with urlopen(endpoint + "?" + urlencode(params), timeout=50) as response:
        return parse(response)


def _record(database, source, article_id, title, year, journal, pmid, doi, abstract, url):
    return dict(id=article_id, source=source, title=title, year=str(year) if year else None,
                journal=journal or "", pmid=str(pmid).strip() if pmid else None,
                doi=doi.strip() if doi else None, abstract=abstract, url=url,
                provenance=[dict(database=DATABASE_NAMES[database], source=source, id=article_id, url=url)])


def _europe_pmc(query, limit, cursor):
    query = re.sub(r'(\w+|"[^"]+")\[Title/Abstract\]', r"TITLE_ABS:\1", query, flags=re.I)
    mark = cursor or "*"
    payload = _fetch("https://www.ebi.ac.uk/europepmc/webservices/rest/search", {
        "query": query, "format": "json", "resultType": "core", "pageSize": limit, "cursorMark": mark,
    })
    items = payload["resultList"]["result"]
    records = [
        _record("europe_pmc", item["source"], item["id"], item["title"], item.get("pubYear"),
                item.get("journalInfo", {}).get("journal", {}).get("title"), item.get("pmid"),
                item.get("doi"), item.get("abstractText"), f"https://europepmc.org/article/{item['source']}/{item['id']}")
        for item in items
    ]
    next_cursor = payload.get("nextCursorMark")
    return query, records, int(payload["hitCount"]), next_cursor if items and next_cursor != mark else None


def _offset(cursor, ceiling):
    if cursor is None:
        return 0
    if not re.fullmatch(r"[0-9]{1,5}", cursor) or int(cursor) >= ceiling:
        raise ValueError("Use the next_cursor returned by this database.")
    return int(cursor)


def _pubmed(query, limit, cursor):
    offset = _offset(cursor, 10000)
    payload = _fetch(PUBMED + "esearch.fcgi", {
        "db": "pubmed", "term": query, "retmode": "json", "retstart": offset, "retmax": min(limit, 10000 - offset),
    })["esearchresult"]
    ids, total = payload["idlist"], int(payload["count"])
    if not ids:
        return query, [], total, None
    try:
        root = _fetch(PUBMED + "efetch.fcgi", {"db": "pubmed", "id": ",".join(ids), "retmode": "xml"},
                      lambda stream: ElementTree.parse(stream).getroot())
    except ElementTree.ParseError as error:
        raise ValueError("Invalid PubMed XML response") from error
    if root.tag != "PubmedArticleSet":
        raise ValueError("PubMed did not return an article set")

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
        doi = entry.findtext(".//ArticleId[@IdType='doi']") or article.findtext("ELocationID[@EIdType='doi']")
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
        )
    next_offset = offset + len(ids)
    return query, [records[key] for key in ids if key in records], total, (
        str(next_offset) if next_offset < min(total, 10000) else None
    )


def _semantic_scholar(query, limit, cursor):
    offset = _offset(cursor, 1000)
    payload = _fetch("https://api.semanticscholar.org/graph/v1/paper/search", {
        "query": query, "offset": offset, "limit": min(limit, 1000 - offset),
        "fields": "title,year,journal,venue,externalIds,abstract,url",
    })
    records = []
    for item in payload.get("data", []):
        article_id = item["paperId"]
        ids = item.get("externalIds") or {}
        records.append(_record(
            "semantic_scholar", "S2", article_id, item["title"], item.get("year"),
            (item.get("journal") or {}).get("name") or item.get("venue"), ids.get("PubMed"), ids.get("DOI"),
            item.get("abstract"), item.get("url") or f"https://www.semanticscholar.org/paper/{article_id}",
        ))
    next_offset = payload.get("next")
    return query, records, int(payload["total"]), str(next_offset) if offset < (next_offset or 0) < 1000 else None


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


def _deduplicate(records):
    # A record carrying both identifiers can connect previously disjoint matches.
    groups = []
    for record in records:
        keys = set(publication_keys(record))
        matches = [group for group in groups if group[0] & keys]
        if not matches:
            groups.append((keys, record))
            continue
        known, first = matches[0]
        known.update(keys)
        for other_keys, other in [*matches[1:], (keys, record)]:
            known.update(other_keys)
            for field in ("title", "year", "journal", "pmid", "doi", "abstract"):
                if not first[field]:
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


def search_literature(query: str, limit: int = 10, cursor: str | None = None, *, database: str = "europe_pmc"):
    if not query.strip() or not 1 <= limit <= 25:
        raise ValueError("Expected a query and limit in 1..25")
    if database not in _DATABASES:
        raise ValueError("Unknown literature database")
    name, adapter = _DATABASES[database]
    submitted, records, total, next_cursor = adapter(query, limit, cursor)
    filtered = [record for record in records
                if not record["journal"].strip().casefold().startswith("frontiers")
                and not EXCLUDED_TITLES.search(record["title"] or "")]
    return dict(database=name, database_id=database, query=submitted, requested_query=query,
                retrieved=datetime.now(timezone.utc).isoformat(), records=_deduplicate(filtered),
                cursor=cursor, next_cursor=next_cursor, hit_count=total,
                filter="Excluded journals starting with Frontiers and conference or abstract supplements from retrieved page")
