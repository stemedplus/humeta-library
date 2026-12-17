# Copyright (C) 2026 Julie C. Libarkin
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Library website builds, links work, and item text follows the access rules."""

from __future__ import annotations

import csv
import json
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import unquote

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_site as B  # noqa: E402  (also puts the HuMeta Portal's code on the path)
from oem.library import Library  # noqa: E402


def load() -> Library:
    return Library.load(ROOT)


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    out = tmp_path_factory.mktemp("site") / "_site"
    B.main(["--out", str(out)])
    return out


def test_every_record_has_a_page(site):
    lib = load()
    for iid in lib.instruments:
        assert (site / "instruments" / B.slug(iid) / "index.html").is_file()
    for fid, fw in lib.frameworks.items():
        if fw.get("kind") in ("theory", "lens"):
            assert (site / "frameworks" / B.slug(fid) / "index.html").is_file()
    for cid in lib.constructs:
        assert (site / "constructs" / B.slug(cid) / "index.html").is_file()
    for page in ("index.html", "reference/index.html", "about/index.html", "404.html", "sitemap.xml"):
        assert (site / page).is_file()


def test_page_urls_match_the_app(site):
    """The portal links to record pages by the same address scheme the site uses."""
    from oem import vocab
    iid = next(iter(load().instruments))
    assert vocab.library_page_url("instruments", iid).endswith(B.Site.url("instruments", iid))


def test_published_archive_is_the_library(site, tmp_path):
    import hashlib
    import tarfile
    manifest = json.loads((site / "data" / "library.json").read_text(encoding="utf-8"))
    archive = site / "data" / manifest["archive"]
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == manifest["sha256"]
    with tarfile.open(archive) as tar:
        names = tar.getnames()
        tar.extractall(tmp_path, filter="data")
    assert len(names) == manifest["files"] and all(n.startswith("library/") for n in names)
    assert not any(n.startswith(("library/scripts", "library/site", "library/tests", "library/suggestions")) for n in names)
    published = Library.load(tmp_path / "library")
    assert set(published.instruments) == set(load().instruments)
    assert published.item_files.keys() == load().item_files.keys()


def test_archive_is_reproducible(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    B.main(["--out", str(a)])
    B.main(["--out", str(b)])
    assert (a / "data" / "library.tar.gz").read_bytes() == (b / "data" / "library.tar.gz").read_bytes()


def test_internal_links_resolve(site):
    bad = []
    for page in site.rglob("*.html"):
        if page.name == "404.html":
            continue
        for url in re.findall(r'(?:href|src)="([^"]+)"', page.read_text(encoding="utf-8")):
            if url.startswith(("http", "mailto:", "#")):
                continue
            target = (page.parent / unquote(url.split("#")[0].split("?")[0])).resolve()
            if target.is_dir():
                target = target / "index.html"
            if not target.exists():
                bad.append((str(page.relative_to(site)), url))
    assert not bad, bad[:5]


def test_downloads(site):
    lib = load()
    with (site / "data" / "instruments.csv").open(encoding="utf-8") as f:
        assert len(list(csv.DictReader(f))) == len(lib.instruments)
    with (site / "data" / "evidence.csv").open(encoding="utf-8") as f:
        assert len(list(csv.DictReader(f))) == len(lib.evidence)
    for iid in lib.instruments:
        assert json.loads((site / "data" / "instruments" / f"{iid}.json").read_text(encoding="utf-8"))["id"] == iid
    index = json.loads(re.search(r'<script type="application/json" id="index">(.*?)</script>',
                                 (site / "index.html").read_text(encoding="utf-8"), re.S).group(1))
    assert {r["type"] for r in index} == {"instrument", "theory", "construct"}


def _fake_library(tmp_path, shareable: bool) -> Path:
    """A copy of the library with one instrument whose item text sharing is switched on or off."""
    root = tmp_path / "library"
    shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(".git", "_site", "__pycache__"))
    path = root / "instruments" / "gci.json"
    rec = json.loads(path.read_text(encoding="utf-8"))
    rec["access"]["item_text_shareable"] = shareable
    path.write_text(json.dumps(rec), encoding="utf-8")
    return root


@pytest.mark.parametrize("shareable", [True, False])
def test_item_text_and_images_follow_access(tmp_path, shareable):
    out = tmp_path / "_site"
    B.main(["--out", str(out), "--library", str(_fake_library(tmp_path, shareable))])
    html = (out / "instruments" / "gci" / "index.html").read_text(encoding="utf-8")
    stem = json.loads((ROOT / "items" / "gci" / "gci-v4-2014.json").read_text(encoding="utf-8"))["items"][0]["stem"]
    figures = list((out / "instruments" / "gci" / "figures").glob("*.png")) if (out / "instruments" / "gci" / "figures").exists() else []
    if shareable:
        assert B.h(stem) in html and figures
    else:
        assert B.h(stem) not in html and not figures
        assert "Item text is not republished here" in html


def test_answer_keys_never_shown_without_permission(site):
    lib = load()
    for iid, inst in lib.instruments.items():
        if not inst.get("access", {}).get("answer_key_shareable"):
            html = (site / "instruments" / B.slug(iid) / "index.html").read_text(encoding="utf-8")
            assert ">correct</span>" not in html


def test_instrument_filters(site):
    html = (site / "index.html").read_text(encoding="utf-8")
    for facet in ("itype", "part", "level", "disc"):
        assert f'data-facet="{facet}"' in html
    index = json.loads(re.search(r'id="index">(.*?)</script>', html, re.S).group(1))
    assert all("facets" in r for r in index if r["type"] == "instrument")


def test_compare_page_and_profiles(site):
    html = (site / "compare" / "index.html").read_text(encoding="utf-8")
    lib = load()
    assert html.count("<tr data-") == len(lib.instruments)
    page = (site / "instruments" / "mslq" / "index.html").read_text(encoding="utf-8")
    assert 'id="profile"' in page and "15 values, 0.52 to 0.93; guide &gt; 0.7" in page
    assert (site / "data" / "evidence_profiles.csv").is_file()
    assert 'id="rubric"' in (site / "about" / "index.html").read_text(encoding="utf-8")


def test_recommend_page_and_issue_forms(site):
    import yaml
    page = (site / "recommend" / "index.html").read_text(encoding="utf-8")
    assert "issues/new?template=instrument_submission.yml" in page
    assert "library_correction.yml" in (site / "instruments" / "gci" / "index.html").read_text(encoding="utf-8")
    form = yaml.safe_load((ROOT / ".github" / "ISSUE_TEMPLATE" / "instrument_submission.yml").read_text(encoding="utf-8"))
    ids = {b.get("id") for b in form["body"]}
    required = {b["id"] for b in form["body"] if b.get("validations", {}).get("required")}
    assert required == {"name", "citation", "measures"}
    lib = load()
    for cat in lib.rubric:  # the form's evidence checklist follows the rubric
        block = next(b for b in form["body"] if b.get("id") == f"rubric_{cat['id']}")
        assert [o["label"][0] for o in block["attributes"]["options"]] == [c["id"] for c in cat["criteria"]]
    assert "confirm" in ids
    assert (ROOT / ".github" / "ISSUE_TEMPLATE" / "library_correction.yml").is_file()


def test_commons_deposits(site):
    page = (site / "instruments" / "gci" / "index.html").read_text(encoding="utf-8")
    assert 'id="commons"' in page and "10.17613/wnm5z-00x75" in page
    assert "works.hcommons.org/collections/humetainstrumentlibrary" in (site / "recommend" / "index.html").read_text(encoding="utf-8")
    assert "Join free" in (site / "index.html").read_text(encoding="utf-8")
    import yaml
    form = yaml.safe_load((ROOT / ".github" / "ISSUE_TEMPLATE" / "instrument_submission.yml").read_text(encoding="utf-8"))
    ids = {b.get("id") for b in form["body"]}
    assert {"commons_link", "commons_contents", "rights_holder"} <= ids and "commons_license" not in ids


def test_dataset_pages_and_backlinks(tmp_path):
    out = tmp_path / "site"
    B.main(["--out", str(out), "--datasets", str(ROOT / "tests" / "sample_datasets.json")])
    listing = (out / "datasets" / "index.html").read_text(encoding="utf-8")
    assert "Deposits <span class=\"count\">(2)</span>" in listing and 'href="aaaaa-11111/"' in listing
    page = (out / "datasets" / "aaaaa-11111" / "index.html").read_text(encoding="utf-8")
    assert 'href="../../instruments/gci/"' in page and "made_up_theory" in page and "not in the library yet" in page
    assert 'href="../bbbbb-22222/"' in page  # shares the GCI
    gci = (out / "instruments" / "gci" / "index.html").read_text(encoding="utf-8")
    assert 'href="../../datasets/aaaaa-11111/"' in gci and 'href="../../datasets/bbbbb-22222/"' in gci
    assert json.loads((out / "data" / "datasets.json").read_text(encoding="utf-8"))["datasets"][0]["id"]


def test_no_datasets_still_builds_the_datasets_page(tmp_path):
    out = tmp_path / "site"
    B.main(["--out", str(out), "--datasets", str(tmp_path / "missing.json")])
    assert "No datasets have been deposited" in (out / "datasets" / "index.html").read_text(encoding="utf-8")
    assert json.loads((out / "data" / "datasets.json").read_text(encoding="utf-8"))["datasets"] == []


def test_study_pages_link_datasets_and_library_records(tmp_path):
    out = tmp_path / "site"
    B.main(["--out", str(out), "--datasets", str(ROOT / "tests" / "sample_datasets.json"),
            "--studies", str(ROOT / "tests" / "sample_studies.json")])
    listing = (out / "studies" / "index.html").read_text(encoding="utf-8")
    assert "Registered studies <span class=\"count\">(1)</span>" in listing and 'href="sssss-00001/"' in listing
    page = (out / "studies" / "sssss-00001" / "index.html").read_text(encoding="utf-8")
    assert 'href="../../instruments/gci/"' in page
    assert 'href="../../datasets/aaaaa-11111/"' in page and 'href="../../datasets/bbbbb-22222/"' not in page
    dataset = (out / "datasets" / "aaaaa-11111" / "index.html").read_text(encoding="utf-8")
    assert 'href="../../studies/sssss-00001/"' in dataset
    gci = (out / "instruments" / "gci" / "index.html").read_text(encoding="utf-8")
    assert 'href="../../studies/sssss-00001/"' in gci
    assert json.loads((out / "data" / "studies.json").read_text(encoding="utf-8"))["studies"][0]["id"] == "sssss-00001"


def test_no_studies_still_builds_the_studies_page(tmp_path):
    out = tmp_path / "site"
    B.main(["--out", str(out), "--datasets", str(tmp_path / "missing.json"), "--studies", str(tmp_path / "missing.json")])
    assert "No studies have been registered" in (out / "studies" / "index.html").read_text(encoding="utf-8")
    assert json.loads((out / "data" / "studies.json").read_text(encoding="utf-8"))["studies"] == []


def test_instruments_feed(site):
    import xml.etree.ElementTree as ET
    rss = ET.parse(site / "feeds" / "instruments.xml").getroot()
    items = rss.findall("channel/item")
    assert len(items) == len(load().instruments)
    for item in items:
        link = item.findtext("link")
        assert link.startswith(B.LIBRARY_SITE_URL + "instruments/")
        assert (site / link[len(B.LIBRARY_SITE_URL):] / "index.html").exists()
    assert 'href="feeds/instruments.xml"' in (site / "index.html").read_text(encoding="utf-8")


def test_site_address_is_the_live_one():
    assert B.LIBRARY_SITE_URL == "https://stemedplus.github.io/humeta-library/"


DICTIONARY = ("column,original_header,humeta_variable,label,construct,type,values,item_wording,sensitivity,notes\n"
              "A,ID,participant_id,Study participant ID,Standard variable,identifier,,,quasi_identifier,\n"
              "B,SB_1,sb_fit,I feel I fit in,Belonging,ordinal,1 = No; 2 = Somewhat; 3 = Yes; 4 = Very,I feel I fit in.,none,\n"
              "C,Age,age_years,Age in years,Standard variable,numeric,,,quasi_identifier,\n")


def catalog_index():
    base = {"creators": ["Researcher, A."], "date": "2026-01-01", "licenses": ["CC BY 4.0"], "instruments": [],
            "versions": [], "constructs": ["sense_of_belonging"], "frameworks": [], "keywords": [], "related": []}
    return {"format": "humeta-dataset-index", "fetched": "2026-12-12", "datasets": [
        {**base, "id": "vvvvv-00001", "doi": "10.17613/vvvvv-00001", "url": "https://doi.org/10.17613/vvvvv-00001",
         "title": "Belonging survey A", "files_public": True, "files": ["data.csv", "data-dictionary.csv"],
         "metadata_file": "data-dictionary.csv", "metadata_csv": DICTIONARY,
         "humeta_constructs": [{"label": "Belonging", "construct_id": "sense_of_belonging",
                                "instrument_id": "math-sense-of-belonging"}]},
        {**base, "id": "vvvvv-00002", "doi": "10.17613/vvvvv-00002", "url": "https://doi.org/10.17613/vvvvv-00002",
         "title": "Belonging survey B (documentation)", "files_public": True, "files": ["data-dictionary.csv", "README.md"],
         "related": ["10.17613/vvvvv-00003"], "metadata_file": "data-dictionary.csv",
         "metadata_csv": DICTIONARY.replace("1 = No; 2 = Somewhat; 3 = Yes; 4 = Very", "1 = No; 2 = Yes"),
         "humeta_constructs": [{"label": "Belonging", "construct_id": "sense_of_belonging"}]},
        {**base, "id": "vvvvv-00003", "doi": "10.17613/vvvvv-00003", "url": "https://doi.org/10.17613/vvvvv-00003",
         "title": "Belonging survey B (data)", "files_public": False, "files": [], "metadata_csv": ""},
    ]}


def test_variable_catalog_page_and_data(tmp_path):
    src = tmp_path / "datasets.json"
    src.write_text(json.dumps(catalog_index()), encoding="utf-8")
    out = tmp_path / "site"
    B.main(["--out", str(out), "--datasets", str(src)])
    cat = json.loads((out / "data" / "variables.json").read_text(encoding="utf-8"))
    assert cat["format"] == "humeta-variable-catalog" and len(cat["variables"]) == 6
    assert cat["datasets"]["vvvvv-00002"]["access"] == "request"
    assert cat["datasets"]["vvvvv-00002"]["data_doi"] == "10.17613/vvvvv-00003"
    published = (out / "data" / "datasets.json").read_text(encoding="utf-8")
    assert "metadata_csv" not in published  # the dictionary's text isn't republished
    page = (out / "variables" / "index.html").read_text(encoding="utf-8")
    assert 'id="variables-app"' in page and "../assets/variables.js" in page and "6 variables from 2 datasets" in page
    assert (out / "assets" / "variables.js").exists()
    belonging = (out / "constructs" / "sense-of-belonging" / "index.html").read_text(encoding="utf-8")
    assert "variables/?construct=sense_of_belonging" in belonging
    assert 'href="../variables/"' in (out / "datasets" / "index.html").read_text(encoding="utf-8")


def test_variable_page_script_matches_the_portal(tmp_path):
    """The page's JavaScript makes the same request list as oem/catalog.py."""
    import shutil
    import subprocess
    if not shutil.which("node"):
        pytest.skip("node not installed")
    from oem import catalog as CAT
    from oem.library import Library
    src = tmp_path / "datasets.json"
    src.write_text(json.dumps(catalog_index()), encoding="utf-8")
    out = tmp_path / "site"
    B.main(["--out", str(out), "--datasets", str(src)])
    cat = json.loads((out / "data" / "variables.json").read_text(encoding="utf-8"))
    lib = Library.load()
    keys = [CAT.variable_key(v) for v in CAT.search(cat, construct_id="sense_of_belonging")]
    labels = {"constructs": {c: lib.constructs[c]["label"] for c in lib.constructs},
              "instruments": {i: inst.get("name", i) for i, inst in lib.instruments.items()}}
    py = CAT.request_list(cat, keys, lib)
    script = (f"const C = require({json.dumps(str(out / 'assets' / 'variables.js'))});"
              f"const cat = {json.dumps(cat)}; const req = C.requestList(cat, {json.dumps(keys)}, {json.dumps(labels)});"
              "process.stdout.write(JSON.stringify({req: req, csv: C.requestCsv(req), r: C.requestR(req), md: C.requestMarkdown(req)}));")
    js = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    assert js["req"]["comparability"] == py["comparability"] and len(py["comparability"]) == 2
    assert "Sense of Belonging to Math Scale" in py["comparability"][0]
    assert [d["id"] for d in js["req"]["datasets"]] == [d["id"] for d in py["datasets"]]
    assert js["csv"].replace("\r\n", "\n") == CAT.request_csv(py).replace("\r\n", "\n")
    assert js["r"] == CAT.request_r_script(py) and js["md"] == CAT.request_markdown(py)


