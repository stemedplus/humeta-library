#!/usr/bin/env python3
# Copyright (C) 2026 Julie C. Libarkin
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read the STEMEd+ Library's Data or Studies collection into an index the HuMeta library catalogue links.

Datasets live in the STEMEd+ Commons Library, in the Data
subcollection; registered studies (a study's design, deposited from the HuMeta Portal's
Module 3 to give the study its own DOI) live in the Studies subcollection. This reads a
collection's public records and, for each, works out what it connects to in the HuMeta
Library:

* **humeta.json**: the HuMeta study profile attached to the deposit (downloaded from
  the HuMeta Portal). It gives the instruments and versions used, constructs measured,
  theories, disciplines, education levels, participants, designs, and sample size.
* **HuMeta keywords**: keywords such as ``humeta:instrument:gci``,
  ``humeta:construct:self_efficacy``, or ``humeta:framework:expectancy_value``, which
  the portal also gives depositors. They link deposits whose files are restricted
  (so humeta.json can't be read) and add to humeta.json when both are present.

* **The data dictionary or codebook** (``data-dictionary.csv`` from the portal's Module 7, or ``codebook.csv``
  from Module 2): its text is kept as ``metadata_csv`` for the site builder, which turns every deposit's variables
  into the HuMeta variable catalog (``data/variables.json``; see ``oem/catalog.py`` in the HuMeta Portal). Metadata
  only: data files are never downloaded.

Only public record metadata is read; restricted files are never downloaded. If
the STEMEd+ Commons Library can't be reached, the index published with the current website
is reused, so a failed fetch never empties the site's dataset pages.

    python scripts/fetch_datasets.py                    # writes _datasets.json
    python scripts/fetch_datasets.py --kind studies     # writes _studies.json
    python scripts/fetch_datasets.py --out PATH --collection stemedplus-data
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import urllib.parse
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kcworks_lookup as K  # noqa: E402


def _humeta_checkout() -> Path:
    """A checkout of the HuMeta Portal, for the data card code it shares with the Library (oem/datacard.py):
    $HUMETA_DIR, .humeta/ inside this repository (where the workflows check it out), or HuMeta/ next to it."""
    here = Path(__file__).resolve().parent.parent
    for candidate in (os.environ.get("HUMETA_DIR"), here / ".humeta", here.parent / "HuMeta", here.parent / "humeta"):
        if candidate and (Path(candidate) / "oem" / "datacard.py").is_file():
            return Path(candidate).resolve()
    raise SystemExit("fetch_datasets.py uses the HuMeta Portal's code. Clone https://github.com/stemedplus/HuMeta "
                     "next to this repository, or set HUMETA_DIR to a checkout of it.")


sys.path.insert(0, str(_humeta_checkout()))
from oem import datacard as DC  # noqa: E402
from oem.datacard import card_facts  # noqa: E402,F401  (used by humeta_links and entry)

REPO = Path(__file__).resolve().parent.parent
#: The STEMEd+ Library's Data subcollection (collection slug)
DATA_COLLECTION = "stemedplus-data"
#: The STEMEd+ Library's Studies subcollection: registered studies, each with its own DOI
STUDIES_COLLECTION = "stemedplus-studies"
#: The indexes the current website publishes, reused when the STEMEd+ Commons Library can't be reached
PUBLISHED_INDEX = "https://stemedplus.github.io/humeta-library/data/datasets.json"
PUBLISHED_STUDY_INDEX = "https://stemedplus.github.io/humeta-library/data/studies.json"
#: kind -> (default collection, index format, published index)
KINDS = {
    "datasets": (DATA_COLLECTION, "humeta-dataset-index", PUBLISHED_INDEX),
    "studies": (STUDIES_COLLECTION, "humeta-study-index", PUBLISHED_STUDY_INDEX),
}
DOI = re.compile(r"10\.\d{4,9}/\S+")
HUMETA_FILE = re.compile(r"(^|[._-])humeta\.json$", re.I)
#: The variable-level description a deposit can carry, best first (as oem.catalog.metadata_file)
DICTIONARY_FILES = (re.compile(r"(^|[._ -])data[-_ ]dictionary\.csv$", re.I), re.compile(r"(^|[._ -])codebook\.csv$", re.I))
MAX_DICTIONARY = 2_000_000  # bytes
KEYWORD = re.compile(r"^\s*humeta:(instrument|version|construct|framework)\s*:\s*([A-Za-z0-9_.-]+)\s*$", re.I)
#: A published instrument not in the Library, by DOI: humeta:instrument-doi:10.1177/0013916508318748
DOI_KEYWORD = re.compile(r"^\s*humeta:instrument-doi\s*:\s*(10\.\d{4,9}/\S+)\s*$", re.I)
PAGE_SIZE = 100
MAX_PAGES = 50


def collection_url(slug: str = DATA_COLLECTION) -> str:
    return f"{K.SITE}/collections/{slug}"


def deposit_url(slug: str = DATA_COLLECTION) -> str:
    return f"{K.SITE}/uploads/new?community={slug}"


def plain_text(value: str | None, limit: int = 600) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    text = re.sub(r"\s+", " ", html.unescape(text)).strip()
    text = re.sub(r"\s+([.,;:!?)])", r"\1", text)
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + "…"


def keyword_links(subjects: list) -> dict[str, list[str]]:
    """{'instruments': [...], 'versions': [...], 'constructs': [...], 'frameworks': [...]} from humeta: keywords."""
    out: dict[str, list[str]] = {"instruments": [], "versions": [], "constructs": [], "frameworks": [],
                                 "instrument_dois": []}
    for s in subjects or []:
        text = s.get("subject") if isinstance(s, dict) else s
        d = DOI_KEYWORD.match(str(text or ""))
        if d:
            out["instrument_dois"].append(d.group(1).rstrip(".").lower())
            continue
        m = KEYWORD.match(str(text or ""))
        if m:
            out[m.group(1).lower() + "s"].append(m.group(2).lower() if m.group(1).lower() != "version" else m.group(2))
    return out


def humeta_links(record: dict) -> dict:
    """The links and facets a HuMeta study profile gives."""
    study = record.get("study") or {}
    edu = record.get("education") or {}
    population = study.get("population") or {}
    evidence = study.get("evidence") or {}
    constructs = study.get("constructs") or []
    return {
        "instruments": [c["instrument_id"] for c in constructs if c.get("instrument_id")],
        # published instruments not in the Library: DOIs the record relates to as IsCollectedBy
        "instrument_dois": [str(r.get("identifier") or "").lower() for r in (record.get("resource") or {}).get("related") or []
                            if r.get("identifier_type") == "DOI" and r.get("relation") == "IsCollectedBy"],
        "versions": [c["version_id"] for c in constructs if c.get("version_id")],
        "constructs": [c["construct_id"] for c in constructs if c.get("construct_id")],
        "frameworks": list((study.get("design") or {}).get("frameworks") or []),
        "disciplines": list(study.get("discipline") or []),
        "fields": list(study.get("fields") or []),
        "education_levels": list(edu.get("education_levels") or []),
        "participant_roles": list(population.get("participant_roles") or []),
        "study_designs": list(evidence.get("study_designs") or []),
        "sample_size": population.get("sample_size"),
        "topic": (study.get("design") or {}).get("topic"),
        "profile_doi": _profile_doi(record),
        **card_facts(record),
    }


def _profile_doi(record: dict) -> str | None:
    """The study DOI a HuMeta profile records (set when the study was registered), lower-cased."""
    ident = (record.get("resource") or {}).get("identifier") or {}
    m = DOI.search(str(ident.get("value") or "")) if ident.get("type") == "DOI" else None
    return m.group(0).rstrip(".").lower() if m else None


def _unique(values) -> list:
    seen, out = set(), []
    for v in values:
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out


def read_humeta_file(record_id: str, files: list[str], fetch) -> dict | None:
    name = next((f for f in files if HUMETA_FILE.search(f)), None)
    if not name:
        return None
    try:
        data = fetch(f"{K.API}/records/{record_id}/files/{urllib.parse.quote(name)}/content")
    except Exception:  # noqa: BLE001 - an unreadable file just means no humeta.json links
        return None
    return data if isinstance(data, dict) and data.get("profile") == "humeta" else None


def read_dictionary(record_id: str, files: list[str], fetch_text) -> tuple[str, str]:
    """(file name, text) of the deposit's data dictionary or codebook; ("", "") if none or unreadable."""
    name = next((f for pattern in DICTIONARY_FILES for f in files if pattern.search(f)), None)
    if not name:
        return "", ""
    try:
        return name, fetch_text(f"{K.API}/records/{record_id}/files/{urllib.parse.quote(name)}/content")[:MAX_DICTIONARY]
    except Exception:  # noqa: BLE001 - an unreadable file just means no variables in the catalog
        return "", ""


def read_score_notes(record_id: str, files: list[str], fetch_text) -> list[dict]:
    """How the deposit's calculated scores are worked out, from the README that HuMeta writes (oem.datacard.score_notes):
    [{name, construct, text, column}]. [] if there is no README or no such section."""
    name = next((f for f in files if f.lower() == "readme.md"), None)
    if not name:
        return []
    try:
        text = fetch_text(f"{K.API}/records/{record_id}/files/{urllib.parse.quote(name)}/content")[:MAX_DICTIONARY]
    except Exception:  # noqa: BLE001 - no README just means no score notes
        return []
    return DC.score_notes(text)


def paper_info(doi: str, fetch) -> dict:
    """A paper's title, journal and year from Crossref's public API, for "Data for the paper ..." on the card.
    Just the DOI if Crossref doesn't know it (or can't be reached): the card then shows the DOI link."""
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)", "", doi.strip(), flags=re.I)
    info = {"doi": doi}
    if not doi.startswith("10."):
        return info
    try:
        m = fetch(f"https://api.crossref.org/works/{urllib.parse.quote(doi, safe='/')}").get("message") or {}
    except Exception:  # noqa: BLE001 - the DOI alone is still a link
        return info
    title = plain_text((m.get("title") or [""])[0])
    journal = plain_text((m.get("container-title") or [""])[0])
    year = (((m.get("issued") or {}).get("date-parts") or [[None]])[0] or [None])[0]
    return {**info, **({"title": title} if title else {}), **({"journal": journal} if journal else {}),
            **({"year": year} if year else {})}


