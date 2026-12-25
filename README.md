# Cast star power data

This project aims to develop a method to measure a film's 'star power', given it's cast and crew. Using this star power and other metadata, we will then predict box office gross .


The pilot covers films listed on English Wikipedia’s annual American film calendars for 2016–2025. The lists include streaming releases, TV films, documentaries and theatrical releases. Release dates and cast order reflect those listings. Confirm theatrical opening dates and billing before using them in a box-office study.

## Working with the data

The clean files in `data/processed/` use UTF-8. Start with `credits.csv` and join `films.csv` on `film_id` or `actors.csv` on `actor_id`. A blank represents missing information. Keep IDs as strings. The pipeline also keeps the historical row for an unknown performer, so dropping unmatched credits changes the observed cast composition.

| File | One row represents | Details |
| --- | --- | --- |
| films.csv | A dated film | ID derived from its article title or the release date and title. Includes source revision, credited companies and cast coverage. |
| actors.csv | A linked person | Wikidata QID, cleaned display name, English Wikipedia page ID and canonical title. Names can repeat. |
| credits.csv | A listed performer in a film | Original display credit, order starting at 1, identity status, prior listed appearances and prior-year readership. |
| actor_attention.csv | A performer and calendar year with a recorded value | Average monthly views of the English Wikipedia article during that year. |
| quality.json | The build | Source and exclusion counts, match outcomes and coverage by release year. |

`prior_listed_films` counts earlier dates in this collection starting in 2016. `prior_top3_films` counts earlier appearances among the first three names. Zero means no earlier matching record here. The first years have limited history. A person’s roles in other countries, TV series and films missing from the source may affect their fame.

For each film the collector uses the **previous full calendar year** for readership. For example, a July 2023 film uses the January–December 2022 average. The four available years support 2021–2024 releases. Use the prejoined column in `credits.csv` for historical analysis. Wikipedia traffic measures global attention in English and can rise after publicity or a news event. Audience recognition and ticket-buying intent require separate labels.

## Exploratory analysis

[Read the results](analysis/cast_attention.html) or [open the executed notebook](analysis/cast_attention.ipynb). The analysis checks cast coverage, compares the first three listed performers, tests how cast rankings change under two aggregation rules and examines readership against prior film appearances. Its percentiles describe the available sample.

The missing-data section hides known values for 2024 releases and compares four ways to estimate readership using earlier releases. It also checks how much the cast rankings move when one of the first three names lacks a value. Estimates stay in the notebook. The processed files retain the original gaps.

With the cleaned files in place, run these commands from the project root to refresh the notebook and its offline HTML export.

```sh
.venv/bin/python -m pip install -r requirements-eda.txt
.venv/bin/python -m nbconvert --to notebook --execute --inplace analysis/cast_attention.ipynb
.venv/bin/python -m nbconvert --to html --no-input --template classic --template-file analysis/reader.html.j2 analysis/cast_attention.ipynb
```

## Rebuild

Python 3.12 was used for the first build. Run from the project root.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python collect.py
.venv/bin/python clean.py
```

With the raw cache in place, only the last command is needed for an offline rebuild. Collection uses approximately 1.35 GB for the initial downloads and resumes from cached batches. Set `CAST_RESEARCH_AGENT` to an identifying User-Agent with contact information for repeated Wikimedia collection. The pinned lists and archives reproduce the source periods. Fresh MediaWiki lookups can change as pages move. Retain `data/raw/` to repeat the original joins exactly.

## Sources and cleaning decisions

- [Wikipedia contributors, annual film lists](https://en.wikipedia.org/wiki/Lists_of_American_films) under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The source revisions in `film_lists.py` can be opened at `https://en.wikipedia.org/w/index.php?oldid=REVISION`. Parsing separates crew roles from cast, fills grouped calendar dates, normalizes whitespace and Unicode, and preserves text credits without links. An exact credit can reuse a link within the same film’s crew cell.
- [MediaWiki page properties](https://www.mediawiki.org/wiki/API:Pageprops) provide page IDs and Wikidata links. [WikiSnap25](https://doi.org/10.5281/zenodo.18816677) supplies the June 2025 human-entity snapshot. A redirect to a group or film cannot identify one performer. A newer biography can also fall outside the snapshot. The process flags questionable namesakes and keeps unresolved credits for review. It uses canonical article names to avoid unreliable snapshot labels. The three corrected links concern [Daniel Flaherty](https://en.wikipedia.org/wiki/Daniel_Flaherty), [Jackie Sandler](https://en.wikipedia.org/wiki/Jackie_Sandler) and [Thomas Mann](https://www.imdb.com/title/tt10665338/characters/nm3287038/).
- Cyro1’s English Wikipedia archives for [2020](https://huggingface.co/datasets/Cyro1/enwiki_pageviews_2020_m), [2021](https://huggingface.co/datasets/Cyro1/enwiki_pageviews_2021_m), [2022](https://huggingface.co/datasets/Cyro1/enwiki_pageviews_2022_m) and [2023](https://huggingface.co/datasets/Cyro1/enwiki_pageviews_2023_m) use a September 2019 article list. Newer performers are especially likely to lack coverage. Both archive partitions are joined by numeric page ID. Null values stay missing.
- Repeat listings were reconciled against US release information for [Sponge on the Run](https://www.paramount.com/movies/the-spongebob-movie-sponge-on-the-run), [We Strangers](https://www.fandango.com/we-strangers-2025-241878/movie-overview), [Lost on a Mountain in Maine](https://www.lostonamountaininmainemovie.com/) and [Stolen Girl](https://www.rottentomatoes.com/m/stolen_girl). The retained row supplies the cast order. Films without a listed cast and repeated credits within the same film are excluded.
