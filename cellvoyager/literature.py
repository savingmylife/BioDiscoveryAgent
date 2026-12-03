"""Retrieve bibliographic records from Europe PMC for one candidate query."""
from datetime import datetime, timezone
import json
import re
from urllib.parse import urlencode
from urllib.request import urlopen


def search_literature(query:str, limit:int=10, cursor:str="*"):
    if not query.strip() or not 1 <= limit <= 25:
        raise ValueError("Expected a query and limit in 1..25")
    query = re.sub(r'(\w+|"[^"]+")\[Title/Abstract\]', r"TITLE_ABS:\1",query,flags=re.I)
    params = urlencode({"query": query, "format": "json", "resultType": "core", "pageSize": limit,"cursorMark":cursor})
    endpoint = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?"
    with urlopen(endpoint + params, timeout=50) as response:
        payload = json.load(response)
    records = []
    for item in payload["resultList"]["result"]:
        journal = item.get("journalInfo", {}).get("journal", {}).get("title", "")
        if journal.casefold().startswith("frontiers") or re.search(r"conference abstracts|meeting abstracts|abstracts of the|abstract supplement",item["title"],re.I):
            continue
        records.append(dict(id=item["id"], source=item["source"], title=item["title"],
                            year=item.get("pubYear"), journal=journal, pmid=item.get("pmid"),
                            doi=item.get("doi"), abstract=item.get("abstractText"),
                            url=f"https://europepmc.org/article/{item['source']}/{item['id']}"))
    return dict(database="Europe PMC", query=query, retrieved=datetime.now(timezone.utc).isoformat(),
                records=records,next_cursor=payload.get("nextCursorMark"), hit_count=int(payload["hitCount"]),
                filter="Excluded journals starting with Frontiers from retrieved page")