def related_works(md: dict, fetch) -> dict:
    """The record's related works, by what they are: the papers the data are for ("Is supplement to"), earlier
    versions of the deposit ("Is new version of"), and the rest."""
    papers, earlier, other = [], [], []
    for r in md.get("related_identifiers") or []:
        ident = str(r.get("identifier") or "").strip()
        relation = str((r.get("relation_type") or {}).get("id") or "").lower()
        if not ident:
            continue
        if relation == "issupplementto":
            papers.append(paper_info(ident, fetch))
        elif relation == "isnewversionof":
            earlier.append(ident)
        else:
            other.append(ident)
    return {"papers": papers, "earlier_versions": _unique(earlier), "other_related": _unique(other)}


def entry(record: dict, fetch, fetch_text=K.get_text) -> dict:
    """One dataset in the index."""
    s = K.summarize(record, fetch)
    md = record.get("metadata", {})
    subjects = md.get("subjects") or []
    humeta = read_humeta_file(s["id"], s["files"], fetch) if s["files_public"] else None
    links = humeta_links(humeta) if humeta else {}
    dictionary, dictionary_text = read_dictionary(s["id"], s["files"], fetch_text) if s["files_public"] else ("", "")
    ethics = ((humeta or {}).get("study") or {}).get("ethics") or {}
    kw = keyword_links(subjects)
    keywords = [str(x.get("subject") if isinstance(x, dict) else x) for x in subjects]
    return {
        "id": s["id"],
        "doi": s["doi"],
        "url": f"https://doi.org/{s['doi']}" if s["doi"] else s["url"],
        "title": s["title"] or s["id"],
        "creators": s["creators"],
        "date": md.get("publication_date") or "",
        "resource_type": s["resource_type"] or "",
        "description": plain_text(md.get("description")),
        "licenses": [lic["title"] for lic in s["licenses"]],
        "files_public": s["files_public"],
        "has_humeta": humeta is not None,
        "instruments": _unique([*links.get("instruments", []), *kw["instruments"]]),
        "instrument_dois": _unique([*links.get("instrument_dois", []), *kw["instrument_dois"]]),
        "versions": _unique([*links.get("versions", []), *kw["versions"]]),
        "constructs": _unique([*links.get("constructs", []), *kw["constructs"]]),
        "frameworks": _unique([*links.get("frameworks", []), *kw["frameworks"]]),
        "disciplines": links.get("disciplines", []),
        "fields": links.get("fields", []),
        "education_levels": links.get("education_levels", []),
        "participant_roles": links.get("participant_roles", []),
        "study_designs": links.get("study_designs", []),
        "sample_size": links.get("sample_size"),
        "topic": links.get("topic") or "",
        # For the data card: how it was collected, who took part, responsible use (empty without a humeta.json)
        **{k: links.get(k, [] if isinstance(v, list) else "") for k, v in card_facts({}).items()},
        "keywords": [k for k in keywords if not KEYWORD.match(k) and not DOI_KEYWORD.match(k)],
        "related": _unique((r.get("identifier") or "") for r in md.get("related_identifiers") or []),
        # For the data card: the paper the data are for (at the top of the card), earlier versions, other works
        **related_works(md, fetch),
        # The study this deposit belongs to: the DOI in its humeta.json (a dataset deposited after the study was
        # registered). For a deposit in the Studies collection that is normally empty: its own DOI is the study's.
        "profile_doi": links.get("profile_doi") or "",
        # For the variable catalog: file names (no contents), the constructs as the study names them, sharing consent,
        # and the data dictionary's text (the site builder parses it and drops it from the published index)
        "files": s["files"],
        "humeta_constructs": [{k: c.get(k) for k in ("label", "construct_id", "instrument_id", "definition") if c.get(k)}
                              for c in ((humeta or {}).get("study") or {}).get("constructs") or []],
        "consent_for_sharing": ethics.get("consent_for_sharing") or "",
        "metadata_file": dictionary,
        "metadata_csv": dictionary_text,
        # For the data card: how its calculated scores are worked out (from HuMeta's README)
        "score_notes": read_score_notes(s["id"], s["files"], fetch_text) if s["files_public"] else [],
    }