def test_every_page_counts_visits_anonymously(tmp_path):
    out = tmp_path / "site"
    B.main(["--out", str(out)])
    page = (out / "index.html").read_text(encoding="utf-8")
    assert 'data-goatcounter="https://humeta.goatcounter.com/count"' in page and "no cookies" in page


def test_instrument_page_links_its_variables_across_datasets(tmp_path):
    src = tmp_path / "datasets.json"
    src.write_text(json.dumps(catalog_index()), encoding="utf-8")
    out = tmp_path / "site"
    B.main(["--out", str(out), "--datasets", str(src)])
    page = next((out / "instruments").glob("*sense-of-belonging*/index.html")).read_text(encoding="utf-8")
    assert "variables/?instrument=math-sense-of-belonging" in page and "Variables in datasets" in page


def test_published_instruments_not_in_the_library_page(tmp_path):
    idx = catalog_index()
    for ds in idx["datasets"][:2]:
        ds["instrument_dois"] = ["10.1177/0013916508318748"]
    idx["datasets"][0]["metadata_csv"] = (
        "column,original_header,humeta_variable,label,construct,type,values,item_wording,sensitivity,instrument,instrument_doi,notes\n"
        "B,NR_1,nr_1,Nature item 1,Nature relatedness,ordinal,,,none,Nature Relatedness Scale,10.1177/0013916508318748,\n")
    src = tmp_path / "datasets.json"
    src.write_text(json.dumps(idx), encoding="utf-8")
    out = tmp_path / "site"
    B.main(["--out", str(out), "--datasets", str(src)])
    page = (out / "instruments" / "published" / "index.html").read_text(encoding="utf-8")
    assert "Nature Relatedness Scale" in page and "2 datasets" in page
    assert "variables/?instrument=doi:10.1177/0013916508318748" in page
    cat = json.loads((out / "data" / "variables.json").read_text(encoding="utf-8"))
    assert any(v["instrument_doi"] == "10.1177/0013916508318748" for v in cat["variables"])


