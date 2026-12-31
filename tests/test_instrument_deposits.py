# Copyright (C) 2026 Julie C. Libarkin
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The daily check for HuMeta Instrument Library deposits the catalogue doesn't link to yet."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import check_instrument_deposits as D  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def record(rid, title="An Inventory", doi=True, files=("inventory.pdf",), public=True, creators=("Doe, Jane",)):
    return {
        "id": rid, "created": "2026-12-20T10:00:00+00:00",
        "pids": {"doi": {"identifier": f"10.17613/{rid}"}} if doi else {},
        "links": {"self_html": f"https://works.hcommons.org/records/{rid}"},
        "access": {"record": "public", "files": "public" if public else "restricted"},
        "files": {"entries": {f: {} for f in files}} if public else {},
        "metadata": {"title": title, "creators": [{"person_or_org": {"name": c}} for c in creators],
                     "rights": [{"id": "cc-by-4.0", "title": {"en": "Creative Commons Attribution 4.0 International"}}]},
    }


def test_the_gci_paper_is_already_known():
    known = D.known_keys(ROOT)
    assert "10.17613/wnm5z-00x75" in known  # linked from instruments/gci.json
    assert D.pending([record("wnm5z-00x75")], known) == []


def test_new_deposits_are_pending_and_known_ones_are_not(tmp_path):
    (tmp_path / "instruments").mkdir()
    (tmp_path / "instruments" / "x.json").write_text(json.dumps(
        {"commons_records": [{"url": "https://works.hcommons.org/records/aaaaa-11111"}]}))
    (tmp_path / "deposits").mkdir()
    (tmp_path / "deposits" / "reviewed.json").write_text(json.dumps(
        {"deposits": [{"link": "https://doi.org/10.17613/bbbbb-22222", "decision": "not_an_instrument"}]}))
    issue = "### Link to the deposit\n\nhttps://doi.org/10.17613/ccccc-33333\n"
    known = D.known_keys(tmp_path, [issue])
    records = [record("aaaaa-11111"), record("bbbbb-22222"), record("ccccc-33333"), record("ddddd-44444")]
    assert [s["id"] for s in D.pending(records, known)] == ["ddddd-44444"]


def test_private_records_are_skipped_and_pages_are_followed():
    pages = {1: [record(f"r{n:04d}-00000") for n in range(D.PAGE_SIZE)], 2: [record("zzzzz-99999")]}
    pages[2].append({**record("hidde-00000"), "access": {"record": "restricted"}})

    def fetch(url):
        assert "/communities/humetainstrumentlibrary/records" in url
        page = int(url.split("page=")[1].split("&")[0])
        return {"hits": {"hits": pages.get(page, [])}}
    got = D.fetch_collection(fetch)
    assert len(got) == D.PAGE_SIZE + 1 and got[-1]["id"] == "zzzzz-99999"


def test_deposit_text_cannot_inject_markdown():
    s = D.summary(record("eeeee-55555", title="Evil <img src=x> [link](http://bad) @everyone | table",
                         creators=("@someone",)))
    line = D.deposit_line(s)
    assert "<" not in line and "](" not in line and "@everyone" not in line and "|" not in line
    assert "https://doi.org/10.17613/eeeee-55555" in line
    assert "files restricted" in D.deposit_line(D.summary(record("fffff-66666", public=False)))


class FakeGitHub:
    def __init__(self, issues=()):
        self.issues_ = [dict(i) for i in issues]
        self.calls = []

    def pages(self, path):
        assert "labels=instrument%20deposits" in path and "state=all" in path
        return self.issues_

    def ensure_label(self, name, color="c5def5"):
        self.calls.append(("label", name))

    def create_issue(self, title, body, labels):
        self.calls.append(("create", title, labels))
        self.issues_.append({"number": 7, "state": "open", "body": body})

    def update_issue(self, number, **fields):
        self.calls.append(("update", number, tuple(sorted(fields))))
        self.issues_[0].update(fields)

    def add_comment(self, number, body):
        self.calls.append(("comment", number, body.count("https://doi.org")))


def test_issue_lifecycle():
    one = [D.summary(record("aaaaa-11111"))]
    two = one + [D.summary(record("bbbbb-22222"))]
    gh = FakeGitHub()
    assert D.update_issue(gh, []) == "nothing to review; no issue" and gh.calls == []
    assert D.update_issue(gh, one).startswith("opened")
    assert ("create", D.TITLE, [D.LABEL]) in gh.calls
    gh.calls.clear()
    assert D.update_issue(gh, one) == "1 deposit(s) to review, 0 new" and gh.calls == []  # unchanged: no edit
    assert D.update_issue(gh, two) == "2 deposit(s) to review, 1 new"
    assert gh.calls == [("update", 7, ("body",)), ("comment", 7, 1)]
    gh.calls.clear()
    assert D.update_issue(gh, []) == "nothing to review; closed the issue"
    assert gh.issues_[0]["state"] == "closed"
    gh.calls.clear()
    D.update_issue(gh, one)  # something new: reopened, with a comment
    assert gh.calls == [("update", 7, ("body", "state")), ("comment", 7, 1)] and gh.issues_[0]["state"] == "open"


def test_reviewed_file_is_valid_json():
    data = json.loads((ROOT / "deposits" / "reviewed.json").read_text())
    assert isinstance(data["deposits"], list)
