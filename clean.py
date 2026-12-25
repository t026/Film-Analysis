"""Build normalized, time-aware film, actor, cast and attention data from cached sources."""
import csv
import hashlib
import json
import re
import tempfile
from collections import Counter, defaultdict
from itertools import groupby
from operator import itemgetter
from pathlib import Path

import duckdb

from archives import HUMANS, YEARS as TRAFFIC_YEARS
from collect import cached_pages
from film_lists import DATA, RAW, read_films

OUTPUT = DATA / "processed"

# The linked biographies are namesakes. Retain the credits for later review.
QUESTIONABLE_LINKS = {
    "Q55622965",  # Michael Crider, politician
    "Q4859100",   # Barbara Linton, politician
    "Q6833185",   # Michael O'Neal, politician
    "Q6791106",   # Matthew R. Sutherland, politician
    "Q13607931",  # Max Koch, botanist
    "Q6113945",   # Jack McCafferty, coach operator
    "Q3850504",   # Mary Shaw, stage actress who died in 1929
    "Q7613485",   # Steve O'Connell, politician
}

# Keep the US release listing when the same film appears on two dates.
# The later listings for the last two films omit the link to the film article.
DUPLICATES = {
    ("The SpongeBob Movie: Sponge on the Run (Canadian theatrical release)", "2020-08-14"):
        ("The SpongeBob Movie: Sponge on the Run", "2021-03-04"),
    ("We Strangers", "2024-01-09"): ("We Strangers", "2025-08-22"),
    ("Lost on a Mountain in Maine", "2024-07-14"): ("Lost on a Mountain in Maine", "2024-11-01"),
    ("Stolen Girl", "2025-09-25"): ("Stolen Girl", "2025-09-26"),
}


def unique_films(movies, counts):
    by_date = {(m["title"], m["release_date"]): m for m in movies}
    if len(by_date) != len(movies):
        raise ValueError("Duplicate title and release date in film lists")
    for old, new in DUPLICATES.items():
        if old in by_date and new in by_date:
            earlier = by_date.pop(old)
            later = by_date[new]
            later["film_article"] = later["film_article"] or earlier["film_article"]
            counts["repeat_releases_removed"] += 1
    for film in by_date.values():
        if not film["cast"]:
            counts["no_listed_cast_removed"] += 1
            continue
        key = film["film_article"] or f"{film['release_date']}|{film['title']}"
        film["film_id"] = "film_" + hashlib.sha256(key.encode()).hexdigest()[:16]
        yield film


def checked_people(db, films):
    links = {page for film in films for _, page in film["cast"] if page}
    pages = cached_pages()
    missing = links - pages.keys()
    if missing:
        raise ValueError(f"{len(missing)} unchecked links. Finish collect.py before building.")
    # A link to a cast member may redirect to a movie, band or character list.
    ids = sorted({pages[page][0] for page in links if pages[page]})
    people = db.execute("""
        SELECT wikidata_qid, wikidata_begin_year
        FROM read_parquet(?)
        WHERE wikidata_qid IN (SELECT unnest(?))
    """, [str(HUMANS), ids]).fetchall()
    return pages, dict(people)


def resolve_credit(page, release_year, pages, humans):
    if not page:
        return None, "no_link"
    if not pages[page]:
        return None, "unresolved_page"
    qid, page_id, title = pages[page]
    if (page, title) in {("Ryan Schafer", "Ian Tripp"), ("Georgia Buchanan", "Call Me Loop")}:
        return None, "check_redirect"
    if qid in QUESTIONABLE_LINKS:
        return None, "check_namesake"
    if qid not in humans:
        return None, "outside_human_snapshot"
    born = humans[qid]
    if born is not None and born > release_year:
        return None, "check_birth_year"
    # The snapshot contains some missing or incorrect labels. Keep the canonical
    # article name for display and the original name on each individual credit.
    return {
        "actor_id": qid, "name": re.sub(r" \([^()]*\)$", "", title),
        "wikipedia_page_id": page_id, "wikipedia_title": title,
    }, "matched"


def clean_cast(films, pages, humans, counts):
    actors = {}
    credits = []
    for film in films:
        seen = {}
        cast = film.pop("cast")
        film["cast_size"] = 0
        film["identified_count"] = 0
        for name, page in cast:
            if not name:
                raise ValueError(f"Missing cast name in {film['title']}")
            person, status = resolve_credit(page, int(film["release_date"][:4]), pages, humans)
            actor_id = person["actor_id"] if person else None
            if person:
                actors[actor_id] = person
            key = actor_id or (name.casefold(), page)
            if key in seen:
                if seen[key] != name.casefold():
                    raise ValueError(f"Two distinct names link to {key} in {film['title']}")
                counts["repeat_credits_removed"] += 1
                continue
            seen[key] = name.casefold()
            film["cast_size"] += 1
            film["identified_count"] += int(bool(actor_id))
            credits.append({
                "film_id": film["film_id"], "release_date": film["release_date"],
                "listed_order": film["cast_size"], "credited_name": name,
                "linked_article": page, "actor_id": actor_id, "match_status": status,
            })
    return actors, credits