def test_page_script_matches_the_portal_for_doi_instruments(tmp_path):
    import shutil
    import subprocess
    if not shutil.which("node"):
        pytest.skip("node not installed")
    from oem import catalog as CAT
    from oem.library import Library
    lib = Library.load()
    idx = catalog_index()
    idx["datasets"][1]["metadata_csv"] = idx["datasets"][1]["metadata_csv"].replace(
        "notes\n", "instrument,instrument_doi,notes\n").replace(",none,\n", ",none,Belonging Scale,10.1234/b.2019,\n")
    src = tmp_path / "datasets.json"
    src.write_text(json.dumps(idx), encoding="utf-8")
    out = tmp_path / "site"
    B.main(["--out", str(out), "--datasets", str(src)])
    cat = json.loads((out / "data" / "variables.json").read_text(encoding="utf-8"))
    keys = [CAT.variable_key(v) for v in CAT.search(cat, construct_id="sense_of_belonging")]
    labels = {"constructs": {c: lib.constructs[c]["label"] for c in lib.constructs},
              "instruments": {i: inst.get("name", i) for i, inst in lib.instruments.items()}}
    py = CAT.request_list(cat, keys, lib)
    script = (f"const C = require({json.dumps(str(out / 'assets' / 'variables.js'))});"
              f"const r = C.requestList({json.dumps(cat)}, {json.dumps(keys)}, {json.dumps(labels)});"
              "process.stdout.write(JSON.stringify(r.comparability));")
    js = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    assert js == py["comparability"] and any("doi:10.1234/b.2019" in n for n in js)


