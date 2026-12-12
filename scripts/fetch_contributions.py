#!/usr/bin/env python3
# Copyright (C) 2026 Julie C. Libarkin
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read the HuMeta Portal's credited contributions, for the Contributors page.

* **Feedback that led to a fix**: issues in the portal's repository labeled ``feedback`` and closed as
  completed, whose tester agreed to be listed (the hidden ``humeta-credit`` marker the portal adds).
* **Analysis recommendations** merged into the portal's ``suggestions/analyses/`` with a listed credit.

Only public GitHub data is read. If GitHub can't be reached, the list published with the current
website is reused, so a failed fetch never empties the page.

    python scripts/fetch_contributions.py            # writes _portal_credits.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

PORTAL_REPO = "stemedplus/humeta"
API = "https://api.github.com"
PUBLISHED = "https://stemedplus.github.io/humeta-library/data/portal_credits.json"
MARKER = re.compile(r"<!--\s*humeta-credit\s+(\{.*?\})\s*-->", re.DOTALL)
PAGE = re.compile(r"^\[([^\]]+)\]")


def get(url: str):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "humeta-library-site"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def marker_credit(text: str) -> dict | None:
    m = MARKER.search(text or "")
    if not m:
        return None
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return None
    return data if isinstance(data, dict) and str(data.get("name", "")).strip() else None


def feedback_credits(issues: list[dict]) -> list[dict]:
    out = []
    for issue in issues:
        if issue.get("pull_request") or issue.get("state") != "closed" or issue.get("state_reason") != "completed":
            continue
        if "feedback" not in {label.get("name") for label in issue.get("labels", [])}:
            continue
        credit = marker_credit(issue.get("body") or "")
        if not credit:
            continue
        page = PAGE.match(issue.get("title") or "")
        out.append({"name": credit["name"], "orcid": credit.get("orcid", ""), "type": "feedback",
                    "what": f"Feedback on {page.group(1)}" if page else "Feedback on the portal",
                    "date": (issue.get("closed_at") or "")[:7], "link": issue.get("html_url", "")})
    return out


def analysis_credits(files: list[tuple[str, dict]]) -> list[dict]:
    out = []
    for link, data in files:
        credit = data.get("credit") if isinstance(data, dict) else None
        if isinstance(credit, dict) and credit.get("listed") is True and str(credit.get("name", "")).strip():
            out.append({"name": credit["name"], "orcid": credit.get("orcid", ""), "type": "analysis",
                        "what": data.get("name", ""), "date": str(data.get("submitted_at_utc", ""))[:7], "link": link})
    return out


def fetch() -> list[dict]:
    issues, page = [], 1
    while True:
        batch = get(f"{API}/repos/{PORTAL_REPO}/issues?labels=feedback&state=closed&per_page=100&page={page}")
        issues += batch
        if len(batch) < 100:
            break
        page += 1
    files = []
    try:
        listing = get(f"{API}/repos/{PORTAL_REPO}/contents/suggestions/analyses")
    except urllib.error.HTTPError as e:
        listing = [] if e.code == 404 else None
        if listing is None:
            raise
    for entry in listing:
        if entry.get("type") == "file" and entry.get("name", "").endswith(".json"):
            files.append((entry.get("html_url", ""), get(entry["download_url"])))
    return feedback_credits(issues) + analysis_credits(files)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=Path("_portal_credits.json"))
    args = ap.parse_args(argv)
    try:
        credits = fetch()
    except Exception as error:  # noqa: BLE001 - any failure falls back to the published list
        print(f"Could not read the portal's credits ({error}); reusing the published list.", file=sys.stderr)
        try:
            credits = get(PUBLISHED)
        except Exception:  # noqa: BLE001
            credits = []
    args.out.write_text(json.dumps(credits, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(credits)} credited portal contribution(s) in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