def read_attention(db, actors):
    # Use page IDs to survive title changes, and combine both disjoint source partitions.
    page_to_actor = {a["wikipedia_page_id"]: qid for qid, a in actors.items()}
    if len(page_to_actor) != len(actors):
        raise ValueError("Multiple actors share a Wikipedia page ID")
    attention = {}
    for year in TRAFFIC_YEARS:
        files = [str(RAW / "annual" / f"{year}-{part}.parquet") for part in ("train", "test")]
        rows = db.execute("""
            SELECT CAST(wikipedia_id AS BIGINT), popularity_avg
            FROM read_parquet(?)
            WHERE wikipedia_id IN (SELECT unnest(?)) AND popularity_avg IS NOT NULL
        """, [files, [str(k) for k in page_to_actor]]).fetchall()
        for page_id, views in rows:
            key = page_to_actor[page_id], year
            if key in attention or not 0 <= views < float("inf"):
                raise ValueError(f"Duplicate or invalid attention row for {key}")
            attention[key] = views
    return attention


def add_history(credits, attention):
    # Update only after the whole date, so same-day releases cannot count one another.
    appearances = Counter()
    top_three = Counter()
    for day, rows in groupby(credits, key=itemgetter("release_date")):
        prior_year = int(day[:4]) - 1
        group = list(rows)
        for row in group:
            actor = row["actor_id"]
            views = attention.get((actor, prior_year))
            row["prior_listed_films"] = appearances[actor] if actor else None
            row["prior_top3_films"] = top_three[actor] if actor else None
            row["attention_year"] = prior_year if views is not None else None
            row["prior_year_avg_monthly_views"] = views
        for row in group:
            actor = row["actor_id"]
            if actor:
                appearances[actor] += 1
                top_three[actor] += int(row["listed_order"] <= 3)


def validate(films, actors, credits, attention):
    by_film = {f["film_id"]: f for f in films}
    if len(by_film) != len(films):
        raise ValueError("Film ID collision or repeated article")
    if not actors or not attention:
        raise ValueError("Empty actor or readership data")
    orders = defaultdict(list)
    seen = set()
    for row in credits:
        film_id, actor = row["film_id"], row["actor_id"]
        film = by_film[film_id]
        orders[film_id].append(row["listed_order"])
        if actor:
            if actor not in actors or (film_id, actor) in seen:
                raise ValueError(f"Invalid or repeated actor {actor} in {film_id}")
            seen.add((film_id, actor))
        elif row["prior_listed_films"] is not None or row["attention_year"] is not None:
            raise ValueError("An unidentified credit received another performer's history")
        year = row["attention_year"]
        if year is not None:
            if year != int(film["release_date"][:4]) - 1:
                raise ValueError(f"Invalid attention period for {film_id}")
            if attention[actor, year] != row["prior_year_avg_monthly_views"]:
                raise ValueError(f"Mismatched views for {actor} in {film_id}")
    for film in films:
        if orders[film["film_id"]] != list(range(1, film["cast_size"] + 1)):
            raise ValueError(f"Invalid cast order in {film['title']}")


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    raw = list(read_films())
    counts = Counter(source_listings=len(raw))
    films = sorted(unique_films(raw, counts), key=itemgetter("release_date", "title"))
    with duckdb.connect() as db:
        pages, humans = checked_people(db, films)
        actors, credits = clean_cast(films, pages, humans, counts)
        attention = read_attention(db, actors)
    add_history(credits, attention)
    validate(films, actors, credits, attention)
    yearly = defaultdict(Counter)
    with_views = Counter(row["film_id"] for row in credits if row["attention_year"] is not None)
    for film in films:
        stats = yearly[film["release_date"][:4]]
        stats["films"] += 1
        stats["all_cast_identified"] += int(film["identified_count"] == film["cast_size"])
        observed = with_views[film["film_id"]]
        stats["films_with_any_views"] += int(observed > 0)
        stats["films_with_full_views"] += int(observed == film["cast_size"])
    for row in credits:
        stats = yearly[row["release_date"][:4]]
        stats["credits"] += 1
        stats["identified"] += int(bool(row["actor_id"]))
        stats["with_prior_year_views"] += int(row["attention_year"] is not None)
    counts.update(films=len(films), actors=len(actors), credits=len(credits),
                  attention_actor_years=len(attention), actors_with_views=len({a for a, _ in attention}))
    summary = {
        "counts": dict(counts),
        "credit_match_status": dict(Counter(row["match_status"] for row in credits)),
        "release_years": dict(yearly),
    }
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUTPUT) as directory:
        staging = Path(directory)
        write_csv(staging / "films.csv", films)
        write_csv(staging / "actors.csv", sorted(actors.values(), key=itemgetter("actor_id")))
        write_csv(staging / "credits.csv", credits)
        write_csv(staging / "actor_attention.csv", [
            {"actor_id": actor, "year": year, "avg_monthly_views": views}
            for (actor, year), views in sorted(attention.items())
        ])
        (staging / "quality.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        for file in staging.iterdir():
            file.replace(OUTPUT / file.name)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
