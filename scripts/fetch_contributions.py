#!/usr/bin/env python3
# Copyright (C) 2026 Julie C. Libarkin
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read the HuMeta Portal's credited contributions, for the Contributors page.

* **Feedback that led to a fix**: issues in the portal's repository labeled ``feedback`` and closed as
  completed, whose tester agreed to be listed (the hidden ``humeta-credit`` marker the portal adds).
* **Analysis recommendations** merged into the portal's ``suggestions/analyses/`` with a listed credit.
* **Pull requests and GitHub reports** whose author ticked "List me on the HuMeta Contributors page" in
  the pull request template or issue form: a pull request once merged (code), a report once closed as
  completed (feedback). The Library's own repository works the same way: a recommendation or correction
  form keeps its type, and other merged pull requests and fixed reports count as Library work. The name shown is the one they gave, or else their GitHub username. Unticking the
  box later takes them off at the next daily build.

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
LIBRARY_REPO = "stemedplus/humeta-library"
#: the Library's issue forms (by label) -> contribution type; other Library reports and pull requests are "library"
LIBRARY_LABELS = {"recommend instrument": "instrument", "recommend framework": "framework",
                  "library correction": "correction"}
API = "https://api.github.com"
PUBLISHED = "https://stemedplus.github.io/humeta-library/data/portal_credits.json"
MARKER = re.compile(r"<!--\s*humeta-credit\s+(\{.*?\})\s*-->", re.DOTALL)
PAGE = re.compile(r"^\[([^\]]+)\]")
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
#: the ticked box, as the pull request template and the issue forms write it
OPT_IN = re.compile(r"^[ \t]*[-*][ \t]*\[[xX]\][ \t]*(?:\*\*)?List me on the (?:HuMeta )?Contributors page", re.MULTILINE)
#: "Name to show (optional): Ana Ruiz" in the pull request template; "### Name to show ...\n\nAna Ruiz" in an issue form
SHOW_AS_LINE = re.compile(r"^[ \t]*(?:\*\*)?Name to show[^:\n]*:(?:\*\*)?[ \t]*(\S[^\n]*)$", re.MULTILINE | re.IGNORECASE)
SHOW_AS_FORM = re.compile(r"^###[ \t]*Name to show[^\n]*\n+[ \t]*(\S[^\n]*)", re.MULTILINE | re.IGNORECASE)
MAX_NAME = 120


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


def opted_in_name(body: str, login: str) -> str:
    """The name to list if the author ticked the box ('' if not): the one they gave, else their username."""
    text = COMMENT.sub("", body or "")  # an example inside a comment is not a tick
    if not OPT_IN.search(text):
        return ""
    for pattern in (SHOW_AS_FORM, SHOW_AS_LINE):
        m = pattern.search(text)
        name = m.group(1).strip().strip("`*_ ").strip() if m else ""
        if name and name.lower() not in {"no response", "_no response_"} and "<" not in name and "://" not in name:
            return name[:MAX_NAME]
    return (login or "").strip()


def ticked_credits(items: list[dict], repo: str = "portal") -> list[dict]:
    """Merged pull requests and fixed reports whose author asked to be listed.

    In the portal's repository a pull request is code and a report is feedback. In the Library's repository a
    report made with a recommendation or correction form keeps that type, and anything else is "library"."""
    out = []
    for item in items:
        user = item.get("user") or {}
        if user.get("type") == "Bot":
            continue
        is_pr = "merged_at" in item or bool(item.get("pull_request"))
        if is_pr:
            if not item.get("merged_at"):
                continue
            kind = "library" if repo == "library" else "code"
            date, what = item["merged_at"], item.get("title", "")
        else:
            if item.get("state") != "closed" or item.get("state_reason") != "completed":
                continue
            if marker_credit(item.get("body") or ""):  # feedback sent from the portal: credited above
                continue
            date = item.get("closed_at") or ""
            if repo == "library":
                labels = {label.get("name") for label in item.get("labels", [])}
                kind = next((LIBRARY_LABELS[n] for n in LIBRARY_LABELS if n in labels), "library")
                what = item.get("title") or "" if kind != "library" else "Reported: " + (item.get("title") or "")
            else:
                kind, what = "feedback", "Reported: " + (item.get("title") or "")
        name = opted_in_name(item.get("body") or "", user.get("login", ""))
        if name:
            out.append({"name": name, "orcid": "", "type": kind, "what": what[:200], "date": date[:7],
                        "link": item.get("html_url", "")})
    return out


def analysis_credits(files: list[tuple[str, dict]]) -> list[dict]:
    out = []
    for link, data in files:
        credit = data.get("credit") if isinstance(data, dict) else None
        if isinstance(credit, dict) and credit.get("listed") is True and str(credit.get("name", "")).strip():
            out.append({"name": credit["name"], "orcid": credit.get("orcid", ""), "type": "analysis",
                        "what": data.get("name", ""), "date": str(data.get("submitted_at_utc", ""))[:7], "link": link})
    return out


def all_pages(url: str) -> list[dict]:
    items, page = [], 1
    while True:
        batch = get(f"{url}&per_page=100&page={page}")
        items += batch
        if len(batch) < 100:
            return items
        page += 1


def fetch() -> list[dict]:
    issues = [i for i in all_pages(f"{API}/repos/{PORTAL_REPO}/issues?state=closed") if not i.get("pull_request")]
    pulls = all_pages(f"{API}/repos/{PORTAL_REPO}/pulls?state=closed")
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
    lib_issues = [i for i in all_pages(f"{API}/repos/{LIBRARY_REPO}/issues?state=closed") if not i.get("pull_request")]
    lib_pulls = all_pages(f"{API}/repos/{LIBRARY_REPO}/pulls?state=closed")
    return (feedback_credits(issues) + analysis_credits(files) + ticked_credits(issues + pulls)
            + ticked_credits(lib_issues + lib_pulls, repo="library"))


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
