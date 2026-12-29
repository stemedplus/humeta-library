# Copyright (C) 2026 Julie C. Libarkin
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Contributors are credited only when they agreed, merged by person, and shown on the website."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import jsonschema

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_site as B  # noqa: E402  (also puts the HuMeta Portal's code on the path)
import contributors as C  # noqa: E402
import fetch_contributions as F  # noqa: E402

ORCID = "0000-0002-1825-0097"  # ORCID's own example iD


def library_copy(tmp_path: Path) -> Path:
    lib = tmp_path / "lib"
    shutil.copytree(ROOT, lib, ignore=shutil.ignore_patterns(".git", "_site", ".humeta", "__pycache__", "_*.json"))
    return lib


def suggestion(lib: Path, folder: str, name: str, data: dict) -> None:
    (lib / "suggestions" / folder).mkdir(parents=True, exist_ok=True)
    (lib / "suggestions" / folder / name).write_text(json.dumps(data), encoding="utf-8")


def test_contributors_file_follows_its_schema():
    schema = json.loads((ROOT / "schema" / "contributors.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(json.loads((ROOT / "contributors.json").read_text(encoding="utf-8")), schema)


def test_only_listed_credits_count(tmp_path):
    suggestion(tmp_path, "instruments", "a.json", {"name": "Some Survey", "submitted_at_utc": "2026-12-01T10:00:00Z",
                                                   "credit": {"listed": True, "name": "Ana Ruiz", "orcid": ORCID}})
    suggestion(tmp_path, "instruments", "b.json", {"name": "Other Survey", "credit": {"listed": False}})
    suggestion(tmp_path, "frameworks", "c.json", {"name": "No Credit Theory"})
    found = C.from_suggestions(tmp_path)
    assert [(c["name"], c["type"], c["date"], c["orcid"]) for c in found] == [("Ana Ruiz", "instrument", "2026-12", ORCID)]


def test_people_merge_by_orcid_and_name():
    items = [C.contribution("Ana Ruiz", "https://orcid.org/" + ORCID, "instrument", "A", "2026-10"),
             C.contribution("Ana  Ruiz", "", "feedback", "Feedback on Design", "2026-12"),
             C.contribution("Ben Ode", "not an iD", "correction", "B", "2026-11")]
    people = C.merge(items)
    assert [p["name"] for p in people] == ["Ben Ode", "Ana Ruiz"]  # by surname
    ana = people[1]
    assert ana["orcid"] == ORCID and [c["type"] for c in ana["contributions"]] == ["feedback", "instrument"]
    assert people[0]["orcid"] == ""  # not an ORCID iD, so dropped


def test_feedback_is_credited_only_once_fixed():
    body = 'Feedback text\n\n**Credit:** list Ana Ruiz\n<!-- humeta-credit {"name": "Ana Ruiz", "orcid": "%s"} -->' % ORCID
    base = {"labels": [{"name": "feedback"}], "body": body, "title": "[Design] the button", "closed_at": "2026-12-05T00:00:00Z",
            "html_url": "https://github.com/stemedplus/humeta/issues/1"}
    fixed = dict(base, state="closed", state_reason="completed")
    not_planned = dict(base, state="closed", state_reason="not_planned")
    still_open = dict(base, state="open", state_reason=None)
    no_marker = dict(fixed, body="Feedback text")
    credits = F.feedback_credits([fixed, not_planned, still_open, no_marker])
    assert credits == [{"name": "Ana Ruiz", "orcid": ORCID, "type": "feedback", "what": "Feedback on Design",
                        "date": "2026-12", "link": "https://github.com/stemedplus/humeta/issues/1"}]


def test_analysis_credits_need_listing():
    files = [("u1", {"name": "Rasch", "credit": {"listed": True, "name": "Cy Lee"}}),
             ("u2", {"name": "IRT", "credit": {"listed": False}})]
    assert [c["name"] for c in F.analysis_credits(files)] == ["Cy Lee"]


def test_site_lists_contributors_and_credits_records(tmp_path):
    lib = library_copy(tmp_path)
    library = B.Library.load(lib)
    iid, inst = next(iter(library.instruments.items()))
    suggestion(lib, "instruments", "x.json", {"name": inst["name"], "submitted_at_utc": "2026-11-02T00:00:00Z",
                                              "credit": {"listed": True, "name": "Ana Ruiz", "orcid": ORCID}})
    suggestion(lib, "corrections", "y.json", {"target_kind": "instrument", "target_id": iid, "change": "fix",
                                              "submitted_at_utc": "2026-12-02T00:00:00Z",
                                              "credit": {"listed": True, "name": "Ben Ode"}})
    portal = tmp_path / "_portal_credits.json"
    portal.write_text(json.dumps([{"name": "Ana Ruiz", "orcid": ORCID, "type": "feedback", "what": "Feedback on Design",
                                   "date": "2026-12", "link": "https://github.com/stemedplus/humeta/issues/1"}]), encoding="utf-8")
    manual = json.loads((lib / "contributors.json").read_text(encoding="utf-8"))
    manual["contributors"] = [{"name": "Dee Kay", "contributions": [{"type": "reviewed", "record": f"instruments/{iid}",
                                                                     "what": inst["name"], "date": "2026-12"}]}]
    (lib / "contributors.json").write_text(json.dumps(manual), encoding="utf-8")

    out = tmp_path / "_site"
    assert B.main(["--out", str(out), "--library", str(lib), "--portal-credits", str(portal)]) == 0
    page = (out / "contributors" / "index.html").read_text(encoding="utf-8")
    for text in ("Ana Ruiz", "Ben Ode", "Dee Kay", f"https://orcid.org/{ORCID}", "People (3)",
                 "Tested the portal and reported a problem that was fixed"):
        assert text in page
    record = (out / B.Site.url("instruments", iid) / "index.html").read_text(encoding="utf-8")
    assert "Recommended by:</strong>" in record and "Corrections suggested by:</strong>" in record
    assert "Reviewed by:</strong>" in record and "contributors/#p-" in record
    data = json.loads((out / "data" / "contributors.json").read_text(encoding="utf-8"))
    assert len(data["contributors"]) == 3
    assert 'href="../contributors/"' in (out / "about" / "index.html").read_text(encoding="utf-8")


def test_empty_page_says_how_to_be_listed(tmp_path):
    out = tmp_path / "_site"
    lib = library_copy(tmp_path)
    manual = json.loads((lib / "contributors.json").read_text(encoding="utf-8"))
    manual["contributors"] = []   # nobody listed yet
    (lib / "contributors.json").write_text(json.dumps(manual), encoding="utf-8")
    B.main(["--out", str(out), "--library", str(lib), "--portal-credits", str(tmp_path / "none.json")])
    page = (out / "contributors" / "index.html").read_text(encoding="utf-8")
    assert "No one is listed yet" in page and "How to be listed" in page and "No GitHub account is needed" in page


def test_additions_from_module_7_are_credited(tmp_path):
    lib = tmp_path
    (lib / "suggestions" / "additions").mkdir(parents=True)
    (lib / "suggestions" / "additions" / "a.json").write_text(
        '{"recommendation": "additions", "name": "Drawings data", "submitted_at_utc": "2026-12-12T00:00:00Z",'
        ' "credit": {"name": "Ada Lovelace", "listed": true}}', encoding="utf-8")
    found = C.from_suggestions(lib, lambda kind, data: "")
    assert [(c["name"], c["type"]) for c in found] == [("Ada Lovelace", "additions")]


def test_code_contributions_and_the_first_listed_contributor(tmp_path):
    # The real file: insearcher is listed, and code contributions have their own description.
    people = json.loads((ROOT / "contributors.json").read_text(encoding="utf-8"))["contributors"]
    assert people[0]["name"] == "insearcher" and "orcid" not in people[0]
    assert C.TYPES["code"] == "Contributed code to the HuMeta Portal"
    out = tmp_path / "_site"
    lib = library_copy(tmp_path)
    manual = json.loads((lib / "contributors.json").read_text(encoding="utf-8"))
    manual["contributors"].append({"name": "Dev Example", "contributions": [
        {"type": "code", "what": "Command-line tool", "date": "2026-12", "link": "https://github.com/stemedplus/HuMeta/pull/143"}]})
    (lib / "contributors.json").write_text(json.dumps(manual), encoding="utf-8")
    assert B.main(["--out", str(out), "--library", str(lib), "--portal-credits", str(tmp_path / "none.json")]) == 0
    page = (out / "contributors" / "index.html").read_text(encoding="utf-8")
    assert "insearcher" in page and "Contributed code to the HuMeta Portal" in page and "Contribute on GitHub" in page


PR_BODY = """## What does this change, and why?
Adds the export.

## Credit
<!-- Tick the box to be listed. -->
- [x] List me on the HuMeta Contributors page
Name to show (optional): Shashank S.
"""


def test_ticking_the_box_lists_people():
    pr = {"user": {"login": "shashank-dev", "type": "User"}, "merged_at": "2026-12-20T10:00:00Z", "title": "Add schema.org export",
          "body": PR_BODY, "html_url": "https://github.com/stemedplus/HuMeta/pull/142"}
    unmerged = dict(pr, merged_at=None, html_url="u")
    unticked = dict(pr, body=PR_BODY.replace("[x]", "[ ]"), html_url="t")
    no_name = dict(pr, body=PR_BODY.replace("Shashank S.", ""), html_url="n")
    in_comment = dict(pr, body="<!-- - [x] List me on the HuMeta Contributors page -->", html_url="c")
    bot = dict(pr, user={"login": "dependabot[bot]", "type": "Bot"}, html_url="b")
    report = {"user": {"login": "insearcher"}, "state": "closed", "state_reason": "completed", "closed_at": "2026-12-12T00:00:00Z",
              "title": "Keyboard focus goes into the hidden sidebar", "html_url": "https://github.com/stemedplus/HuMeta/issues/161",
              "body": "### What happened?\n\nFocus...\n\n### Credit\n\n- [X] List me on the HuMeta Contributors page\n\n"
                      "### Name to show (optional)\n\n_No response_"}
    not_fixed = dict(report, state_reason="not_planned", html_url="x")
    credits = F.ticked_credits([pr, unmerged, unticked, no_name, in_comment, bot, report, not_fixed])
    assert credits == [
        {"name": "Shashank S.", "orcid": "", "type": "code", "what": "Add schema.org export", "date": "2026-12",
         "link": "https://github.com/stemedplus/HuMeta/pull/142"},
        {"name": "shashank-dev", "orcid": "", "type": "code", "what": "Add schema.org export", "date": "2026-12", "link": "n"},
        {"name": "insearcher", "orcid": "", "type": "feedback", "what": "Reported: Keyboard focus goes into the hidden sidebar",
         "date": "2026-12", "link": "https://github.com/stemedplus/HuMeta/issues/161"}]


def test_a_contribution_listed_twice_shows_once():
    manual = C.contribution("insearcher", "", "feedback", "Found the focus problem", "2026-12", link="https://x/161")
    auto = C.contribution("insearcher", "", "feedback", "Reported: focus", "2026-12", link="https://x/161")
    people = C.merge([manual, auto])
    assert [c["what"] for c in people[0]["contributions"]] == ["Found the focus problem"]


def test_library_repository_credits_keep_their_kind():
    tick = "\n\n- [x] List me on the HuMeta Contributors page\n"
    closed = {"state": "closed", "state_reason": "completed", "closed_at": "2026-12-20T00:00:00Z", "user": {"login": "ana"}}
    rec = dict(closed, title="Recommend: Grit Scale", labels=[{"name": "recommend instrument"}], body="..." + tick,
               html_url="https://github.com/stemedplus/humeta-library/issues/40")
    fix = dict(closed, title="Fix GCI citation", labels=[{"name": "library correction"}], body=tick, html_url="f")
    bug = dict(closed, title="Search box broken on phones", labels=[], body=tick, html_url="b")
    pr = {"user": {"login": "lee"}, "merged_at": "2026-12-21T00:00:00Z", "title": "Add three response scales",
          "body": tick, "html_url": "p"}
    got = {c["link"]: (c["type"], c["what"]) for c in F.ticked_credits([rec, fix, bug, pr], repo="library")}
    assert got == {"https://github.com/stemedplus/humeta-library/issues/40": ("instrument", "Recommend: Grit Scale"),
                   "f": ("correction", "Fix GCI citation"),
                   "b": ("library", "Reported: Search box broken on phones"),
                   "p": ("library", "Add three response scales")}
    assert C.TYPES["library"] == "Improved the HuMeta library catalogue"
    # the portal's repository is unchanged: a pull request is code
    assert F.ticked_credits([pr])[0]["type"] == "code"