def _jump_links_land(page: str) -> None:
    nav = re.search(r'<nav class="jump"[^>]*>(.*?)</nav>', page, re.S)
    assert nav, "the card has a row of section links"
    for anchor in re.findall(r'href="#([^"]+)"', nav.group(1)):
        assert f'id="{anchor}"' in page, anchor


def test_instrument_pages_are_cards(site):
    for iid, inst in load().instruments.items():
        page = (site / "instruments" / B.slug(iid) / "index.html").read_text(encoding="utf-8")
        assert '<div class="card-head">' in page and 'class="tag-panel"' in page and 'id="cite"' in page
        _jump_links_land(page)
        # the completeness box invites, never scores
        assert ("Help complete this card" in page) or ("This card is complete" in page)
        assert not re.search(r"\d+ of \d+ sections", page)
        if (inst.get("original_citation") or {}).get("text"):
            assert B.h(inst["original_citation"]["text"]) in page


def test_card_completeness_lists_only_what_is_missing():
    box = B.Site.completeness([("Summary", True, "a summary"), ("Evidence", False, "published results")], "#fix", "Suggest")
    assert "Help complete this card" in box and "published results" in box and "a summary" not in box
    assert "This card is complete" in B.Site.completeness([("Summary", True, "a summary")], "#fix", "Suggest")


