# Copyright (C) 2026 Julie C. Libarkin
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who contributed to HuMeta, for the website's Contributors page and record pages.

Three sources, merged by person (ORCID iD, else name):

* **Recommendations merged into this repository** (``suggestions/frameworks``, ``instruments``,
  ``corrections``, ``additions``): each file made in the HuMeta Portal can carry a ``credit`` block
  (``{"listed": true, "name": ..., "orcid": ...}``). Only listed credits count.
* **The portal's own credits** (``_portal_credits.json``, from scripts/fetch_contributions.py): analysis
  recommendations merged into the portal's repository, and feedback issues closed as completed (the
  feedback led to a fix) whose tester agreed to be listed.
* **contributors.json**, kept by maintainers: reviews, workshop testing, field modules, and other help
  that arrives outside the portal.

Nobody is listed without having agreed: the portal asks, and maintainers add people to
contributors.json only with their agreement.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

#: contribution type -> how the page describes it
TYPES = {
    "instrument": "Recommended an instrument",
    "framework": "Recommended a theory or framework",
    "correction": "Suggested a correction",
    "additions": "Added constructs, instruments, or scales from an existing dataset",
    "instrument_contribution": "Contributed an instrument their team wrote",
    "analysis": "Recommended an analysis for the portal",
    "feedback": "Tested the portal and reported a problem that was fixed",
    "code": "Contributed code to the HuMeta Portal",
    "library": "Improved the HuMeta library catalogue",
    "reviewed": "Reviewed a record",
    "tested": "Tested the portal",
    "drafted": "Drafted a field module or vocabulary",
    "workshop": "Took part in a HuMeta workshop",
    "other": "Contributed",
}
#: suggestion folder -> contribution type
FOLDERS = {"frameworks": "framework", "instruments": "instrument", "corrections": "correction",
           "additions": "additions", "contributed-instruments": "instrument_contribution"}
ORCID = re.compile(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]$")


def _clean_name(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:120]


def _orcid(value) -> str:
    text = re.sub(r"^(https?://)?(www\.)?orcid\.org/", "", str(value or "").strip(), flags=re.I).strip("/ ").upper()
    return text if ORCID.match(text) else ""


def person_key(name: str, orcid: str) -> str:
    return orcid or re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def contribution(name, orcid, kind: str, what: str = "", date: str = "", record: str = "", link: str = "") -> dict | None:
    name = _clean_name(name)
    if not name or kind not in TYPES:
        return None
    return {"name": name, "orcid": _orcid(orcid), "type": kind, "what": _clean_name(what)[:200],
            "date": str(date or "")[:7], "record": record, "link": link}


def from_suggestions(root: Path, record_for=None) -> list[dict]:
    """Credited recommendations in suggestions/. ``record_for(kind, data)`` names the record it led to."""
    out = []
    for folder, kind in FOLDERS.items():
        for path in sorted((root / "suggestions" / folder).glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            credit = data.get("credit") if isinstance(data, dict) else None
            if not isinstance(credit, dict) or credit.get("listed") is not True:
                continue
            what = data.get("name") or f"{data.get('target_kind', '')} {data.get('target_id', '')}".strip()
            record = record_for(kind, data) if record_for else ""
            c = contribution(credit.get("name"), credit.get("orcid"), kind, what, data.get("submitted_at_utc", ""), record or "",
                             f"https://github.com/stemedplus/humeta-library/blob/main/suggestions/{folder}/{path.name}")
            if c:
                out.append(c)
    return out


def from_manual(root: Path) -> list[dict]:
    """contributors.json: {"contributors": [{"name", "orcid"?, "contributions": [{"type", "what"?, "record"?, "date"?}]}]}"""
    path = root / "contributors.json"
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for person in data.get("contributors", []):
        for item in person.get("contributions", []):
            c = contribution(person.get("name"), person.get("orcid"), item.get("type", "other"), item.get("what", ""),
                             item.get("date", ""), item.get("record", ""), item.get("link", ""))
            if c:
                out.append(c)
    return out


def from_portal(path: Path | None) -> list[dict]:
    """_portal_credits.json from scripts/fetch_contributions.py: a list of contributions."""
    if not path or not path.is_file():
        return []
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return []
    out = []
    for item in items if isinstance(items, list) else []:
        c = contribution(item.get("name"), item.get("orcid"), item.get("type", ""), item.get("what", ""),
                         item.get("date", ""), item.get("record", ""), item.get("link", ""))
        if c:
            out.append(c)
    return out


def merge(contributions: list[dict]) -> list[dict]:
    """People, each with their contributions (newest first), sorted by surname-ish name."""
    people: dict[str, dict] = {}
    for c in contributions:
        key = person_key(c["name"], c["orcid"])
        # the same person without an ORCID iD in one place and with it in another
        if not c["orcid"]:
            for k, p in people.items():
                if p["orcid"] and person_key(p["name"], "") == key:
                    key = k
                    break
        p = people.setdefault(key, {"name": c["name"], "orcid": c["orcid"], "contributions": []})
        p["orcid"] = p["orcid"] or c["orcid"]
        item = {k: c[k] for k in ("type", "what", "date", "record", "link")}
        # the same pull request or issue credited twice (by hand and automatically): keep the first
        if item["link"] and any(i["link"] == item["link"] and i["type"] == item["type"] for i in p["contributions"]):
            continue
        if item not in p["contributions"]:
            p["contributions"].append(item)
    for p in people.values():
        p["contributions"].sort(key=lambda i: i["date"], reverse=True)
    return sorted(people.values(), key=lambda p: (p["name"].split()[-1].lower(), p["name"].lower()))


def by_record(people: list[dict]) -> dict[str, list[tuple[str, dict]]]:
    """record path (e.g. instruments/gci) -> [(contribution type, person)], for "Recommended by" lines."""
    out: dict[str, list[tuple[str, dict]]] = {}
    for p in people:
        for c in p["contributions"]:
            if c["record"]:
                out.setdefault(c["record"], []).append((c["type"], p))
    return out
