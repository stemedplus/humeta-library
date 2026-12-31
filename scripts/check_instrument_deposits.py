# Copyright (C) 2026 Julie C. Libarkin
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Find deposits in the HuMeta Instrument Library collection that the catalogue doesn't know about yet.

Someone can deposit an instrument in the STEMEd+ Commons Library's HuMeta Instrument Library collection
without recommending it here. Once a day this script lists every public deposit in that collection that
is not yet

* linked from an instrument record (``commons_records`` in ``instruments/*.json``),
* named in a "recommend instrument" issue (open or closed), or
* marked as reviewed in ``deposits/reviewed.json`` (for deposits that don't belong in the catalogue,
  or are waiting on the depositor),

and keeps one issue, labeled ``instrument deposits``, up to date with them. A comment is added when new
deposits appear, so people watching the repository get an email. The issue is closed when nothing is left
and reopened when something new arrives. Nothing is added to the catalogue automatically: a maintainer
checks each deposit's rights, wording and what it measures.

    python scripts/check_instrument_deposits.py            # print what is pending
    python scripts/check_instrument_deposits.py --update   # update the issue (GITHUB_TOKEN, GITHUB_REPOSITORY)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kcworks_lookup as K

ROOT = Path(__file__).resolve().parent.parent
COLLECTION = "humetainstrumentlibrary"
COLLECTION_URL = f"{K.SITE}/collections/{COLLECTION}/records"
LABEL = "instrument deposits"
TITLE = "New instrument deposits to review"
RECOMMEND_LABEL = "recommend instrument"
PAGE_SIZE, MAX_PAGES = 100, 50
MARKER = "<!-- instrument-deposits -->"
RECOMMEND_FORM = "https://github.com/stemedplus/humeta-library/issues/new?template=instrument_submission.yml"


# ---------------------------------------------------------------- what the catalogue already knows
def _keys(link: str) -> set[str]:
    """The record id and DOI a link names (lower case), whichever it has."""
    record_id, doi = K.parse_link(link or "")
    return {k for k in (record_id, doi) if k}


def known_keys(root: Path = ROOT, issue_texts: list[str] = ()) -> set[str]:
    keys: set[str] = set()
    for path in sorted((root / "instruments").glob("*.json")):
        for rec in json.loads(path.read_text(encoding="utf-8")).get("commons_records") or []:
            keys |= _keys(rec.get("url", "")) | _keys(rec.get("doi", ""))
    reviewed = root / "deposits" / "reviewed.json"
    if reviewed.exists():
        for entry in json.loads(reviewed.read_text(encoding="utf-8")).get("deposits") or []:
            keys |= _keys(entry.get("link", ""))
    for text in issue_texts:
        for word in (text or "").split():
            keys |= _keys(word)
    return keys


def deposit_keys(summary: dict) -> set[str]:
    return {k for k in ((summary.get("id") or "").lower(), (summary.get("doi") or "").lower()) if k}


# ---------------------------------------------------------------- the collection
def fetch_collection(fetch=K.get_json) -> list[dict]:
    """Every public record in the collection, newest first."""
    records, page = [], 1
    while page <= MAX_PAGES:
        data = fetch(f"{K.API}/communities/{COLLECTION}/records?size={PAGE_SIZE}&page={page}&sort=newest")
        hits = (data.get("hits") or {}).get("hits") or []
        records += hits
        if len(hits) < PAGE_SIZE:
            break
        page += 1
    return [r for r in records if (r.get("access") or {}).get("record", "public") == "public"]


def summary(record: dict) -> dict:
    """What a maintainer needs to decide, from the record alone (no extra requests)."""
    md = record.get("metadata", {})
    doi = (record.get("pids", {}).get("doi") or {}).get("identifier")
    entries = (record.get("files") or {}).get("entries")
    return {
        "id": record.get("id"),
        "doi": doi,
        "url": (record.get("links") or {}).get("self_html") or f"{K.SITE}/records/{record.get('id')}",
        "title": md.get("title") or "(untitled)",
        "creators": [n for n in (((c.get("person_or_org") or {}).get("name") or "") for c in md.get("creators", [])) if n],
        "date": (record.get("created") or md.get("publication_date") or "")[:10],
        "licenses": [lic["title"] for lic in K.licenses(record)],
        "files_public": (record.get("access") or {}).get("files") == "public",
        "files": sorted(entries) if isinstance(entries, dict) else [],
    }


def pending(records: list[dict], known: set[str]) -> list[dict]:
    return [s for s in map(summary, records) if not (deposit_keys(s) & known)]


# ---------------------------------------------------------------- the issue
def safe(text: str) -> str:
    """Text from a deposit, made harmless in Markdown: no links, HTML, tables or mentions."""
    out = str(text or "")
    for ch in "<>`|[]":
        out = out.replace(ch, "")
    return out.replace("@", "@\u200b")[:300]


def deposit_line(s: dict) -> str:
    link = f"https://doi.org/{s['doi']}" if s.get("doi") else s["url"]
    who = ", ".join(safe(c) for c in s["creators"][:3]) + (" et al." if len(s["creators"]) > 3 else "")
    licence = "; ".join(safe(x) for x in s["licenses"]) or "no license given"
    if not s["files_public"]:
        files = "files restricted"
    else:
        files = f"{len(s['files'])} public file(s)" if s["files"] else "no files"
    parts = [f"**{safe(s['title'])}**", who or None, s["date"] or None, licence, files]
    return f"- {' · '.join(p for p in parts if p)}  \n  {link}"


def issue_body(items: list[dict]) -> str:
    lines = [MARKER,
             (f"Deposits in the [HuMeta Instrument Library collection]({COLLECTION_URL}) that the catalogue doesn't "
             "link to yet. This list is updated every day."), ""]
    if items:
        lines += [f"**{len(items)} to review**", "", *map(deposit_line, items), ""]
    else:
        lines += ["**Nothing to review.** Every deposit in the collection is linked or reviewed.", ""]
    lines += [
        "### For each deposit, do one of these",
        ("1. **It's an instrument in the catalogue already:** add the deposit to that instrument's `commons_records`. "
        "`python scripts/kcworks_lookup.py <link> --kind instrument` (or `manual`, `paper`, `item_set`) prints the entry."),
        ("2. **It's a new instrument:** ask the depositor to fill in the "
        f"[Recommend an instrument form]({RECOMMEND_FORM}) with the deposit link, or "
        "open one yourself. A maintainer then adds the record as usual."),
        ("3. **It doesn't belong in the catalogue,** or you're waiting on the depositor: add it to "
        "`deposits/reviewed.json` with a short note."),
        "",
        ("A deposit leaves this list the day after it's linked, named in a recommendation issue, or marked reviewed. "
        "Nothing is added to the catalogue automatically: check the rights, whether item wording may be shown, and "
        "what the instrument measures."),
    ]
    return "\n".join(lines)


def update_issue(gh, items: list[dict]) -> str:
    """Create, update, reopen or close the tracking issue. Returns what happened."""
    existing = [i for i in gh.pages(f"/issues?labels={LABEL.replace(' ', '%20')}&state=all")
                if "pull_request" not in i and MARKER in (i.get("body") or "")]
    issue = existing[0] if existing else None
    body = issue_body(items)
    if issue is None:
        if not items:
            return "nothing to review; no issue"
        gh.ensure_label(LABEL, "fbca04")
        gh.create_issue(TITLE, body, [LABEL])
        return f"opened the issue with {len(items)} deposit(s)"
    old = issue.get("body") or ""
    new = [s for s in items if (f"https://doi.org/{s['doi']}" if s.get("doi") else s["url"]) not in old]
    fields = {"body": body} if body != old else {}
    if items and issue["state"] == "closed":
        fields["state"] = "open"
    if not items and issue["state"] == "open":
        fields["state"] = "closed"
    if fields:
        gh.update_issue(issue["number"], **fields)
    if new:
        gh.add_comment(issue["number"], f"{len(new)} new deposit(s) to review:\n\n" + "\n".join(map(deposit_line, new)))
    if not items:
        return "nothing to review" + ("; closed the issue" if fields.get("state") == "closed" else "")
    return f"{len(items)} deposit(s) to review, {len(new)} new"


def recommendation_texts(gh) -> list[str]:
    texts = []
    for issue in gh.issues(RECOMMEND_LABEL, state="all"):
        texts.append(issue.get("body") or "")
    return texts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--update", action="store_true", help="update the GitHub issue (needs GITHUB_TOKEN, GITHUB_REPOSITORY)")
    args = ap.parse_args(argv)
    gh = None
    texts: list[str] = []
    if args.update:
        from naming_votes import GitHub
        gh = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"])
        texts = recommendation_texts(gh)
    items = pending(fetch_collection(), known_keys(ROOT, texts))
    if gh:
        print(update_issue(gh, items))
    else:
        print(issue_body(items))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