def test_apa_names():
    assert B.Site.apa_names(["Example, Rosa", "Sample, Sam"]) == "Example, R., & Sample, S."
    assert B.Site.apa_names(["Libarkin, J. C."]) == "Libarkin, J. C."


#: A registered study as the daily index lists it (scripts/fetch_datasets.py), for the made-up ice cream study
ICE_CREAM_STUDY = {
    "id": "icecr-00001", "doi": "10.17613/icecr-00001", "url": "https://doi.org/10.17613/icecr-00001",
    "title": "Love for Ice Cream among First-Year College Students (made-up example)",
    "creators": ["Example, Rosa", "Sample, Sam"], "date": "2026-12-16", "resource_type": "Other",
    "description": "How much first-year students love ice cream, and which flavors they like.",
    "licenses": ["Creative Commons Attribution 4.0"], "files_public": True, "has_humeta": True,
    "instruments": [], "versions": [], "constructs": [], "frameworks": [], "disciplines": [], "fields": ["education"],
    "education_levels": ["bachelors"], "participant_roles": ["students"], "study_designs": ["cross_sectional"],
    "sample_size": 20, "topic": "Ice cream", "keywords": ["ice cream"], "related": [], "profile_doi": "",
    "humeta_constructs": [{"label": "Love for ice cream"}, {"label": "Favorite ice cream flavors"}],
    "research_questions": "How much do first-year students love ice cream?", "framework_description": "",
    "data_collection_methods": ["survey"], "analysis_methods": ["statistical"], "unit_of_analysis": ["individual"],
    "sampling_procedure": ["convenience"], "locale": [],
    "population_description": "Twenty pretend first-year students at a pretend university.",
    "human_participants": "direct", "human_subjects_review": "exempt", "consent": "informed_consent",
    "consent_for_sharing": "broad_sharing", "identifiability": "deidentified", "access_level": "open",
    "sensitivity_flags": [], "governance_notes": "", "indigenous_data": "no",
}


