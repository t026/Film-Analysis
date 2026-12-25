"""Download versioned bulk data once, resuming interrupted transfers."""
import hashlib
from pathlib import Path

import requests

from film_lists import RAW

YEARS = {
    2020: "f933df4a45d1d480d5edac290095bf9339f2d583",
    2021: "6f2f9a8541054459c5623bb540cd6020f98839b4",
    2022: "0ff62414ce0d0968ec5972a752a89a4655f801ca",
    2023: "81b8f6a051f31cfc9244d967f1035e47e7d98ded",
}
HUMANS = RAW / "WikiSnap_2025_WD_Humans.parquet"
HUMANS_URL = f"https://zenodo.org/api/records/18816677/files/{HUMANS.name}/content"


def download(path: Path, url, size, checksum, algorithm="sha256"):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".parquet.partial")
    file = path if path.exists() else temporary
    offset = file.stat().st_size if file.exists() else 0
    if file == temporary and offset < size:
        headers = {"Range": f"bytes={offset}-"} if offset else {}
        with requests.get(url, stream=True, headers=headers, timeout=(15, 90)) as response:
            response.raise_for_status()
            mode = "ab" if response.status_code == 206 else "wb"
            with temporary.open(mode) as handle:
                for block in response.iter_content(1024 * 512):
                    handle.write(block)
    with file.open("rb") as handle:
        actual = hashlib.file_digest(handle, algorithm).hexdigest()
    if file.stat().st_size != size or actual != checksum:
        raise ValueError(f"File size or digest mismatch for {file}. Check the raw download.")
    if file == temporary:
        file.replace(path)
    print(f"Verified {path.name}", flush=True)


def fetch_year(year):
    revision = YEARS[year]
    dataset = f"Cyro1/enwiki_pageviews_{year}_m"
    response = requests.get(f"https://huggingface.co/api/datasets/{dataset}/tree/{revision}/data", timeout=30)
    response.raise_for_status()
    files = response.json()
    if len(files) != 2:
        raise ValueError(f"Unexpected pageview archive layout for {year}")
    for entry in files:
        part = entry["path"].split("/")[-1].split("-")[0]
        if part not in ("train", "test"):
            raise ValueError(f"Unexpected file {entry['path']}")
        url = f"https://huggingface.co/datasets/{dataset}/resolve/{revision}/{entry['path']}"
        path = RAW / "annual" / f"{year}-{part}.parquet"
        download(path, url, entry["size"], entry["lfs"]["oid"])


def fetch_humans():
    download(HUMANS, HUMANS_URL, 296849128, "e3486fedc5f5869ce9477db0fcdbd96c", "md5")


if __name__ == "__main__":
    fetch_humans()
    for year in YEARS:
        fetch_year(year)
