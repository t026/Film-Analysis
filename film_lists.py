"""Parse the release calendars, preserving listed order, links and unlinked names."""
import calendar
import gzip
import re
import unicodedata
from datetime import date
from pathlib import Path
from urllib.parse import unquote, urlparse

from bs4 import BeautifulSoup, SoupStrainer

DATA = Path(__file__).resolve().parent / "data"
RAW = DATA / "raw"
REVISIONS = {
    2016: 1392188896, 2017: 1392188993, 2018: 1392189069, 2019: 1392189136,
    2020: 1392189193, 2021: 1392189271, 2022: 1392189321, 2023: 1392189370,
    2024: 1392189449, 2025: 1392189513,
}
MONTHS = {name.upper(): i for i, name in enumerate(calendar.month_name) if i}
CREW = re.compile(r"\([^()]*(?:director|ditector|screenplay|writer|story|producer)[^()]*\)", re.I)


def clean_text(value):
    return " ".join(unicodedata.normalize("NFC", value).split())


def article(link):
    if not link or "new" in link.get("class", []):
        return None
    url = urlparse(link.get("href", ""))
    if url.netloc not in ("", "en.wikipedia.org"):
        return None
    if not url.path.startswith(("/wiki/", "./")):
        return None
    name = url.path.removeprefix("/wiki/").removeprefix("./")
    return clean_text(unquote(name).replace("_", " ")) or None


def performers(cell):
    # Preserve commas and suffixes within linked names when splitting the list.
    links = {}
    for index, link in enumerate(cell.find_all("a")):
        label = clean_text(link.get_text())
        key = f"@{index}@"
        links[key] = (label, article(link))
        link.replace_with(key)

    text = clean_text(cell.get_text())
    roles = list(CREW.finditer(text))
    if not roles:
        raise ValueError(f"Unrecognized crew format: {text}")
    # Actor-directors are often linked only on the first mention in the same cell.
    crew_pages = {links[key][0]: links[key][1] for key in re.findall(r"@\d+@", text[:roles[-1].end()])}
    cast = text[roles[-1].end():].lstrip(" ,;:")
    cast = cast.replace("(narrator)", "").replace("@ and @", "@, @")
    for item in re.split(r"[,;](?!\s*(?:Jr|Sr|III|II)\b)", cast):
        item = item.strip(" <")
        if not item:
            continue
        keys = re.findall(r"@\d+@", item)
        for key in keys:
            item = item.replace(key, links[key][0])
        page = links[keys[0]][1] if len(keys) == 1 else crew_pages.get(item)
        # The 2023 Bat Mitzvah listing links both spouses to Adam's page.
        if item == "Jackie Sandler" and page == "Adam Sandler":
            page = "Jackie Sandler"
        if item == "Danny Flaherty" and page == "Danny Flaherty":
            page = "Daniel Flaherty"  # The original link is to a 19th-century footballer.
        if item == "Thomas Mann" and page == "Thomas Mann":
            page = "Thomas Mann (actor)"  # Halloween Kills links to the novelist.
        yield clean_text(item), page


def read_films():
    for year, expected_revision in REVISIONS.items():
        html = gzip.decompress((RAW / "films" / f"{year}.html.gz").read_bytes()).decode()
        revision = re.search(r'"wgRevisionId":(\d+)', html).group(1)
        if int(revision) != expected_revision:
            raise ValueError(f"Expected revision {expected_revision} for {year}, received {revision}")
        table_filter = SoupStrainer("table", class_=re.compile("wikitable"))
        soup = BeautifulSoup(html, "html.parser", parse_only=table_filter)
        months_seen = set()
        for table in soup.find_all("table"):
            headers = table.tr.get_text(" ", strip=True)
            if "Opening" not in headers or "Cast and crew" not in headers:
                continue
            month = day = None
            for row in table.find_all("tr")[1:]:
                cells = row.find_all(["td", "th"], recursive=False)
                if not cells or any(int(c.get("colspan", 1)) > 1 for c in cells):
                    continue
                for note in row.select("sup"):
                    note.decompose()
                # The month and day are omitted in subsequent rows of the same group.
                index = next(i for i, cell in enumerate(cells) if cell.find("i"))
                for cell in cells[:index]:
                    value = cell.get_text(strip=True)
                    if value in MONTHS:
                        month = MONTHS[value]
                        months_seen.add(month)
                        day = None
                    else:
                        day = int(value)
                opening = date(year, month, day)
                title, company, crew = cells[index:index + 3]
                yield {
                    "release_date": opening.isoformat(),
                    "title": clean_text(title.get_text()),
                    "film_article": article(title.find("a")),
                    "companies": clean_text(company.get_text()),
                    "source_revision": revision,
                    "cast": list(performers(crew)),
                }
        if months_seen != set(range(1, 13)):
            raise ValueError(f"Incomplete release calendar for {year}: {months_seen}")