def test_study_cards(tmp_path):
    bare = {**{k: v for k, v in ICE_CREAM_STUDY.items() if k in ("url", "creators", "date", "licenses", "files_public")},
            "id": "plain-00002", "doi": "", "title": "A study with no HuMeta description", "description": "",
            "has_humeta": False}
    studies = tmp_path / "studies.json"
    studies.write_text(json.dumps({"format": "humeta-study-index", "studies": [ICE_CREAM_STUDY, bare]}), encoding="utf-8")
    out = tmp_path / "site"
    B.main(["--out", str(out), "--datasets", str(tmp_path / "missing.json"), "--studies", str(studies)])
    page = (out / "studies" / "icecr-00001" / "index.html").read_text(encoding="utf-8")
    _jump_links_land(page)
    assert "Made-up example" in page and "Love for ice cream" in page and "Survey or questionnaire" in page
    assert "Twenty pretend first-year students" in page and "Exempt determination" in page
    assert "Example, R., &amp; Sample, S. (2026). <em>Love for Ice Cream" in page
    assert "This card is complete" in page
    short = (out / "studies" / "plain-00002" / "index.html").read_text(encoding="utf-8")
    _jump_links_land(short)
    assert "Describe this study with HuMeta" in short and 'id="responsible"' not in short


ICE_CREAM_DATASET = {
    **ICE_CREAM_STUDY, "id": "icecr-00002", "doi": "10.17613/icecr-00002", "url": "https://doi.org/10.17613/icecr-00002",
    "title": "Love for Ice Cream among First-Year College Students: survey data (made-up example)",
    "description": "Survey answers from 20 pretend first-year students.", "resource_type": "Dataset",
    "files": ["ice-cream-data.csv", "humeta.json", "data-dictionary.csv", "README.md"],
    "metadata_file": "data-dictionary.csv",
    "metadata_csv": (ROOT / "tests" / "ice_cream_data_dictionary.csv").read_text(encoding="utf-8"),
    "score_notes": [{"name": "Love for Ice Cream Scale", "construct": "Love for ice cream",
                     "text": "Mean of items. Item 4 is reverse-scored", "column": "LICS_mean"},
                    {"name": "Favorite ice cream flavors", "construct": "Favorite ice cream flavors",
                     "text": "No overall score (items used separately)", "column": ""}],
}


