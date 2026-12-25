"""Cache annual lists, performer identities and versioned research archives."""
import gzip
import hashlib
import json
import os
import time

import requests

from archives import YEARS as TRAFFIC_YEARS, fetch_humans, fetch_year
from film_lists import RAW, REVISIONS, read_films

WIKI = "https://en.wikipedia.org"


class Collector:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = os.getenv(
            "CAST_RESEARCH_AGENT", "CastFameResearch/0.1 (personal project, American film casts) python-requests"
        )
        self.next_request = 0

    def fetch(self, path, url, *, params=None):
        if path.exists():
            return gzip.decompress(path.read_bytes())
        path.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(5):
            time.sleep(max(0, self.next_request - time.monotonic()))
            self.next_request = time.monotonic() + 0.35
            try:
                response = self.session.get(url, params=params, timeout=(10, 40))
                response.raise_for_status()
                body = response.content
                if url.endswith("/api.php"):
                    obj = response.json()
                    if "error" in obj or "query" not in obj:
                        raise ValueError(f"Invalid API response: {body[:200]}")
                elif b"Cast and crew" not in body:
                    raise ValueError(f"Missing film list at {url}")
                break
            except requests.RequestException as error:
                status = error.response.status_code if error.response is not None else 0
                if attempt == 4 or (400 <= status < 500 and status != 429):
                    raise
                pause = error.response.headers.get("Retry-After", "") if error.response is not None else ""
                delay = int(pause) if pause.isdigit() else (60 if status == 429 else 0)
                time.sleep(max(2**attempt, delay))

        temp = path.with_suffix(f".{os.getpid()}.partial")
        temp.write_bytes(gzip.compress(body, mtime=0))
        temp.replace(path)
        return body


def identity_batches(articles):
    titles = sorted(set(articles))
    for start in range(0, len(titles), 50):
        batch = titles[start:start + 50]
        digest = hashlib.sha256("|".join(batch).encode()).hexdigest()[:20]
        yield RAW / "people" / f"{digest}.json.gz", batch


def cached_pages():
    """Keep missing/ambiguous titles as explicit misses and reuse completed batches."""
    result = {}
    for path in sorted((RAW / "people").glob("*.json.gz")):
        query = json.loads(gzip.decompress(path.read_bytes()))["query"]
        redirects = {item["from"]: item["to"] for key in ("normalized", "redirects")
                     for item in query.get(key, [])}
        pages = {p["title"]: p for p in query["pages"].values()}
        for title in pages.keys() | redirects.keys():
            current = title
            visited = set()
            while current in redirects and current not in visited:
                visited.add(current)
                current = redirects[current]
            page = pages.get(current, {})
            props = page.get("pageprops", {})
            person = None
            if page.get("ns") == 0 and "disambiguation" not in props and "wikibase_item" in props:
                person = (props["wikibase_item"], page["pageid"], current)
            if title in result and result[title] != person:
                raise ValueError(f"Conflicting identities for {title} in {path}")
            result[title] = person
    return result


def main():
    client = Collector()
    for year, revision in REVISIONS.items():
        client.fetch(RAW / "films" / f"{year}.html.gz", WIKI + "/w/index.php",
                     params={"title": f"List_of_American_films_of_{year}", "oldid": revision})

    articles = {page for movie in read_films() for _, page in movie["cast"] if page}
    missing = articles - cached_pages().keys()
    for number, (path, batch) in enumerate(identity_batches(missing), 1):
        client.fetch(path, WIKI + "/w/api.php", params={
            "action": "query", "format": "json", "prop": "pageprops",
            "ppprop": "wikibase_item|disambiguation", "redirects": 1, "titles": "|".join(batch),
        })
        print(f"Checked {min(number * 50, len(missing))}/{len(missing)} new links", flush=True)
    fetch_humans()
    for year in TRAFFIC_YEARS:
        fetch_year(year)


if __name__ == "__main__":
    main()