def fetch_collection(slug: str = DATA_COLLECTION, fetch=K.get_json, fetch_text=K.get_text) -> list[dict]:
    records, page = [], 1
    while page <= MAX_PAGES:
        data = fetch(f"{K.API}/communities/{slug}/records?size={PAGE_SIZE}&page={page}&sort=newest")
        hits = (data.get("hits") or {}).get("hits") or []
        records += hits
        if len(hits) < PAGE_SIZE:
            break
        page += 1
    return [entry(r, fetch, fetch_text) for r in records if (r.get("access") or {}).get("record", "public") == "public"]


def build_index(slug: str | None = None, fetch=K.get_json, kind: str = "datasets", fetch_text=K.get_text) -> dict:
    """The index of a collection (``kind`` "datasets" or "studies"), from the STEMEd+ Commons Library or, failing that,
    from the current website. Entries are under the ``kind`` key."""
    default_slug, fmt, published = KINDS[kind]
    slug = slug or default_slug
    try:
        entries = fetch_collection(slug, fetch, fetch_text)
        return {"format": fmt, "collection": slug, "collection_url": collection_url(slug),
                "fetched": date.today().isoformat(), kind: entries}
    except Exception as exc:  # noqa: BLE001
        print(f"Could not read the {slug} collection: {exc}", file=sys.stderr)
    try:
        previous = fetch(published)
        if previous.get("format") == fmt:
            print(f"Reusing the {kind} index published with the current website.", file=sys.stderr)
            return previous
    except Exception as exc:  # noqa: BLE001
        print(f"Could not read the published {kind} index either: {exc}", file=sys.stderr)
    return {"format": fmt, "collection": slug, "collection_url": collection_url(slug), "fetched": None, kind: []}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--kind", choices=list(KINDS), default="datasets",
                    help="datasets (the Data collection) or studies (the Studies collection)")
    ap.add_argument("--out", type=Path, help="default: _datasets.json or _studies.json")
    ap.add_argument("--collection", help="STEMEd+ Commons Library collection slug (default: the kind's collection)")
    args = ap.parse_args(argv)
    out = args.out or REPO / f"_{args.kind}.json"
    index = build_index(args.collection, kind=args.kind)
    out.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    entries = index[args.kind]
    linked = sum(1 for d in entries if d["instruments"] or d["constructs"] or d["frameworks"])
    print(f"{len(entries)} {args.kind} ({linked} linked to the library) written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