def test_dictionary_groups_for_the_card():
    groups = {g["group"]: g for g in B.dictionary_groups(ICE_CREAM_DATASET["metadata_csv"], ICE_CREAM_DATASET["score_notes"])}
    standard = list(groups)[-1]  # "Standard columns" (HuMeta's oem/datacard.py names them)
    assert list(groups)[:3] == ["Love for ice cream", "Favorite ice cream flavors", "Ice cream memories"]
    love = groups["Love for ice cream"]
    assert (love["columns"], love["count"]) == ("F–J", 5) and love["answers"] == "1 Strongly disagree … 5 Strongly agree"
    assert love["scores"] == [("lics_mean", "Mean of items. Item 4 is reverse-scored")]
    assert groups["Favorite ice cream flavors"]["answers"] == "Tick box: 1 chosen, 0 not"
    assert groups["Favorite ice cream flavors"]["scores"] == [("", "No overall score (items used separately)")]
    assert groups["Ice cream memories"]["answers"] == "Free text" and groups["Ice cream memories"]["free_text"] == ["ice_cream_memory"]
    assert groups[standard]["columns"] == "D–E"
    assert B.dictionary_groups("name,label\nx,y\n") == []  # not a HuMeta data dictionary: the card lists variables instead


def test_dataset_cards(tmp_path):
    bare = {k: ICE_CREAM_DATASET[k] for k in ("url", "creators", "date", "licenses", "files_public")}
    bare.update(id="plain-00003", doi="", title="A deposit with no HuMeta description", description="", has_humeta=False,
                files=["data.csv"])
    index = tmp_path / "datasets.json"
    index.write_text(json.dumps({"format": "humeta-dataset-index", "datasets": [ICE_CREAM_DATASET, bare]}), encoding="utf-8")
    out = tmp_path / "site"
    B.main(["--out", str(out), "--datasets", str(index), "--studies", str(tmp_path / "none.json")])
    page = (out / "datasets" / "icecr-00002" / "index.html").read_text(encoding="utf-8")
    _jump_links_land(page)
    assert "Made-up example" in page and "What&#x27;s in the data" in page
    assert "<code>lics_mean</code>: Mean of items. Item 4 is reverse-scored" in page and "F–J (5)" in page
    assert "Tick box: 1 chosen, 0 not" in page and "Free-text answers (ice_cream_memory)" in page
    assert "Example, R., &amp; Sample, S. (2026). <em>Love for Ice Cream" in page and "[Data set]" in page
    assert 'id="variables"' in page and "Variables <span class=\"count\">(13)</span>" in page
    assert "This card is complete" in page
    assert 'href="https://humeta.streamlit.app/?module=7&amp;card=icecr-00002"' in page  # Module 7 reads its humeta.json
    short = (out / "datasets" / "plain-00003" / "index.html").read_text(encoding="utf-8")
    _jump_links_land(short)
    assert "Describe this data set with HuMeta" in short and 'id="responsible"' not in short
    assert "Help complete this card" not in short  # the invitation in the card takes its place


def test_a_deposit_missing_only_humeta_json_is_told_so():
    invite = B.Site.describe_invite("data set", ["README.md", "data-dictionary.csv", "data.csv"])
    assert "Add <code>humeta.json</code> to finish this card" in invite and "new version" in invite
    assert "Describe this data set with HuMeta" in B.Site.describe_invite("data set", ["data.csv"])


def test_the_paper_is_at_the_top_of_the_data_card(tmp_path):
    paper = {"doi": "10.1234/made-up.paper", "title": "Loving Ice Cream: A Made-Up Study", "journal": "Journal of Desserts",
             "year": 2026}
    ds = {**ICE_CREAM_DATASET, "papers": [paper], "earlier_versions": ["10.17613/icecr-00000"], "other_related": []}
    index = tmp_path / "datasets.json"
    index.write_text(json.dumps({"format": "humeta-dataset-index", "datasets": [ds]}), encoding="utf-8")
    out = tmp_path / "site"
    B.main(["--out", str(out), "--datasets", str(index), "--studies", str(tmp_path / "none.json")])
    page = (out / "datasets" / "icecr-00002" / "index.html").read_text(encoding="utf-8")
    head = page[:page.index('class="tag-panel"')]
    assert 'Data for the paper <a href="https://doi.org/10.1234/made-up.paper"><cite>Loving Ice Cream' in head
    assert "(Journal of Desserts, 2026)" in head and ">Read the paper</a>" in head
    assert "cite the paper too" in page
    works = page[page.index('id="works"'):]
    assert "Earlier version:" in works and "made-up.paper" not in works  # the paper is at the top, not repeated
    assert "<strong>Standard columns</strong> are the ones HuMeta names the same way" in page
