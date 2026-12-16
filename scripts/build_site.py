# Copyright (C) 2026 Julie C. Libarkin
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build the HuMeta Library website from this repository's records.

The site is static: one page per instrument, theory or lens, and construct,
a reference page for response scales and standard variables, a search page,
and downloads (the library's JSON records and CSV lists). It reads the library
through ``oem.library.Library``, the same reader the HuMeta Portal uses, so
the site and the app always show the same records. That code lives in the
HuMeta Portal repository: clone https://github.com/stemedplus/HuMeta next to this
repository (or set ``HUMETA_DIR`` to a checkout of it). Labels for HuMeta
vocabulary terms come from the profile copy in that checkout.

The site also publishes the library's own files, ``data/library.tar.gz`` with
``data/library.json`` describing it, which is how the HuMeta Portal reads the
library.

Item text, item images and answer keys are published only where the
instrument's ``access`` record allows it, the same rules
``scripts/validate_library.py`` enforces.

    python scripts/build_site.py            # writes _site/
    python scripts/build_site.py --out DIR
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from datetime import date, datetime, timezone
from email.utils import format_datetime
from html import escape
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape as xml_escape

import contributors  # scripts/contributors.py, beside this file

REPO = Path(__file__).resolve().parent.parent


def find_humeta() -> Path:
    """A checkout of the HuMeta Portal: $HUMETA_DIR, or HuMeta/ next to this repository."""
    for candidate in (os.environ.get("HUMETA_DIR"), REPO.parent / "HuMeta", REPO.parent / "humeta"):
        if candidate and (Path(candidate) / "oem" / "library.py").is_file():
            return Path(candidate).resolve()
    raise SystemExit("The site builder uses the HuMeta Portal's code. Clone https://github.com/stemedplus/HuMeta "
                     "next to this repository, or set HUMETA_DIR to a checkout of it.")


HUMETA = find_humeta()
sys.path.insert(0, str(HUMETA))

from oem import catalog as CAT  # noqa: E402
from oem import evidence as EV  # noqa: E402
from oem import instrument_metadata as IM  # noqa: E402
from oem.library import Library  # noqa: E402
from oem.vocab import PORTAL_URL  # noqa: E402

#: This website's address
LIBRARY_SITE_URL = "https://stemedplus.github.io/humeta-library/"
ASSETS = REPO / "site" / "assets"
#: Anonymous, cookie-free page counts (HuMeta's GoatCounter site; the app counts there too, under /app/)
GOATCOUNTER = "https://humeta.goatcounter.com/count"
REPO_URL = "https://github.com/stemedplus/humeta-library"
#: The library's own files, as published in data/library.tar.gz for the HuMeta Portal
DATA_DIRS = ("instruments", "items", "evidence", "schema")
DATA_FILES = ("constructs.json", "frameworks.json", "scales.json", "standard_variables.json",
              "evidence_rubric.json", "LICENSE.md")
COMMONS_URL = "https://stemedplus.hcommons.org/"
COLLECTION_URL = "https://works.hcommons.org/collections/humetainstrumentlibrary/"
STEMEDPLUS_COLLECTION_URL = "https://works.hcommons.org/collections/stemedplus/"
KCWORKS_UPLOAD_URL = "https://works.hcommons.org/uploads/new"
KC_JOIN_URL = "https://support.hcommons.org/profiles/login-and-registration/"
CONTRIBUTE_URL = f"{REPO_URL}/blob/main/CONTRIBUTING.md"
RECOMMEND_URL = f"{REPO_URL}/issues/new?template=instrument_submission.yml"
SIGNUP_URL = "https://github.com/signup"
#: Datasets: the STEMEd+ Commons Library's Data subcollection (see scripts/fetch_datasets.py)
DATA_COLLECTION_URL = "https://works.hcommons.org/collections/stemedplus-data"
DATA_DEPOSIT_URL = "https://works.hcommons.org/uploads/new?community=stemedplus-data"
#: Registered studies: the STEMEd+ Library's Studies subcollection (fetch_datasets.py --kind studies)
STUDIES_COLLECTION_URL = "https://works.hcommons.org/collections/stemedplus-studies"


def correction_url(record_name: str, page_url: str) -> str:
    """GitHub issue form for a correction, with the record filled in."""
    from urllib.parse import quote
    return (f"{REPO_URL}/issues/new?template=library_correction.yml&title={quote('Correction: ' + record_name)}"
            f"&record={quote(record_name + ' (' + page_url + ')')}")

# --------------------------------------------------------------- labels
LABELS = {
    # instrument types and respondents
    "concept_inventory": "Concept inventory", "attitude_beliefs_survey": "Attitude and beliefs survey",
    "self_report_scale": "Self-report scale", "observation_protocol": "Observation protocol",
    "interview_protocol": "Interview protocol", "rubric": "Rubric", "performance_task": "Performance task",
    "community_member": "Community members", "student": "Students", "instructor": "Instructors",
    "observer": "Trained observers", "visitor": "Visitors", "family": "Families",
    # education levels and settings
    "k5": "K–5", "middle_school": "Middle school", "high_school": "High school", "two_year_college": "Two-year college",
    "undergraduate": "Undergraduate", "graduate": "Graduate", "faculty": "Faculty", "k12_teachers": "K–12 teachers",
    "general_public": "General public", "formal_classroom": "Formal classroom", "online_course": "Online course",
    "lab": "Laboratory", "informal_museum": "Museum (informal)", "informal_community": "Community (informal)",
    "out_of_school_program": "Out-of-school program",
    # access
    "open_download": "Free download", "free_registration": "Free with registration",
    "restricted_verified_educators": "Restricted to verified educators", "request_from_developer": "Request from the developer",
    "publisher_permission": "Publisher permission needed", "commercial": "Commercial", "unclear": "Unclear",
    "open_license": "Open license", "public_domain": "Public domain", "written_permission": "Written permission",
    # versions
    "fixed_form": "Fixed form (everyone takes the same items)", "item_bank": "Item bank (users assemble subtests)",
    "likert": "Likert", "multiple_choice": "Multiple choice", "multiple_response": "Multiple response",
    "dichotomous": "Dichotomous", "interval_coding": "Interval coding", "rating_scale": "Rating scale",
    "open_response": "Open response", "mixed": "Mixed", "single_response": "Single response",
    "observation_code": "Observation code",
    "sum_or_mean": "Sum or mean", "percent_correct": "Percent correct",
    "percent_favorable_vs_expert": "Percent favorable (agreement with experts)", "code_frequency": "Code frequency",
    "rubric_levels": "Rubric levels", "irt": "Item response theory (IRT)",
    # dimensions
    "empirical_factor": "Empirical factor", "design_category": "Design category", "coding_category": "Coding category",
    # evidence
    "internal_consistency": "Internal consistency", "test_retest": "Test-retest", "inter_rater": "Inter-rater agreement",
    "factor_structure": "Factor structure", "measurement_invariance": "Measurement invariance", "item_bias": "Item bias (DIF)",
    "response_process": "Response process", "test_content": "Test content",
    "relations_to_other_variables": "Relations to other variables", "item_analysis": "Item analysis", "irt_scaling": "IRT scaling",
    "cronbach_alpha": "Cronbach's alpha", "kr20": "KR-20", "mcdonald_omega": "McDonald's omega", "cohen_kappa": "Cohen's kappa",
    "icc": "ICC", "pearson_r": "Pearson r", "cfa_fit": "CFA fit", "rasch_person_reliability": "Rasch person reliability",
    "rasch_item_reliability": "Rasch item reliability", "rasch_separation": "Rasch separation",
    "mantel_haenszel_dif": "Mantel-Haenszel DIF",
    "published": "Published", "platform_derived": "From a study run through the HuMeta Portal",
    "developer_reported": "Reported by the developer",
    # review
    "draft": "Draft", "community_submitted": "Community submitted", "maintainer_reviewed": "Maintainer reviewed",
    "source_verified": "Source verified", "provisional": "Provisional", "approved": "Approved",
    # frameworks
    "theory": "Theory", "lens": "Theoretical lens", "own": "Your own framework", "exploratory": "Exploratory approach",
    "education": "Education", "social_sciences": "Social sciences", "humanities": "Humanities", "arts": "Arts",
    "exact": "exact match", "close": "close match", "related": "related",
    # construct domains
    "identity_social": "Identity and social", "affective_motivational": "Affective and motivational",
    "environment": "Environment", "epistemological": "Epistemological", "cognitive": "Cognitive",
    "behavioral_strategy": "Behavior and strategy", "instructional_practice": "Instructional practice",
    "discipline_general": "General (any discipline)",
    "instrument": "The instrument", "manual": "Manual or user guide", "paper": "Paper",
    "item_set": "Item set", "link": "Link record", "item_files": "item, image, or scoring files",
    "construct_definition": "Built from a definition of what to measure (no theory named)",
    "practical_need": "Built for a practical or instructional need",
    "not_reported": "Not reported in the sources",
    "sensitive": "Sensitive", "quasi_identifier": "Quasi-identifier", "direct_identifier": "Direct identifier",
}


DEV_SHORT = {"theory": "Theory-based", "construct_definition": "Construct definition", "practical_need": "Practical need",
             "not_reported": "Not reported", "": "Not recorded yet"}
EVID_LABELS = {"reliability": "Has reliability evidence", "validity": "Has validity evidence",
               "multi_sample": "Tested in more than one sample", "independent": "Tested by independent researchers"}

BASIS_HELP = {
    "empirical_factor": "supported by factor analysis",
    "design_category": "a content blueprint, not a validated subscale",
    "coding_category": "a group of observation codes",
}


def label(value: str | None, extra: dict | None = None) -> str:
    if value is None:
        return ""
    if extra and value in extra:
        return extra[value]
    return LABELS.get(value) or value.replace("_", " ").capitalize()


def h(value) -> str:
    return escape("" if value is None else str(value))


def slug(value: str) -> str:
    return value.replace("_", "-")


def doi_link(doi: str | None) -> str:
    return f' <a href="https://doi.org/{h(doi)}">doi:{h(doi)}</a>' if doi else ""


def ext(url: str, text: str | None = None) -> str:
    return (f'<a href="{h(url)}" target="_blank" rel="noopener noreferrer">{h(text or url)}'
            '<span class="vh"> (opens in a new tab)</span></a>')


def status_tag(status: str | None) -> str:
    if not status:
        return ""
    cls = "draft" if status in ("draft", "community_submitted", "provisional") else "ok"
    return f'<span class="tag st {cls}">{h(label(status))}</span>'


#: An empty card section
NOT_YET = '<p class="note">Not recorded yet.</p>'
#: A calculated score's variable name: lics_mean, BuiltSum, total_score ...
SCORE_NAME = re.compile(r"(^|_)(mean|sum|total|score|avg|average|index)$|(sum|score|total|mean)$", re.I)


def _letter_ranges(letters: list[str]) -> str:
    """Spreadsheet column letters as ranges: F, G, H, K -> "F–H, K"."""
    def num(c: str) -> int:
        n = 0
        for ch in c:
            n = n * 26 + ord(ch) - 64
        return n
    nums = sorted({num(x) for x in letters})
    out, start = [], None
    for i, n in enumerate(nums):
        start = n if start is None else start
        if i + 1 == len(nums) or nums[i + 1] != n + 1:
            out.append((start, n))
            start = None

    def letter(n: int) -> str:
        s = ""
        while n:
            n, r = divmod(n - 1, 26)
            s = chr(65 + r) + s
        return s
    return ", ".join(letter(a) if a == b else f"{letter(a)}–{letter(b)}" for a, b in out)


def _answer_summary(values: str) -> str:
    """A group's answer options in a few words: "1 = Strongly disagree; ...; 5 = Strongly agree" -> "1 Strongly disagree
    … 5 Strongly agree"; a tick box as such."""
    codes = [p.strip() for p in values.split(";") if p.strip()]
    pairs = [c.split("=", 1) for c in codes]
    if all(len(p) == 2 for p in pairs):
        labels = {p[0].strip(): p[1].strip() for p in pairs}
        if set(labels) == {"0", "1"}:
            return "Tick box: 1 chosen, 0 not"
        if len(pairs) > 3:
            return f"{pairs[0][0].strip()} {pairs[0][1].strip()} … {pairs[-1][0].strip()} {pairs[-1][1].strip()}"
    return values if len(values) <= 120 else values[:117] + "…"


def dictionary_groups(text: str, score_notes: list[dict] | None = None) -> list[dict]:
    """The "What's in the data" table of a data card, from a HuMeta data dictionary (Module 7's data-dictionary.csv):
    one entry per group of columns, in file order, with its columns, answer options and calculated scores. A file in
    another shape gives [], and the card shows its Variables list instead.

    Each entry: group, columns (letters as ranges, or a count), count, answers, scores [(variable, how)], free_text
    (variables), identifying (variables)."""
    reader = csv.DictReader(io.StringIO((text or "").lstrip("﻿")))
    if "humeta_variable" not in {(f or "").strip().lower() for f in reader.fieldnames or []}:
        return []
    notes = score_notes or []
    by_column = {(n.get("column") or "").lower(): n for n in notes if n.get("column")}
    by_construct = {(n.get("construct") or "").lower(): n for n in notes}
    groups: dict[str, dict] = {}
    for raw in reader:
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        var = r.get("humeta_variable")
        if not var:
            continue
        name = r.get("construct") or ""
        common = not name or name.lower() == "standard variable"
        g = groups.setdefault("" if common else name, {"group": "Common columns" if common else name, "letters": [], "count": 0,
                                                      "values": [], "types": [], "labels": [], "scores": [],
                                                      "free_text": [], "identifying": []})
        note = by_column.get(var.lower()) or by_column.get((r.get("original_header") or "").lower())
        if note or (not common and SCORE_NAME.search(var)):
            g["scores"].append((var, (note or by_construct.get(name.lower()) or {}).get("text", "")))
            continue
        if re.fullmatch(r"[A-Z]{1,3}", r.get("column") or ""):
            g["letters"].append(r["column"])
        g["count"] += 1
        g["values"].append(r.get("values") or "")
        g["types"].append((r.get("type") or "").lower())
        g["labels"].append(r.get("label") or var)
        if g["types"][-1] in ("text", "string", "free_text") and not common:
            g["free_text"].append(var)
        if (r.get("sensitivity") or "none").lower() not in ("none", ""):
            g["identifying"].append(var)
    out = []
    for key, g in groups.items():
        values = {v for v in g["values"] if v}
        if not key:
            answers = "; ".join(g["labels"])
        elif len(values) == 1:
            answers = _answer_summary(values.pop())
        elif not values and set(g["types"]) <= {"text", "string", "free_text"}:
            answers = "Free text"
        elif not values and set(g["types"]) <= {"numeric", "integer", "decimal"}:
            answers = "Numbers"
        else:
            answers = "Varies by column" if values else ""
        if not g["scores"] and key:
            none = by_construct.get(key.lower())
            g["scores"] = [("", none["text"])] if none and not none.get("column") else []
        out.append({"group": g["group"], "columns": _letter_ranges(g["letters"]) if g["letters"] else "",
                    "count": g["count"], "answers": answers, "scores": g["scores"],
                    "free_text": g["free_text"], "identifying": g["identifying"]})
    out.sort(key=lambda g: g["group"] == "Common columns")  # the study's own groups first
    return out


# ---------------------------------------------------------------- site
class Site:
    def __init__(self, lib: Library, out: Path, vocab: dict[str, dict[str, str]], datasets: dict | None = None,
                 studies: dict | None = None, people: list[dict] | None = None):
        self.lib = lib
        #: Credited contributors (scripts/contributors.py), each with their contributions
        self.people: list[dict] = list(people or [])
        self.credits_by_page = contributors.by_record(self.people)
        self.out = out
        self.vocab = vocab
        #: The dataset index from scripts/fetch_datasets.py (empty if none was fetched)
        self.dataset_index = datasets or {"format": "humeta-dataset-index", "datasets": []}
        self.datasets: list[dict] = list(self.dataset_index.get("datasets") or [])
        # Each deposit's data dictionary or codebook (read by fetch_datasets.py) becomes its variables; the text itself
        # is not published. Then every deposit's variables make the variable catalog (metadata only; oem/catalog.py).
        for ds in self.datasets:
            text = ds.pop("metadata_csv", None)
            if text is not None:
                ds["variables"] = CAT.read_metadata_csv(text)
                ds["groups"] = dictionary_groups(text, ds.get("score_notes"))
        # a published instrument linked by DOI that has since been added to the Library: link the datasets to it
        self.doi_to_instrument = CAT.library_dois(lib)
        for ds in self.datasets:
            for doi in ds.get("instrument_dois") or []:
                iid = self.doi_to_instrument.get(doi)
                if iid and iid not in (ds.get("instruments") or []):
                    ds.setdefault("instruments", []).append(iid)
        self.catalog = CAT.build_catalog(self.dataset_index, lib)
        #: The study index from scripts/fetch_datasets.py --kind studies (empty if none was fetched)
        self.study_index = studies or {"format": "humeta-study-index", "studies": []}
        for st in self.study_index.get("studies") or []:
            st.pop("metadata_csv", None)
        self.studies: list[dict] = list(self.study_index.get("studies") or [])
        from oem import profile as P
        self.profile = P.load()
        self.disciplines = vocab.get("discipline", {})
        self.pages: list[str] = []
        self.today = date.today().isoformat()

    # ---------- urls (relative to the site root)
    @staticmethod
    def url(kind: str, rid: str) -> str:
        return f"{kind}/{slug(rid)}/"

    def disc(self, d: str) -> str:
        return self.disciplines.get(d) or label(d)

    def term(self, vocabulary: str, term_id: str | None) -> str:
        """Label of a HuMeta vocabulary term."""
        return self.vocab.get(vocabulary, {}).get(term_id or "", "") or label(term_id)

    # ---------- page frame
    def write_page(self, rel: str, title: str, body: str, description: str = "", depth: int | None = None) -> None:
        depth = rel.count("/") if depth is None else depth
        root = "../" * depth
        canonical = LIBRARY_SITE_URL + rel
        portal = (f'<li>{ext(PORTAL_URL, "HuMeta Portal")}: describe a study, plan its measures, and export its metadata</li>'
                  if PORTAL_URL else
                  f'<li>HuMeta Portal: describe a study, plan its measures, and export its metadata ({ext(REPO_URL, "on GitHub")})</li>')
        page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{h(title)}{"" if rel == "" else " · HuMeta Library"}</title>
<meta name="description" content="{h(description or 'Research instruments, theories, and constructs for education, social science, and humanities research.')}">
<link rel="canonical" href="{h(canonical)}">
<link rel="stylesheet" href="{root}assets/style.css">
<link rel="stylesheet" href="{root}assets/stemedplus-theme.css">
<link rel="alternate" type="application/rss+xml" title="HuMeta Library: instruments" href="{root}feeds/instruments.xml">
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<div class="sp-bar"><div class="sp-in"><a class="sp-logo" href="https://stemedplus.org/"><img src="{root}assets/stemedplus-commons-logo-white.png" alt="STEMEd+ Commons home" width="263" height="91"></a><input type="checkbox" id="sp-menu-toggle" class="sp-toggle"><label for="sp-menu-toggle" class="sp-burger"><span class="sp-burger-icon" aria-hidden="true"></span>Menu</label><nav class="sp-nav" aria-label="STEMEd+ Commons"><ul class="sp-top"><li class="sp-has"><a href="https://stemedplus.org/stemed-features/">Features</a><svg class="sp-chev" width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="M1.5 4L6 8L10.5 4" stroke="currentColor" stroke-width="1.5"/></svg><ul class="sp-sub"><li><a href="https://works.hcommons.org/collections/stemedplus/records?q=&amp;l=list&amp;p=1&amp;s=10&amp;sort=newest">STEMEd+ Library</a></li><li><a href="https://stemedplus.org/sites/">STEMEd+ Sites</a></li><li><a href="https://stemedplus.profile.hcommons.org/members/">STEMEd+ Members</a></li><li><a href="https://stemedplus.org/stemed-groups/">STEMEd+ Groups</a></li></ul></li><li class="sp-has"><a href="https://stemedplus.org/stemed-resources/">Resources</a><svg class="sp-chev" width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="M1.5 4L6 8L10.5 4" stroke="currentColor" stroke-width="1.5"/></svg><ul class="sp-sub"><li><a href="https://stemedplus.org/stemed-commons-frequently-asked-questions/">STEMEd+ Commons FAQ</a></li><li><a href="https://theseekershub.stemedplus.org/">The Seekers’ Hub: A Job Board</a></li><li><a href="https://stemedplus.github.io/stemed-funding/">Find Funding</a></li><li><a href="https://stemedplus.github.io/STEMEd-Digest/">STEMEd+ Digest</a></li><li><a href="https://stemedplus.github.io/stem-ed-research-programs/">STEMEd+ Graduate Programs</a></li><li><a href="https://stemedplus.github.io/stemed-conferences/">STEMEd+ Conferences</a></li><li><a href="https://stemedplus.github.io/stemed-professional-learning/">Professional Learning: K-12, Informal Education</a></li><li><a href="https://stemedplus.github.io/stemed-faculty-development/">STEMEd+ Faculty Development</a></li><li><a href="https://stemedplus.github.io/stemed-deadlines/">STEMEd+ Deadlines</a></li></ul></li><li class="sp-has"><a href="https://stemedplus.org/about/">Learn More</a><svg class="sp-chev" width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="M1.5 4L6 8L10.5 4" stroke="currentColor" stroke-width="1.5"/></svg><ul class="sp-sub"><li><a href="https://stemedplus.org/about/">About</a></li><li><a href="https://stemedplus.org/learn-more/">Governance</a></li><li><a href="https://stemedplus.org/vision-research/">Vision &amp; Research</a></li><li><a href="https://support.hcommons.org/">Help &amp; Support</a></li></ul></li><li><a href="https://stemedplus.org/collaborate/">Partner with Us</a></li><li><a href="https://stemedplus.org/contact-us/">Contact Us</a></li><li><a href="https://stemedplus.org/join-stemed/">Join STEMEd+</a></li><li><a href="https://stemedplus.org/stemed-commons-frequently-asked-questions/">Get Started &amp; FAQs</a></li></ul></nav><a class="sp-login" href="https://stemedplus.org/wp-login.php">Log in</a></div></div>
<div class="sp-notice" role="note" style="background:#fff7dc;border-bottom:1px solid #e8d9a0;color:#33301f;font:15px/1.5 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif"><div style="max-width:1100px;margin:0 auto;padding:10px 20px"><strong>Under construction.</strong> These resources are currently being built out. We do not scrape the web; instead, we use public RSS feeds and APIs, or request permission where public feeds do not exist. Thank you for your patience! <a href="https://github.com/stemedplus/humeta-library/issues/new?template=instrument_submission.yml" style="color:#014704;font-weight:600">Suggest a resource</a>.</div></div>
<header class="top"><div class="wrap">
<a class="brand" href="{root}">HuMeta Library</a>
<nav aria-label="Library sections"><a href="{root}#instrument">Instruments</a> <a href="{root}#theory">Theories and lenses</a> <a href="{root}#construct">Constructs</a> <a href="{root}studies/">Studies</a> <a href="{root}datasets/">Datasets</a> <a href="{root}variables/">Find variables</a> <a href="{root}compare/">Compare instruments</a> <a href="{root}reference/">Scales and variables</a> <a href="{root}about/">About</a> <a href="{root}contributors/">Contributors</a> <a class="navbtn" href="{root}recommend/">Recommend an instrument</a></nav>
</div></header>
<div class="wrap top-join">{self.join_box("top")}</div>
<main id="main" class="wrap">
{body}
</main>
<footer><div class="wrap">
<p>Library records are licensed <a href="{REPO_URL}/blob/main/LICENSE.md">CC BY-SA 4.0</a>; item text carries the license shown on each instrument. Built {self.today} from the <a href="{REPO_URL}">humeta-library repository</a>. Visits are counted anonymously with {ext("https://www.goatcounter.com/help/privacy", "GoatCounter")}: no cookies, no personal data.</p>
{self.join_box("bottom")}
<h2><a href="{COMMONS_URL}">More from STEMEd+ Commons</a></h2>
<ul>
{portal}
<li>{ext("https://stemedplus.github.io/stemed-deadlines/", "STEMEd+ Deadlines")}: every STEMEd+ deadline in one page and one calendar</li>
<li>{ext("https://stemedplus.github.io/stemed-conferences/", "STEMEd+ Conferences")}: meetings, proposal deadlines, and travel support for STEM+ education</li>
<li>{ext("https://stemedplus.github.io/STEMEd-Digest/", "STEMEd+ Digest")}: new journal articles, preprints, and dissertations</li>
<li>{ext("https://stemedplus.github.io/stemed-funding/", "STEMEd+ Funding")}: open calls and deadlines for STEM+ education</li>
<li>{ext("https://stemedplus.github.io/stem-ed-research-programs/", "STEM+ Education Research Graduate Programs")}: where to study STEM+ education research</li>
<li>{ext("https://stemedplus.github.io/stemed-jobs/", "STEMEd+ Jobs")}: positions in STEM+ education</li>
<li>{ext("https://stemedplus.github.io/stemed-professional-development/", "STEMEd+ Professional Development")}: national programs for K-12 teachers, informal educators, college faculty and instructors, and graduate students and postdocs</li>
</ul>
</div></footer>
<script src="{root}assets/site.js"></script>
<script data-goatcounter="{GOATCOUNTER}" async src="https://gc.zgo.at/count.js"></script>
<footer class="sp-footer"><div class="sp-fin"><p><strong>This site is part of <a href="https://stemedplus.org/">STEMEd+ Commons</a>, a Commons within <a href="https://hcommons.org/">Knowledge Commons</a>. STEMEd+ Commons brings together STEM+ education communities to collectively build research insights and teaching innovations across disciplines. As an open access platform, STEMEd+ Commons helps ensure STEM+ education research and practice is accessible for all people, in all communities. This material is based upon work supported by the National Science Foundation under grants </strong><a href="https://www.nsf.gov/awardsearch/show-award/?AWD_ID=2226271">OAC-2226271</a><strong>, </strong><a href="https://www.nsf.gov/awardsearch/show-award/?AWD_ID=2321946">DRL-2321946</a><strong>, </strong><a href="https://www.nsf.gov/awardsearch/show-award/?AWD_ID=2531819">OAC-2531819</a> and by Michigan State University through the <a href="https://research.msu.edu/find-funding/msu-funding-opportunities/jenison-support">Jenison Fund</a>.</p></div></footer>
</body>
</html>
"""
        path = self.out / rel / "index.html" if not rel.endswith(".html") else self.out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(page, encoding="utf-8")
        if not rel.endswith(".html"):
            self.pages.append(rel)

    @staticmethod
    def join_box(where: str) -> str:
        """The STEMEd+ Commons invitation shown at the top and bottom of every page."""
        return (f'<div class="join join-{where}" role="note"><p><strong>The HuMeta Library is part of STEMEd+ Commons.</strong> '
                f'Join free to deposit instruments in the {ext(COLLECTION_URL, "HuMeta Instrument Library collection")}, share '
                f'your work in the {ext(STEMEDPLUS_COLLECTION_URL, "STEMEd+ collection")}, follow new work, and connect with '
                'STEM+ education researchers. You can sign in with GitHub, Google, ORCID, or your institution.</p>'
                f'<p>{ext(COMMONS_URL, "Visit STEMEd+ Commons")} · {ext(KC_JOIN_URL, "How to join")}</p></div>')

    def recommend_note(self, what: str, name: str = "", page: str = "") -> str:
        fix = ext(correction_url(name, LIBRARY_SITE_URL + page), "Suggest a correction") if name else \
            ext(f"{REPO_URL}/issues/new?template=library_correction.yml", "Suggest a correction")
        return (f'<p class="note">Spot a mistake or something missing in this {what}? {fix} (a short form on GitHub; a free '
                f'account is needed). Suggestions are reviewed before they are added.</p>')

    # ---------- relationships
    def construct_instruments(self, cid: str) -> list[tuple[dict, list[str]]]:
        """(instrument, [dimension names]) for instruments measuring the construct."""
        found = []
        for inst in self.lib.instruments.values():
            dims = [d["name"] for d in inst.get("dimensions", []) if cid in d.get("construct_ids", [])]
            if cid in inst.get("construct_ids", []) or dims:
                found.append((inst, dims))
        return sorted(found, key=lambda x: x[0]["name"].lower())

    def construct_frameworks(self, cid: str) -> list[tuple[dict, dict]]:
        found = []
        for fw in self.lib.frameworks.values():
            for c in fw.get("constructs", []):
                if c.get("shared_construct_id") == cid:
                    found.append((fw, c))
        return sorted(found, key=lambda x: x[0]["label"].lower())

    def clink(self, cid: str, root: str) -> str:
        c = self.lib.constructs.get(cid)
        return f'<a href="{root}{self.url("constructs", cid)}">{h(c["label"])}</a>' if c else h(cid)

    # ---------- instruments
    # ---------- cards: the shared layout of instrument, study, and dataset pages
    @staticmethod
    def card_header(crumb: str, title: str, byline: str, badges: list[tuple[str, str]],
                    buttons: list[tuple[str, str, bool]], flag: str = "") -> str:
        """Title block: breadcrumb, an optional flag (such as "Made-up example"), byline, fact badges, and buttons
        (href, text, primary). Badge values are HTML; empty badges are left out."""
        badge_html = "".join(f'<span class="badge"><strong>{h(k)}</strong> {v}</span>' for k, v in badges if v)
        button_html = "".join(f'<a class="btn{"" if primary else " secondary"}" href="{h(href)}">{h(text)}</a>'
                              for href, text, primary in buttons)
        return (f'{crumb}<div class="card-head"><div class="card-title">'
                + (f'<p class="card-flag">{h(flag)}</p>' if flag else "")
                + f'<h1>{h(title)}</h1>'
                + (f'<p class="byline">{h(byline)}</p>' if byline else "")
                + (f'<div class="badges">{badge_html}</div>' if badge_html else "")
                + f'</div><div class="card-actions">{button_html}</div></div>')

    @staticmethod
    def tag_panel(groups: list[tuple[str, list[str]]]) -> str:
        """The tag panel under the title: (heading, chips as HTML) for each group; empty groups are left out."""
        cols = [f'<div><h2 class="tag-h">{h(name)}</h2><div class="tag-chips">'
                + "".join(f'<span class="tag-chip">{c}</span>' for c in chips) + "</div></div>"
                for name, chips in groups if chips]
        return f'<div class="tag-panel">{"".join(cols)}</div>' if cols else ""

    @staticmethod
    def jump_row(links: list[tuple[str, str]]) -> str:
        """The row of section links (anchor, text): one page, so every section stays searchable and prints whole."""
        return ('<nav class="jump" aria-label="On this page">'
                + "".join(f'<a href="#{h(a)}">{h(t)}</a>' for a, t in links) + "</nav>")

    @staticmethod
    def card_body(main: list[str], aside: list[str]) -> str:
        return (f'<div class="card-body"><div class="card-main">{"".join(main)}</div>'
                f'<aside class="card-side">{"".join(aside)}</aside></div>')

    @staticmethod
    def side_box(title: str, body: str) -> str:
        return f'<section class="side-box"><h2>{h(title)}</h2>{body}</section>' if body else ""

    @staticmethod
    def completeness(checks: list[tuple[str, bool, str]], action_href: str, action_text: str) -> str:
        """An invitation, never a score: (section, filled in?, what would fill it) for each section of the card.
        Lists what is still missing; when nothing is, says so briefly."""
        missing = [(name, how) for name, ok, how in checks if not ok]
        if not missing:
            return ('<section class="side-box complete"><h2>This card is complete</h2><p class="note">Every section is filled '
                    f'in. Something out of date? <a href="{h(action_href)}">{h(action_text)}</a>.</p></section>')
        items = "".join(f'<li><strong>{h(name)}</strong>: {h(how)}</li>' for name, how in missing)
        return (f'<section class="side-box invite"><h2>Help complete this card</h2><p class="note">Still missing:</p>'
                f'<ul>{items}</ul><a class="btn secondary block" href="{h(action_href)}">{h(action_text)}</a></section>')

    @staticmethod
    def cite_box(text: str) -> str:
        return (f'<h2 id="cite">How to cite</h2><p class="cite-box">{text}</p>' if text
                else '<h2 id="cite">How to cite</h2><p class="note">No citation recorded yet.</p>')

    @staticmethod
    def apa_names(creators: list[str]) -> str:
        """Creators as an APA reference lists them, from "Family, Given" names: "Family, G., & Family, G."."""
        names = []
        for c in creators:
            family, _, given = str(c).partition(",")
            initials = " ".join(p[0] + "." for p in given.replace(".", " ").split() if p)
            names.append(f"{family.strip()}, {initials}" if initials else family.strip())
        if len(names) > 1:
            return ", ".join(names[:-1]) + ", & " + names[-1]
        return names[0] if names else ""

    def instrument_page(self, inst: dict) -> None:
        root = "../../"
        iid = inst["id"]
        access = inst.get("access", {})
        review = inst.get("review", {})
        mapping = inst.get("construct_mapping", {})
        text_ok = bool(access.get("item_text_shareable"))
        key_ok = bool(access.get("answer_key_shareable"))
        title = inst["name"] + (f" ({inst['acronym']})" if inst.get("acronym") else "")
        oc = inst.get("original_citation") or {}
        year = (re.search(r"\((\d{4})", oc.get("text") or "") or [None, ""])[1]
        developers = "; ".join(d.get("name", "") for d in inst.get("developers") or [] if d.get("name"))
        versions = inst.get("versions", [])
        page = self.url("instruments", iid)
        fix = correction_url(title, LIBRARY_SITE_URL + page)
        method = inst.get("data_collection_method") or IM.DATA_COLLECTION_METHOD.get(inst.get("instrument_type"))
        facts = [("Disciplines", ", ".join(self.disc(d) for d in inst.get("disciplines", []))),
                 ("Variable prefix", f'<code>{h(inst.get("variable_prefix"))}</code>')]
        related = [r for r in inst.get("related_instrument_ids", []) if r in self.lib.instruments]
        if related:
            facts.append(("Related instruments", ", ".join(
                f'<a href="{root}{self.url("instruments", r)}">{h(self.lib.instruments[r]["name"])}</a>' for r in related)))
        including = sorted((i for i in self.lib.instruments.values() if inst["id"] in (i.get("related_instrument_ids") or [])
                            and i["id"] != inst["id"]), key=lambda i: i["name"].lower())
        if including:  # contributed surveys that include this instrument's items: the studies that used it are linked
            facts.append(("Included in", ", ".join(
                f'<a href="{root}{self.url("instruments", i["id"])}">{h(i["name"])}</a>' for i in including)))
        n_vars = sum(1 for v in self.catalog["variables"] if v["instrument_id"] == inst["id"])
        if n_vars:
            facts.append(("Variables in datasets", f'<a href="{root}variables/?instrument={h(inst["id"])}">{n_vars} '
                                                    f'variable{"s" if n_vars != 1 else ""} across datasets</a>'))
        ev = self.lib.evidence_for(iid)
        cons = inst.get("construct_ids", [])
        studies, datasets = self.studies_with("instruments", iid), self.datasets_with("instruments", iid)
        files = [(vid, rec) for (i, vid), rec in self.lib.item_files.items() if i == iid]
        head = [self.card_header(
            f'<p class="crumb"><a href="{root}#instrument">Instruments</a></p>', title,
            " · ".join(x for x in (developers, year) if x),
            [("Type", h(label(inst.get("instrument_type")))), ("Review", status_tag(review.get("status"))),
             ("Versions", str(len(versions)) if versions else ""), ("Access", h(label(access.get("access_type"))))],
            [("#access", "How to get it", True), ("#cite", "Cite", False)]),
            self.tag_panel([
                ("What it measures", [self.clink(c, root) for c in cons]),
                ("Who it's for", [h(self.term("participant_role", r)) for r in inst.get("participants", [])]
                 + [h(self.term("education_level", x)) for x in inst.get("education_levels", [])]),
                ("How it collects data", ([h(self.term("data_collection_method", method))] if method else [])
                 + [h(self.term("learning_environment", x)) for x in inst.get("settings", [])])]),
            self.jump_row([("about", "About"), ("evidence", f"Evidence ({len(ev)})"), ("access", "How to get it")]
                          + ([("versions", f"Versions ({len(versions)})")] if versions else [])
                          + ([("items", "Items")] if files else [])
                          + ([("used", f"Used in ({len(studies) + len(datasets)})")] if studies or datasets else [])
                          + [("cite", "Cite")])]
        aside = [self.completeness(
            [("Description", bool(inst.get("description")), "a short description of what it is and what it's for"),
             ("What it measures", bool(cons), "the constructs it measures"),
             ("Who it's for", bool(inst.get("participants") or inst.get("education_levels")), "who answers it, and at what level"),
             ("How it was developed", bool(inst.get("development")), "the theory or definition it was built from"),
             ("Evidence", bool(ev), "published reliability or validity results"),
             ("How to get it", bool(access.get("access_type")) and access.get("access_type") != "unclear",
              "where to get it and on what terms"),
             ("How to cite", bool(oc.get("text")), "the original publication")],
            fix, "Suggest an addition or correction"),
            self.side_box("At a glance", self.facts(facts, raw_keys={"Variable prefix", "Related instruments", "Included in",
                                                                     "Variables in datasets"}))]
        parts = [f'<h2 id="about">About</h2><p class="lead">{h(inst.get("description"))}</p>']

        # how it was developed
        dev = inst.get("development") or {}
        parts.append('<h2 id="development">How it was developed</h2>')
        if dev:
            txt = h(label(dev.get("basis")))
            fws = [f'<a href="{root}{self.url("frameworks", f)}">{h(self.lib.frameworks[f]["label"])}</a>'
                   for f in dev.get("framework_ids", []) if f in self.lib.frameworks]
            if fws:
                txt += ": " + ", ".join(fws)
            if dev.get("theory_named"):
                txt += (", " if fws else ": ") + h(dev["theory_named"])
            parts.append(f"<p>{txt}.</p>" + (f'<p class="note">{h(dev["notes"])}</p>' if dev.get("notes") else ""))
        else:
            parts.append('<p>Not recorded yet.</p>')
        parts.append('<p class="note">A theory is not required: many instruments are built from a clear definition of what '
                     'to measure. What matters for choosing one is the evidence below.</p>')

        # evidence profile
        parts.append(self.evidence_profile(inst, root))

        # what it measures
        parts.append('<h2 id="measures">What it measures</h2>')
        cons = inst.get("construct_ids", [])
        parts.append("<p>" + (", ".join(self.clink(c, root) for c in cons) or "No constructs recorded yet.") + "</p>")
        if mapping:
            parts.append(f'<p class="note">Construct mapping: <strong>{h(label(mapping.get("status")))}</strong>. {h(mapping.get("note"))}</p>')

        # access
        parts.append('<h2 id="access">How to get it</h2>')
        acc = [("Access", label(access.get("access_type"))), ("Terms", access.get("terms_summary"))]
        links = []
        if access.get("download_url"):
            links.append(ext(access["download_url"], "Download from the source"))
        if access.get("terms_url"):
            links.append(ext(access["terms_url"], "Terms of use"))
        if links:
            acc.append(("Links", " · ".join(links)))
        basis = access.get("item_text_basis") or {}
        if text_ok:
            txt = "May be republished"
            if basis:
                txt += f': {h(basis.get("license") or label(basis.get("basis")))}'
            acc.append(("Item text", txt))
        else:
            acc.append(("Item text", "Not republished here; get it from the source"))
        acc.append(("Answer key", "Shared here" if key_ok else "Not shared here"))
        parts.append(self.facts(acc, raw_keys={"Links", "Item text"}))
        if basis.get("evidence"):
            parts.append(f'<details><summary>Basis for republishing item text</summary><p>{h(basis["evidence"])}</p>'
                         + (f'<p>Granted by {h(basis["granted_by"])}, {h(basis.get("granted_on"))}.</p>' if basis.get("granted_by") else "")
                         + "</details>")

        # STEMEd+ Commons deposits
        parts.append(self.commons_section(inst, root))

        # versions
        if versions:
            parts.append('<h2 id="versions">Versions</h2>')
            rows = []
            for v in versions:
                rf = v.get("response_format", {}) or {}
                fmt = label(rf.get("type"))
                if rf.get("scale_points"):
                    fmt += f", {rf['scale_points']} points"
                if rf.get("anchors"):
                    fmt += f" ({rf['anchors']})"
                if rf.get("notes"):
                    fmt += f". {rf['notes']}"
                sc = v.get("scoring", {}) or {}
                scoring = label(sc.get("method")) + (f". {sc['notes']}" if sc.get("notes") else "")
                items = v.get("item_count")
                if v.get("form_type") == "item_bank" and v.get("subtest_length"):
                    items = f"{items} in the pool; subtests of {v['subtest_length']}"
                cite = v.get("citation") or {}
                rows.append([h(v.get("label")), h(v.get("language")), h(v.get("year")), h(items),
                             h(label(v.get("form_type")) if v.get("form_type") else ""),
                             h(fmt), h(scoring), h(v.get("administration_minutes")),
                             h(cite.get("text")) + doi_link(cite.get("doi"))])
            parts.append(self.table(["Version", "Language", "Year", "Items", "Form", "Response format", "Scoring",
                                     "Minutes", "Citation"], rows, cls="wide"))

        # dimensions
        dims = inst.get("dimensions", [])
        if dims:
            parts.append('<h2 id="dimensions">Subscales and dimensions</h2>')
            parts.append('<p class="note">The basis says why each dimension exists: '
                         + "; ".join(f"<strong>{h(label(k))}</strong>: {h(v)}" for k, v in BASIS_HELP.items()) + ".</p>")
            rows = [[h(d.get("name")), h(label(d.get("basis"))),
                     ", ".join(self.clink(c, root) for c in d.get("construct_ids", [])), h(d.get("item_count"))]
                    for d in dims]
            parts.append(self.table(["Dimension", "Basis", "Constructs", "Items"], rows))

        # evidence
        parts.append('<h2 id="evidence">Reliability and validity evidence</h2>')
        if ev:
            vlabels = {v["version_id"]: v.get("label", v["version_id"]) for v in versions}
            dlabels = {d["dimension_id"]: d["name"] for d in dims}
            rows = []
            for e in sorted(ev, key=lambda e: (e.get("version_id", ""), dlabels.get(e.get("dimension_id"), ""))):
                st = e.get("statistic", {})
                val = st.get("value")
                stat = label(st.get("name")) + (f" = {val}" if val is not None else "")
                if st.get("notes"):
                    stat += f". {st['notes']}"
                sm = e.get("sample", {})
                sample = ", ".join(x for x in [f"n = {sm['n']}" if sm.get("n") else "n not recorded",
                                               self.term("education_level", sm.get("education_level")) if sm.get("education_level")
                                               else ", ".join(self.term("participant_role", x) for x in sm.get("participants", [])),
                                               sm.get("country") or ""] if x)
                if sm.get("description"):
                    sample += f". {sm['description']}"
                src = e.get("source", {})
                rows.append([h(vlabels.get(e.get("version_id"), e.get("version_id"))),
                             h(dlabels.get(e.get("dimension_id"), "Whole instrument")),
                             h(label(e.get("evidence_type"))), h(stat), h(sample),
                             h(label(src.get("kind"))) + ": " + h(src.get("citation")) + doi_link(src.get("doi")),
                             status_tag((e.get("review") or {}).get("status"))])
            parts.append('<p class="note">Each row is one result, for one version, in one sample. An adapted version is not '
                         'automatically as reliable as the original, so compare samples before relying on a value.</p>')
            parts.append(self.table(["Version", "Part", "Evidence", "Result", "Sample", "Source", "Review"], rows, cls="wide"))
        else:
            parts.append("<p>No evidence records yet.</p>")

        # items
        if files:
            parts.append('<h2 id="items">Items</h2>')
            for vid, rec in sorted(files):
                vlabel = next((v.get("label", vid) for v in versions if v["version_id"] == vid), vid)
                parts.append(self.items_block(inst, vid, vlabel, rec, text_ok, key_ok))

        if studies or datasets:
            parts.append('<div id="used">' + self.studies_section(studies, root, "this instrument")
                         + self.datasets_section(datasets, root, "this instrument") + "</div>")
        # review and sources
        if review.get("needs_check"):
            parts.append('<h2 id="open">Open questions</h2><p class="note">Things a reviewer still needs to check in this record.</p><ul>'
                         + "".join(f"<li>{h(q)}</li>" for q in review["needs_check"]) + "</ul>")
        parts.append(self.cite_box((h(oc["text"]) + doi_link(oc.get("doi")) + (f' {ext(oc["url"], "Link")}' if oc.get("url") else ""))
                                   if oc.get("text") else ""))
        parts.append('<p class="note">Cite the original publication when you use the instrument; cite a version\'s own '
                     'publication (under Versions) when you used that version.</p>')
        parts.append('<h2 id="sources">Sources</h2>')
        if inst.get("metadata_code"):
            parts.append(f'<p><strong>HuMeta metadata code:</strong> <code>{h(inst["metadata_code"])}</code> '
                         '<span class="note">(the measure part of Construct_Measure_Item_Target codes; never changes)</span></p>')
        idents = inst.get("identifiers") or {}
        if idents:
            names = {"psyctests": "APA PsycTests", "zis": "ZIS (GESIS)", "open_test_archive": "Open Test Archive (ZPID)",
                     "fdz_bildung": "FDZ Bildung (DIPF)", "loinc": "LOINC", "eric": "ERIC", "physport": "PhysPort",
                     "chiral": "CHIRAL", "edinstruments": "edinstruments.org (AIR)"}
            items = "".join(f"<li>{ext(r['url'], names.get(r['registry'], r['registry']) + (': ' + r['id'] if r.get('id') else ''))}</li>"
                            for r in idents.get("records", []))
            status = ("Registries checked" if idents.get("status") == "verified"
                      else "Not yet checked against all registries") + (f" ({h(idents['checked'])})" if idents.get("checked") else "")
            parts.append(f"<p><strong>Also registered or catalogued in:</strong> <span class=\"note\">{status}.</span></p>"
                         + (f"<ul>{items}</ul>" if items else "<p class=\"note\">No records found yet.</p>"))
        if inst.get("info_sources"):
            parts.append("<p><strong>Information drawn from:</strong></p><ul>"
                         + "".join(f"<li>{ext(u)}</li>" for u in inst["info_sources"]) + "</ul>")
        parts.append(self.record_footer("instrument record", f"data/instruments/{iid}.json", root,
                                         extra=(f' · <a href="{root}data/evidence/{iid}.json">Evidence (JSON)</a>' if ev else "")
                                         + f' · <a href="{root}data/datacite/{iid}.json">DataCite metadata (JSON)</a>',
                                         name=title, page=page))
        ld = json.dumps(IM.to_schema_org(self.lib, iid, self.profile), ensure_ascii=False).replace("</", "<\\/")
        parts.append(f'<script type="application/ld+json">{ld}</script>')
        self.write_page(page, title, "".join(head) + self.card_body(parts, aside), inst.get("description", ""))

    def items_block(self, inst: dict, vid: str, vlabel: str, rec: dict, text_ok: bool, key_ok: bool) -> str:
        iid = inst["id"]
        items = rec.get("items", [])
        out = [f'<h3>{h(vlabel)} <span class="count">({len(items)} items)</span></h3>']
        if rec.get("source"):
            out.append(f'<p class="note">{h(rec["source"])}</p>')
        has_text = text_ok and any(i.get("stem") for i in items)
        if not has_text:
            rows = [[h(i.get("number")), f'<code>{h(i["item_id"])}</code>', h(label(i.get("response_type"))),
                     h(self.derived(i))] for i in items]
            out.append('<p class="note">Item text is not republished here. The crosswalk lists each item by its stable ID, '
                       'so items line up across versions.</p>')
            out.append(self.table(["No.", "Item ID", "Response type", "Derived from"], rows))
            return "\n".join(out)
        lic = (inst.get("access", {}).get("item_text_basis") or {}).get("license")
        if lic:
            out.append(f'<p class="note">Item text license: {h(lic)}.'
                       + ("" if key_ok else " The answer key is not shared here.") + "</p>")
        out.append(f'<details class="items"><summary>Show all {len(items)} items</summary><ol class="items">')
        fig_dir = Path(rec["_dir"])
        for i in items:
            li = [f'<li id="{h(vid)}-{h(i["item_id"])}"><p class="num">{h(i.get("number"))} '
                  f'<span class="note">({h(label(i.get("response_type")))}; <code>{h(i["item_id"])}</code>)</span></p>']
            if i.get("stem"):
                li.append(f'<p>{h(i["stem"])}</p>')
            for f in i.get("figures", []):
                src = self.copy_figure(iid, fig_dir, f["path"])
                if src:
                    li.append(f'<figure><img src="{h(src)}" alt="{h(f.get("caption") or "Item figure")}" loading="lazy">'
                              + (f'<figcaption>{h(f["caption"])}</figcaption>' if f.get("caption") else "") + "</figure>")
            if i.get("options"):
                pics = any(o.get("image") for o in i["options"])
                li.append(f'<ul class="opts{" pics" if pics else ""}">')
                for o in i["options"]:
                    body = h(o.get("text", ""))
                    if o.get("image"):
                        src = self.copy_figure(iid, fig_dir, o["image"])
                        if src:
                            body += f'<img src="{h(src)}" alt="Option {h(o["label"])}" loading="lazy">'
                    mark = ' <span class="tag ok">correct</span>' if key_ok and o.get("is_correct") else ""
                    li.append(f'<li><span class="ol">{h(o["label"])}.</span> {body}{mark}</li>')
                li.append("</ul>")
            if self.derived(i):
                li.append(f'<p class="note">{h(self.derived(i))}</p>')
            if i.get("notes"):
                li.append(f'<p class="note">Note: {h(i["notes"])}</p>')
            li.append("</li>")
            out.append("".join(li))
        out.append("</ol></details>")
        return "\n".join(out)

    @staticmethod
    def derived(item: dict) -> str:
        d = item.get("derived_from")
        if not d:
            return ""
        return f"From {d['item_id']} ({d['relation'].replace('_', ' ')})" + (f": {d['notes']}" if d.get("notes") else "")

    def copy_figure(self, iid: str, src_dir: Path, rel: str) -> str | None:
        """Copy an item image (only for instruments whose item text is shareable); return its URL from the page."""
        if not self.lib.item_text_allowed(iid):
            return None
        src = (src_dir / rel).resolve()
        if not src.is_file() or src_dir.resolve() not in src.parents:
            return None
        dest = self.out / "instruments" / slug(iid) / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            shutil.copyfile(src, dest)
        return rel

    # ---------- STEMEd+ Commons
    def commons_section(self, inst: dict, root: str) -> str:
        recs = inst.get("commons_records") or []
        out = ['<h2 id="commons">On STEMEd+ Commons</h2>']
        if recs:
            items = []
            for r in recs:
                kinds = {"instrument": "instrument", "manual": "manual", "paper": "paper", "item_files": "item files",
                         "scoring": "scoring files", "other": "other files"}
                bits = [("Holds: " + ", ".join(kinds.get(c, c) for c in r["contents"])) if r.get("contents")
                        else h(label(r.get("kind")))]
                if r.get("license"):
                    bits.append(h(r["license"]))
                if r.get("in_stemedplus_collection"):
                    bits.append("in the HuMeta Instrument Library collection")
                items.append(f'<li>{ext(r["url"], r.get("label") or r["url"])}<span class="note"> ({"; ".join(bits)})</span></li>')
            out.append("<ul>" + "".join(items) + "</ul>")
        else:
            out.append("<p>Nothing deposited yet.</p>")
        out.append(f'<p class="note">Developers and users can make one deposit holding the instrument, its manual, item and scoring files, and a '
                   f'paper in the '
                   f'{ext(COLLECTION_URL, "HuMeta Instrument Library collection")} of the STEMEd+ Commons Library: it gets a DOI, a Creative Commons '
                   f'license you choose, and a link from this page. <a href="{root}recommend/#deposit">How to deposit</a>.</p>')
        return "\n".join(out)

    # ---------- evidence profile
    def evidence_profile(self, inst: dict, root: str) -> str:
        prof = EV.profile(self.lib, inst["id"])
        out = ['<h2 id="profile">Evidence profile</h2>',
               f'<p class="note">Checked against the library\'s <a href="{root}about/#rubric">reliability and validity rubric</a>. '
               'A criterion counts when the evidence was gathered; for statistics, reported values are shown next to the rubric\'s '
               'guide value, not judged against it. Criteria come from the evidence records below or a reviewer\'s checklist.</p>']
        chips = []
        for kind in ("reliability", "validity", "item_writing"):
            got, total = prof.coverage(kind)
            if total:
                chips.append(f'<span class="chip {"ok" if got else "none"}"><strong>{got} of {total}</strong> '
                             f'{h(EV.KIND_LABELS[kind].lower())} categories</span>')
        chips.append(f'<span class="chip">{prof.samples} sample{"s" if prof.samples != 1 else ""}</span>')
        chips.append(f'<span class="chip {"ok" if prof.independent else "none"}">{prof.independent} independent '
                     f'record{"s" if prof.independent != 1 else ""}</span>')
        out.append('<div class="chips">' + "".join(chips) + "</div>")
        terms = IM.measurement_evidence(self.lib, inst["id"])
        out.append('<p class="note">In HuMeta\'s measurement evidence terms: '
                   + (", ".join(h(self.term("measurement_evidence", t)) for t in terms) or "none recorded yet")
                   + '. These are the terms a dataset\'s HuMeta record uses, so the two can be compared.</p>')
        if prof.flags:
            out.append('<div class="cautions"><p><strong>Cautions</strong></p><ul>'
                       + "".join(f"<li>{h(f)}</li>" for f in prof.flags) + "</ul></div>")
        rows = []
        for cat in prof.categories:
            if not cat.applies:
                continue
            met = [c for c in cat.criteria if c.status != "none"]
            if met:
                items = []
                for c in met:
                    mark = {"met": "✓", "partly": "◐", "not_met": "✗"}[c.status]
                    word = {"met": "met", "partly": "partly met", "not_met": "not met"}[c.status]
                    items.append(f'<li class="{c.status}"><span aria-hidden="true">{mark}</span><span class="vh">{word}: </span> '
                                 f'<strong>{h(c.id)}.</strong> {h(c.label)}'
                                 + (f'<span class="note"> ({h(c.detail)})</span>' if c.detail else "") + "</li>")
                cell = '<ul class="crit">' + "".join(items) + "</ul>"
            else:
                cell = '<span class="note">Not reported</span>'
            rows.append([f'<strong>{h(cat.numeral)}.</strong> {h(cat.label)}', h(EV.KIND_LABELS[cat.kind]), cell])
        out.append(self.table(["Category", "Kind", "Criteria with evidence"], rows, cls="profile"))
        review = inst.get("rubric_review") or {}
        if review:
            names = {c["id"]: f'{c["numeral"]}. {c["label"]}' for c in self.lib.rubric}
            first = next(iter(review.values()))
            items = "".join(f'<li><strong>{h(names.get(cat, cat))}</strong> ({h(", ".join(r.get("criteria", [])))}): '
                            f'{h(r.get("notes", ""))} <span class="note">Source: {h(r.get("source"))}</span></li>'
                            for cat, r in review.items())
            out.append(f'<details><summary>Rubric review: sources and notes</summary><ul>{items}</ul>'
                       f'<p class="note">{h(first.get("reviewed_by", ""))}{", " + h(first["reviewed_on"]) if first.get("reviewed_on") else ""}.</p></details>')
        if prof.other_reliability:
            out.append('<p class="note">Also recorded, outside the rubric: '
                       + "; ".join(f'{h(label(e["evidence_type"]))} ({h(e["statistic"].get("notes") or e["statistic"].get("value"))})'
                                   for e in prof.other_reliability) + ".</p>")
        return "\n".join(out)

    def recommend_page(self) -> None:
        root = "../"
        example = next((i for i in self.lib.instruments.values() if i.get("rubric_review")), None)
        parts = ['<h1>Recommend an instrument</h1>',
                 '<p class="lead">Know a research instrument that should be in the library? Two steps: deposit it on STEMEd+ '
                 'Commons, then tell us about it.</p>',
                 '<h2 id="deposit">Step 1. Deposit it in the HuMeta Instrument Library collection</h2>',
                 f'<p>Make <strong>one deposit</strong> in {ext(COLLECTION_URL, "the HuMeta Instrument Library collection")} of the STEMEd+ Commons '
                 'Library that holds everything about the instrument, each as a separate file: the instrument itself, its '
                 'manual or user guide, item, image, or scoring files, and a paper about it if you may share it. The deposit gets '
                 'a DOI and a permanent home, its Library page links to it, and it reaches the STEMEd+ community.</p><ol>'
                 f'<li>Sign in to the STEMEd+ Commons Library, or join free ({ext(KC_JOIN_URL, "how to join")}); you can use GitHub, Google, '
                 'ORCID, or your institution\'s login.</li>'
                 f'<li>Start a {ext(KCWORKS_UPLOAD_URL, "new upload")} and add all the files to it.</li>'
                 '<li>For the resource type, choose <strong>Text document → Other</strong> (the library has no type for research '
                 'instruments). Add <strong>research instrument</strong> as a keyword, and begin the description with what it is, '
                 'e.g. "A 21-item concept inventory measuring understanding of climate change processes."</li>'
                 '<li>In the <strong>Collections &amp; Access</strong> box, add the <strong>HuMeta Instrument Library</strong> collection (part of STEMEd+). A '
                 'collection admin approves it.</li>'
                 '<li>Choose a <strong>license</strong>. For an instrument, CC BY 4.0 lets others use, translate, and adapt it with '
                 'credit; CC BY-SA asks that adaptations be shared the same way; licenses with <strong>No Derivatives (ND)</strong> '
                 'forbid translations and adaptations. An open license on the instrument itself also lets the library show its '
                 'items.</li></ol>'
                 '<p><strong>One license covers every file in the deposit.</strong> If a publisher holds the rights to a paper '
                 'about the instrument, leave the paper out and list it under the deposit\'s related works (with its DOI) '
                 'instead.</p>'
                 '<p class="note">Only deposit what you have the right to share. If you are not the instrument\'s developer, or '
                 'a publisher holds the rights, deposit a link record or a version of the paper you are allowed to post instead, '
                 'and do not put a new license on someone else\'s instrument.</p>',
                 '<h2>Step 2. Tell us about it</h2>',
                 f'<p><a class="btn" href="{h(RECOMMEND_URL)}" target="_blank" rel="noopener noreferrer">Open the recommendation '
                 'form<span class="vh"> (opens in a new tab)</span></a></p>',
                 '<p>Paste the link to your deposit. Only three things are required: the instrument\'s name, where it was '
                 'published, and what it measures.</p>',
                 f'<p class="note">The form is on GitHub, so you need a free GitHub account ({ext(SIGNUP_URL, "sign up")}). '
                 'Submissions are public; do not include item text unless the instrument\'s license allows it.</p>',
                 '<h2>What counts</h2><ul>'
                 '<li><strong>Any instrument with a clear account of what it measures.</strong> It does not need a theory behind '
                 'it, and it does not need complete evidence: the library shows what evidence exists so researchers can judge '
                 'for themselves.</li>'
                 '<li>Concept inventories and knowledge tests, attitude and belief surveys, self-report scales, observation '
                 'protocols, interview protocols, and rubrics, in education, the social sciences, and the humanities.</li>'
                 '<li>New versions, translations, or adaptations of instruments already in the library are welcome too.</li></ul>',
                 f'<h2>Helpful extras</h2><p>The form also asks, optionally, how the instrument was developed, how to get it, and '
                 f'which parts of the library\'s <a href="{root}about/#rubric">reliability and validity rubric</a> the developers '
                 'or later studies addressed, with citations. Leave out anything you are not sure about; a maintainer checks '
                 'the sources and fills in the rest.</p>'
                 + (f'<p class="note">For an example of a complete record, see the <a href="{root}{self.url("instruments", example["id"])}">'
                    f'{h(example["name"])}</a>.</p>' if example else ""),
                 '<h2>What happens next</h2><ol><li>A maintainer checks the citation and sources.</li>'
                 '<li>They add the instrument to the library as a <strong>Draft</strong> record, with its evidence profile.</li>'
                 '<li>Experts in the field review it over time; corrections are always welcome.</li></ol>',
                 '<h2>Fixing an existing record</h2><p>Use the <strong>Suggest a correction</strong> link at the bottom of any '
                 'instrument, theory, or construct page. The form opens with the record already filled in.</p>']
        self.write_page("recommend/", "Recommend an instrument", "\n".join(parts),
                        "Recommend a research instrument for the HuMeta Library.")

    def compare_page(self) -> None:
        root = "../"
        cats = [c for c in self.lib.rubric]
        head = ["Instrument"] + [f'{c["numeral"]}' for c in cats] + ["Samples", "Independent", "Cautions"]
        rows = []
        for inst in sorted(self.lib.instruments.values(), key=lambda i: i["name"].lower()):
            prof = EV.profile(self.lib, inst["id"])
            cells = [f'<a href="{root}{self.url("instruments", inst["id"])}">{h(inst["name"])}</a>'
                     f'<span class="sub">{h(label(inst.get("instrument_type")))} · '
                     f'{h(DEV_SHORT[(inst.get("development") or {}).get("basis", "")])}</span>']
            for cat in prof.categories:
                if not cat.applies:
                    cells.append('<span class="na" title="Does not apply">–</span>')
                    continue
                letters = cat.met_letters
                partly = any(c.status in ("partly", "not_met") for c in cat.criteria)
                if letters:
                    cells.append(f'<span class="cell {"partly" if partly else "met"}" title="{h(cat.label)}: criteria '
                                 f'{h(", ".join(letters))}{" (some values below threshold)" if partly else ""}">'
                                 f'{"All" if len(letters) == len(cat.criteria) and len(letters) > 3 else h("".join(letters))}</span>')
                else:
                    cells.append(f'<span class="cell none" title="{h(cat.label)}: not reported"><span class="vh">not reported</span></span>')
            cells += [str(prof.samples), str(prof.independent), str(len(prof.flags))]
            rel, val = prof.coverage("reliability"), prof.coverage("validity")
            rows.append((cells, {"rel": rel[0], "val": val[0], "samples": prof.samples, "ind": prof.independent,
                                 "name": inst["name"].lower()}))
        tips = [None] + [c["label"] for c in cats] + ["Distinct samples in the evidence records",
                                                     "Evidence records by researchers other than the developers",
                                                     "Number of cautions on the instrument page"]
        th = "".join(f'<th scope="col"{" title=" + chr(34) + h(t) + chr(34) if t else ""}>{h(x)}</th>'
                     for x, t in zip(head, tips))
        body = "".join("<tr " + " ".join(f'data-{k}="{h(v)}"' for k, v in meta.items()) + ">"
                       + "".join(f"<td>{c}</td>" for c in cells) + "</tr>" for cells, meta in rows)
        legend = "".join(f'<li><strong>{h(c["numeral"])}</strong> {h(c["label"])}</li>' for c in cats)
        parts = ['<h1>Compare instruments</h1>',
                 '<p class="lead">Which kinds of reliability and validity evidence each instrument has, checked against the '
                 f'library\'s <a href="{root}about/#rubric">rubric</a>{" (by " + h(json.loads((self.lib.root / "evidence_rubric.json").read_text(encoding="utf-8")).get("credit", "")) + ")" if json.loads((self.lib.root / "evidence_rubric.json").read_text(encoding="utf-8")).get("credit") else ""}. Letters are the rubric criteria with evidence; a '
                 'blank cell means nothing is recorded yet.</p>',
                 '<p class="note">The library does not combine these into one score: a missing category may mean the work '
                 'was never done, or only that it has not been entered yet. Open an instrument to see the evidence itself.</p>',
                 '<div class="bar"><label for="sort">Sort by</label> <select id="sort"><option value="name">Name</option>'
                 '<option value="val">Validity categories with evidence</option><option value="rel">Reliability categories with evidence</option>'
                 '<option value="samples">Number of samples</option><option value="ind">Independent records</option></select></div>',
                 '<p class="note scroll-hint">On a narrow screen, scroll the table sideways to see every column.</p>',
                 f'<div class="tbl compare"><table id="compare"><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>',
                 f'<p>Know an instrument that is missing? <a href="{root}recommend/">Recommend it</a>.</p>',
                 f'<h2>Rubric categories</h2><ol class="legend">{legend}</ol>',
                 f'<p class="dl">Download: <a href="{root}data/evidence_profiles.csv">Evidence profiles (CSV)</a> · '
                 f'<a href="{root}data/evidence_rubric.json">Rubric (JSON)</a></p>']
        self.write_page("compare/", "Compare instruments", "\n".join(parts))

    # ---------- frameworks
    def framework_page(self, fw: dict) -> None:
        root = "../../"
        fid = fw["id"]
        cons = {c["id"]: c for c in fw.get("constructs", [])}
        parts = [f'<p class="crumb"><a href="{root}#theory">Theories and lenses</a></p>',
                 f'<h1>{h(fw["label"])}</h1>',
                 '<div class="tags">' + f'<span class="tag k">{h(label(fw.get("kind")))}</span>'
                 + "".join(f'<span class="tag k">{h(label(f))}</span>' for f in fw.get("fields", []))
                 + status_tag(fw.get("status")) + "</div>",
                 f'<p class="lead">{h(fw.get("description"))}</p>']
        if fw.get("status") == "draft":
            parts.append('<p class="note">Draft: the description, constructs, relationships, and links to shared constructs '
                         'still need review by experts in the field.</p>')
        if fw.get("citation") or fw.get("doi"):
            cite = f'<p><strong>Key source:</strong> {h(fw.get("citation"))}{doi_link(fw.get("doi"))}</p>'
            if fw.get("citation_status") == "added":
                cite += '<p class="note">This citation was added by maintainers and still needs a reviewer to confirm it.</p>'
            parts.append(cite)
        if fw.get("disciplines"):
            parts.append(self.facts([("Widely used in", ", ".join(self.disc(d) for d in fw["disciplines"]))]))
        parts.append('<h2 id="constructs">Constructs</h2>')
        if cons:
            rows = []
            for c in cons.values():
                shared = c.get("shared_construct_id")
                rows.append([h(c["label"]),
                             (self.clink(shared, root) + f' <span class="note">({h(label(c.get("shared_construct_match")))})</span>')
                             if shared else '<span class="note">No shared construct yet</span>'])
            parts.append(self.table(["Construct in this theory", "Shared construct"], rows))
        else:
            parts.append("<p>A lens or approach: researchers describe the constructs and ideas they draw from it.</p>")
        if fw.get("paths"):
            parts.append('<h2 id="paths">Expected relationships</h2><ul class="paths">')
            for p in fw["paths"]:
                a = cons.get(p["from"], {}).get("label", p["from"])
                b = cons.get(p["to"], {}).get("label", p["to"])
                parts.append(f'<li>{h(a)} <span aria-hidden="true">→</span><span class="vh"> to </span> {h(b)}'
                             + (f'<span class="note">: {h(p.get("relationship"))}</span>' if p.get("relationship") else "") + "</li>")
            parts.append("</ul>")
        built = sorted((i for i in self.lib.instruments.values()
                        if fid in (i.get("development") or {}).get("framework_ids", [])), key=lambda i: i["name"].lower())
        if built:
            parts.append('<h2 id="built">Instruments built on this theory</h2><ul>'
                         + "".join(f'<li><a href="{root}{self.url("instruments", i["id"])}">{h(i["name"])}</a></li>' for i in built)
                         + "</ul>")
        insts: dict[str, dict] = {}
        for c in cons.values():
            if c.get("shared_construct_id"):
                for inst, _ in self.construct_instruments(c["shared_construct_id"]):
                    insts[inst["id"]] = inst
        if insts:
            parts.append('<h2 id="instruments">Instruments that measure its constructs</h2><p class="note">Candidates only: '
                         'check that an instrument fits how this theory defines the construct.</p><ul>'
                         + "".join(f'<li><a href="{root}{self.url("instruments", i)}">{h(insts[i]["name"])}</a></li>'
                                   for i in sorted(insts, key=lambda k: insts[k]["name"].lower())) + "</ul>")
        parts.append(self.studies_section(self.studies_with("frameworks", fid), root, "this theory"))
        parts.append(self.datasets_section(self.datasets_with("frameworks", fid), root, "this theory"))
        parts.append(self.record_footer("theory record", "data/frameworks.json", root, name=fw["label"],
                                         page=self.url("frameworks", fid)))
        self.write_page(self.url("frameworks", fid), fw["label"], "\n".join(parts), fw.get("description", ""))

    # ---------- constructs
    @staticmethod
    def naming_text(c: dict) -> str:
        """Where the construct's name comes from: ERIC, ICPSR, or its first published use (HTML)."""
        n = c["naming"]
        status = {"needs_check": " (proposed; to be confirmed by the governance committee)",
                  "verified": "", "unresolved": ""}[n["status"]]
        if n["authority"] == "eric":
            text = "ERIC Thesaurus descriptor " + ext(n["url"], n["term"])
        elif n["authority"] == "icpsr":
            text = "ICPSR Subject Thesaurus term " + ext(n["url"], n["term"])
        elif n["status"] == "unresolved":
            text = "Provisional: no ERIC or ICPSR term means exactly this, and its first published use is not yet identified"
        else:
            source = h(n["citation"]) + (" " + ext(n["url"], "Link") if n.get("url") else "")
            text = f"First published use ({n['year']}): {source}"
        note = f'<br><span class="note">{h(n["note"])}</span>' if n.get("note") else ""
        return text + h(status) + note

    def construct_page(self, c: dict) -> None:
        root = "../../"
        cid = c["id"]
        parts = [f'<p class="crumb"><a href="{root}#construct">Constructs</a></p>',
                 f'<h1>{h(c["label"])}</h1>',
                 f'<div class="tags"><span class="tag k">{h(label(c.get("domain")))}</span></div>',
                 f'<p class="lead">{h(c.get("definition"))}</p>']
        facts = [("Official name", self.naming_text(c))] if c.get("naming") else []
        if c.get("synonyms"):
            facts.append(("Also called", ", ".join(c["synonyms"])))
        if c.get("broader"):
            b = c["broader"] if isinstance(c["broader"], list) else [c["broader"]]
            facts.append(("Broader", ", ".join(self.clink(x, root) for x in b)))
        if c.get("eric"):
            facts.append(("ERIC descriptors", ", ".join(c["eric"])))
        if facts:
            parts.append(self.facts(facts, raw_keys={"Broader", "Official name"}))
        insts = self.construct_instruments(cid)
        parts.append('<h2 id="instruments">Instruments</h2>')
        if insts:
            parts.append("<ul>" + "".join(
                f'<li><a href="{root}{self.url("instruments", i["id"])}">{h(i["name"])}</a>'
                + (f'<span class="note">: {h(", ".join(dims))}</span>' if dims else "") + "</li>" for i, dims in insts) + "</ul>")
        else:
            parts.append("<p>No instruments in the library measure this construct yet.</p>")
        fws = self.construct_frameworks(cid)
        parts.append('<h2 id="theories">Theories that use it</h2>')
        if fws:
            parts.append("<ul>" + "".join(
                f'<li><a href="{root}{self.url("frameworks", f["id"])}">{h(f["label"])}</a>'
                f'<span class="note">: as “{h(fc["label"])}” ({h(label(fc.get("shared_construct_match")))})</span></li>'
                for f, fc in fws) + "</ul>")
        else:
            parts.append("<p>No theories in the library are linked to this construct yet.</p>")
        parts.append(self.studies_section(self.studies_with("constructs", cid), root, "this construct"))
        parts.append(self.datasets_section(self.datasets_with("constructs", cid), root, "this construct"))
        n_vars = sum(1 for v in self.catalog["variables"] if v["construct_id"] == cid)
        if n_vars:
            parts.append(f'<p><a class="btn secondary" href="{root}variables/?construct={h(cid)}">Find its {n_vars} '
                         f'variable{"s" if n_vars != 1 else ""} across datasets</a></p>')
        parts.append(self.record_footer("construct", "data/constructs.json", root, name=c["label"],
                                         page=self.url("constructs", cid)))
        self.write_page(self.url("constructs", cid), c["label"], "\n".join(parts), c.get("definition", ""))

    # ---------- datasets (STEMEd+ Library Data collection)
    def datasets_with(self, kind: str, rid: str) -> list[dict]:
        """Datasets whose humeta.json or HuMeta keywords name this instrument, construct, or theory."""
        return [d for d in self.datasets if rid in (d.get(kind) or [])]

    @staticmethod
    def dataset_byline(ds: dict) -> str:
        who = ", ".join(ds.get("creators") or [])
        year = (ds.get("date") or "")[:4]
        return " · ".join(x for x in (who, year) if x)

    def datasets_section(self, found: list[dict], root: str, what: str) -> str:
        if not found:
            return ""
        return (f'<h2 id="datasets">Datasets in the STEMEd+ Library</h2><p class="note">Deposited data that used {h(what)}.</p><ul>'
                + "".join(f'<li><a href="{root}{self.url("datasets", d["id"])}">{h(d["title"])}</a>'
                          f'<span class="note">: {h(self.dataset_byline(d))}</span></li>' for d in found) + "</ul>")

    def linked(self, kind: str, rid: str, root: str) -> str:
        """A link to a library record, or the plain ID if the library doesn't have it."""
        names = {"instruments": (self.lib.instruments, "name"), "constructs": (self.lib.constructs, "label"),
                 "frameworks": (self.lib.frameworks, "label")}
        records, key = names[kind]
        rec = records.get(rid)
        if not rec or (kind == "frameworks" and rec.get("kind") in ("own", "exploratory")):
            return f'{h(rid)} <span class="note">(not in the library yet)</span>'
        return f'<a href="{root}{self.url(kind, rid)}">{h(rec[key])}</a>'

    # ---------- sections shared by study and dataset cards (from the index entry's humeta.json facts)
    def _terms(self, entry: dict, vocab: str, key: str) -> list[str]:
        return [self.term(vocab, x) for x in entry.get(key) or []]

    def _one(self, entry: dict, vocab: str, key: str) -> str:
        return self.term(vocab, entry.get(key)) if entry.get(key) else ""

    def card_tags(self, entry: dict, root: str, who: str, how: str) -> str:
        own = [c["label"] for c in entry.get("humeta_constructs") or [] if c.get("label") and not c.get("construct_id")]
        return self.tag_panel([
            ("What it measures", [self.linked("constructs", c, root) for c in entry.get("constructs") or []] + [h(x) for x in own]),
            (who, [h(x) for x in self._terms(entry, "participant_role", "participant_roles")
                   + self._terms(entry, "education_level", "education_levels")]),
            (how, [h(x) for x in self._terms(entry, "data_collection_method", "data_collection_methods")
                   + self._terms(entry, "study_design", "study_designs")])])

    def collected_html(self, entry: dict, root: str) -> str:
        t = lambda vocab, key: ", ".join(self._terms(entry, vocab, key))  # noqa: E731
        facts = self.facts([
            ("Methods", t("data_collection_method", "data_collection_methods")), ("Design", t("study_design", "study_designs")),
            ("Sampling", t("sampling_procedure", "sampling_procedure")), ("Unit of analysis", t("unit_of_analysis", "unit_of_analysis")),
            ("Setting", t("locale", "locale")), ("Analysis", t("analysis_method", "analysis_methods")),
            ("Instruments", ", ".join(self.linked("instruments", i, root) for i in entry.get("instruments") or [])),
            ("Theories and lenses", ", ".join(self.linked("frameworks", f, root) for f in entry.get("frameworks") or []))],
            raw_keys={"Instruments", "Theories and lenses"})
        return facts if facts != '<dl class="facts"></dl>' else ""

    def who_html(self, entry: dict, number: str) -> str:
        facts = self.facts([
            ("Participants", ", ".join(self._terms(entry, "participant_role", "participant_roles"))),
            ("Education levels", ", ".join(self._terms(entry, "education_level", "education_levels"))),
            ("How they take part", self._one(entry, "human_participants", "human_participants")),
            (number, str(entry["sample_size"]) if entry.get("sample_size") else "")])
        return ((f'<p>{h(entry["population_description"])}</p>' if entry.get("population_description") else "")
                + (facts if facts != '<dl class="facts"></dl>' else ""))

    def care_items(self, entry: dict) -> list[str]:
        """Responsible-use lines, as plain text: only what the deposit's humeta.json says."""
        one = lambda vocab, key: self._one(entry, vocab, key)  # noqa: E731
        flags = self._terms(entry, "sensitivity_flag", "sensitivity_flags")
        return [x for x in (
            f"Ethics review: {one('human_subjects_review', 'human_subjects_review')}." if entry.get("human_subjects_review") else "",
            f"Consent: {one('consent', 'consent')}." if entry.get("consent") else "",
            f"Sharing: {one('consent_for_sharing', 'consent_for_sharing')}." if entry.get("consent_for_sharing") else "",
            f"Shared data are {one('identifiability', 'identifiability').lower()}." if entry.get("identifiability") else "",
            f"Access: {one('access_level', 'access_level')}." if entry.get("access_level") else "",
            ("Contains, so check before reuse: " + ", ".join(f.lower() for f in flags) + ".") if flags else "",
            f"Indigenous data: {one('indigenous_data', 'indigenous_data')}." if entry.get("indigenous_data") else "",
            entry.get("governance_notes") or "") if x]

    def entry_citation(self, entry: dict, kind: str) -> str:
        """APA-style reference for a deposit: kind is "Registered study" or "Data set"."""
        names = self.apa_names(entry.get("creators") or [])
        year = (entry.get("date") or "")[:4] or "n.d."
        doi = entry.get("doi")
        return (f'{h(names)} ({h(year)}). <em>{h(entry["title"])}</em> [{h(kind)}]. STEMEd+ Commons Library. '
                + (f'<a href="https://doi.org/{h(doi)}">https://doi.org/{h(doi)}</a>' if doi else h(entry.get("url"))))

    @staticmethod
    def correction_note(what: str = "registration") -> str:
        return (f'<p class="note">This card shows only what the {h(what)}\'s public record and its <code>humeta.json</code> '
                'say. To correct it, edit the deposit in the STEMEd+ Commons Library (or add a new version); this page updates '
                'within a day.</p>')

    @staticmethod
    def describe_invite(what: str) -> str:
        return (f'<section class="empty-card"><h2>Describe this {h(what)} with HuMeta</h2><p>This deposit has no HuMeta '
                f'description yet, so this card can\'t say what the {h(what)} measures, how data are collected, or who takes '
                f'part. The team can add one in a few minutes with the <a href="{h(PORTAL_URL)}">HuMeta Portal</a>, then add '
                'the file it makes (<code>humeta.json</code>) to the deposit.</p></section>')

    @staticmethod
    def made_up(entry: dict) -> str:
        return "Made-up example" if "made-up example" in (entry.get("title") or "").lower() else ""

    # ---------- dataset cards
    def what_in_data(self, ds: dict) -> str:
        groups = ds.get("groups") or []
        if not groups:
            return ""
        rows = []
        for g in groups:
            cols = f'{g["columns"]} ({g["count"]})' if g["columns"] else str(g["count"])
            scores = "; ".join((f"<code>{h(v)}</code>: " if v else "") + h(how or "how it is calculated isn't recorded")
                               for v, how in g["scores"]) or "None"
            rows.append(f'<tr><th scope="row">{h(g["group"])}</th><td>{h(cols)}</td><td>{h(g["answers"])}</td><td>{scores}</td></tr>')
        return ('<div class="tbl"><table><thead><tr><th scope="col">Group of columns</th><th scope="col">Columns</th>'
                '<th scope="col">Answer options</th><th scope="col">Calculated score</th></tr></thead><tbody>'
                + "".join(rows) + '</tbody></table></div><p class="note">Every column, with its wording, is under '
                '<a href="#variables">Variables</a>.</p>')

    def dataset_page(self, ds: dict) -> None:
        root = "../../"
        did = ds["id"]
        page = self.url("datasets", did)
        groups = [("instruments", "Instruments used"), ("constructs", "Constructs measured"), ("frameworks", "Theories and lenses")]
        variables, files = ds.get("variables") or [], ds.get("files") or []
        shared = []
        for other in self.datasets:
            if other["id"] == did:
                continue
            common = [x for k, _ in groups for x in (ds.get(k) or []) if x in (other.get(k) or [])]
            if common:
                shared.append((len(common), other))
        shared.sort(key=lambda x: (-x[0], x[1]["title"].lower()))
        study = self.study_of(ds)
        year = (ds.get("date") or "")[:4]
        access = ("Open" if ds.get("files_public", True) else "Restricted") if not ds.get("access_level") \
            else self._one(ds, "access_level", "access_level")
        size = " · ".join(x for x in (f'{ds["sample_size"]} participants' if ds.get("sample_size") else "",
                                      f"{len(variables)} columns" if variables else "") if x)
        head = [self.card_header(
            '<p class="crumb"><a href="../">Datasets</a></p>', ds["title"],
            " · ".join(x for x in ("; ".join(ds.get("creators") or []), year) if x),
            [("DOI", h(ds.get("doi"))), ("License", h("; ".join(ds.get("licenses") or []))), ("Access", h(access)),
             ("Size", h(size))],
            [(ds["url"], "Get the data", True), ("#cite", "Cite", False)], flag=self.made_up(ds)),
            self.card_tags(ds, root, "Who took part", "How it was collected")]
        lead = (f'<p class="lead">{h(ds["description"])}</p>' if ds.get("description") else '<p class="note">No summary yet.</p>')
        if study:
            lead += (f'<p class="note">From the registered study <a href="{root}{self.url("studies", study["id"])}">'
                     f'{h(study["title"])}</a>.</p>')
        main = [f'<h2 id="summary">Summary</h2>{lead}']
        links = [("summary", "Summary")]
        in_data = self.what_in_data(ds)
        free = [v for g in ds.get("groups") or [] for v in g["free_text"]]
        care = self.care_items(ds) + ([f"Free-text answers ({', '.join(free)}): read them for anything identifying "
                                       "before reuse."] if free else [])
        if ds.get("has_humeta"):
            collected, who = self.collected_html(ds, root), self.who_html(ds, "Number of participants")
            main += [f'<h2 id="data">What\'s in the data</h2>{in_data or self.no_groups_note(variables)}',
                     f'<h2 id="collected">How it was collected</h2>{collected or NOT_YET}',
                     f'<h2 id="who">Who took part</h2>{who or NOT_YET}',
                     '<h2 id="responsible">Using the data responsibly</h2>'
                     + ("<ul>" + "".join(f"<li>{h(x)}</li>" for x in care) + "</ul>" if care else '<p class="note">Not recorded yet.</p>')]
            links += [("data", "What's in the data"), ("collected", "How collected"), ("who", "Who took part"),
                      ("responsible", "Responsible use")]
        else:
            if in_data:
                main.append(f'<h2 id="data">What\'s in the data</h2>{in_data}')
                links.append(("data", "What's in the data"))
            if any(ds.get(k) for k, _ in groups):  # HuMeta keywords can still name instruments, constructs, theories
                main.append('<h2 id="connects">Connects to the HuMeta Library</h2>' + "".join(
                    f"<h3>{h(title)}</h3><ul>" + "".join(f"<li>{self.linked(kind, x, root)}</li>" for x in ds[kind]) + "</ul>"
                    for kind, title in groups if ds.get(kind)))
            main.append(self.describe_invite("data set"))
        main.append(self.cite_box(self.entry_citation(ds, "Data set")))
        links.append(("cite", "Cite"))
        if variables:
            main.append(f'<h2 id="variables">Variables <span class="count">({len(variables)})</span></h2>'
                        f'<p class="note">From the deposit\'s <code>{h(ds.get("metadata_file") or "data dictionary")}</code>. '
                        f'<a href="{root}variables/">Find them with other studies\' variables</a>.</p>'
                        + self.table(["Column", "Variable", "Label", "Group", "Type", "Values"],
                                     [[h(v.get("column")), f'<code>{h(v["variable"])}</code>', h(v.get("label")),
                                       h(v.get("construct")), h(v.get("type")), h(v.get("values"))] for v in variables]))
            links.append(("variables", f"Variables ({len(variables)})"))
        if files:
            main.append(f'<h2 id="files">Files <span class="count">({len(files)})</span></h2><ul>'
                        + "".join(f"<li><code>{h(f)}</code></li>" for f in files) + "</ul>"
                        + ('' if ds.get("files_public", True) else '<p class="note">The data files are restricted: ask through '
                           'the deposit.</p>') + f'<p><a href="{h(ds["url"])}">Get them from the STEMEd+ Library</a></p>')
            links.append(("files", f"Files ({len(files)})"))
        if shared:
            main.append('<h2 id="related">Linked data sets</h2><p class="note">Other deposits that share an instrument, '
                        'construct, or theory.</p><ul>'
                        + "".join(f'<li><a href="../{slug(o["id"])}/">{h(o["title"])}</a><span class="note">: '
                                  f'{h(self.dataset_byline(o))}</span></li>' for _, o in shared[:10]) + "</ul>")
            links.append(("related", f"Linked data sets ({len(shared[:10])})"))
        if ds.get("related"):
            main.append('<h2 id="works">Related works</h2><ul>' + "".join(
                f"<li>{doi_link(r) if r.startswith('10.') else ext(r)}</li>" for r in ds["related"]) + "</ul>")
        main.append(self.correction_note("deposit"))
        head.append(self.jump_row(links))
        aside = []
        if ds.get("has_humeta"):
            aside.append(self.completeness(
                [("Summary", bool(ds.get("description")), "a short summary in the deposit's description"),
                 ("What's in the data", bool(in_data), "a data dictionary from HuMeta Module 7"),
                 ("How it was collected", bool(ds.get("data_collection_methods") or ds.get("study_designs")),
                  "methods and design (HuMeta Module 7, Step 3)"),
                 ("Who took part", bool(ds.get("population_description") or ds.get("participant_roles")),
                  "who took part (HuMeta Module 7, Step 3)"),
                 ("Using the data responsibly", bool(self.care_items(ds)), "ethics review, consent and sharing"),
                 ("How to cite", bool(ds.get("doi")), "a DOI, which the STEMEd+ Library gives when the deposit is published")],
                f"{PORTAL_URL}?module=7&card={quote(did)}", "Update this card in HuMeta"))
        if shared:
            aside.append(self.side_box("Measured the same thing", "".join(
                f'<p><a href="../{slug(o["id"])}/"><strong>{h(o["title"])}</strong></a><br>'
                f'<span class="note">{h(self.dataset_byline(o))}</span></p>' for _, o in shared[:3])))
        aside.append(self.side_box("At a glance", self.facts([
            ("Published", ds.get("date")), ("Topic", ds.get("topic")),
            ("Disciplines", ", ".join(self.disc(x) for x in ds.get("disciplines") or [])),
            ("Keywords", ", ".join(ds.get("keywords") or []))])))
        self.write_page(page, ds["title"], "".join(head) + self.card_body(main, aside), ds.get("description", ""))

    @staticmethod
    def no_groups_note(variables: list) -> str:
        if variables:
            return ('<p class="note">The data dictionary doesn\'t group its columns, so every column is listed under '
                    '<a href="#variables">Variables</a>.</p>')
        return '<p class="note">No data dictionary yet. HuMeta Module 7 makes one from the data file.</p>'

    def datasets_page(self) -> None:
        rows = sorted(self.datasets, key=lambda d: (d.get("date") or ""), reverse=True)
        listing = "".join(
            f'<li data-text="{h(" ".join([d["title"], " ".join(d.get("creators") or []), " ".join(d.get("keywords") or []), " ".join(d.get("instruments") or []), " ".join(d.get("constructs") or [])]).lower())}">'
            f'<a href="{self.url("datasets", d["id"])[len("datasets/"):]}">{h(d["title"])}</a>'
            f'<span class="note">: {h(self.dataset_byline(d))}'
            + (f' · {len(d["instruments"])} instrument{"s" if len(d["instruments"]) != 1 else ""}' if d.get("instruments") else "")
            + "</span></li>" for d in rows)
        fetched = self.dataset_index.get("fetched")
        body = f"""<h1>Datasets</h1>
<p class="lead">Research data deposited in the {ext(DATA_COLLECTION_URL, "STEMEd+ Commons Library's Data collection")}, linked to the instruments, constructs, and theories they used.</p>
<p>The data stay in the STEMEd+ Library, which gives each deposit a DOI and keeps restricted files restricted. This page lists the deposits' public descriptions{f" (checked {h(fetched)})" if fetched else ""}.</p>
{'<form class="controls" role="search" onsubmit="return false"><div class="search"><label for="dq">Search datasets</label><input id="dq" type="search" placeholder="Title, author, instrument, construct…" autocomplete="off"></div></form>' if rows else ""}
<h2>Deposits <span class="count">({len(rows)})</span></h2>
{f'<ul id="datasets-list" class="all">{listing}</ul>' if rows else "<p>No datasets have been deposited in the Data collection yet. Be the first: see below.</p>"}
<h2 id="add">How to add a dataset</h2>
<ol>
<li><strong>Describe your study in the {ext(PORTAL_URL or REPO_URL, "HuMeta Portal")}</strong> (Modules 1 to 3), including the instruments and constructs you used, and <a href="../studies/#add">register it</a> to give the study its own DOI. Then download your <strong>HuMeta profile</strong> (<code>humeta.json</code>) from Module 4; it carries the study's DOI, so the dataset is listed under its study.</li>
<li><strong>{ext(DATA_DEPOSIT_URL, "Deposit in the STEMEd+ Commons Library's Data collection")}</strong> (free; sign in with Google, ORCID, GitHub, or your institution). Upload your data files, <code>humeta.json</code>, and your data dictionary or <code>codebook.csv</code>, so each variable appears in <a href="../variables/">Find variables</a>. Restricted data? Put those description files in a second, public record linked to the data under Related works (Knowledge Commons restricts all of a record's files together).</li>
<li><strong>Add the HuMeta keywords</strong> the portal gives you, such as <code>humeta:instrument:gci</code> or <code>humeta:construct:self_efficacy</code>. If your files are restricted, the keywords are how your deposit gets linked, because <code>humeta.json</code> can't be read.</li>
</ol>
<p class="note">Share only data your consent forms and ethics approvals allow, de-identified. Your deposit appears here within a day.</p>
<script>
(function () {{
  var q = document.getElementById("dq"), items = document.querySelectorAll("#datasets-list li");
  if (!q) return;
  q.addEventListener("input", function () {{
    var words = q.value.toLowerCase().split(/\\s+/).filter(Boolean);
    items.forEach(function (li) {{
      var text = li.getAttribute("data-text");
      li.hidden = !words.every(function (w) {{ return text.indexOf(w) !== -1; }});
    }});
  }});
}})();
</script>"""
        self.write_page("datasets/", "Datasets", body, "Research datasets in the STEMEd+ Library, linked to the instruments and constructs they used.")

    # ---------- published instruments not in the Library, linked by DOI
    def doi_instruments(self) -> dict[str, dict]:
        """DOI -> {names, datasets, variables} for instruments datasets name by DOI that aren't in the Library."""
        out: dict[str, dict] = {}
        for ds in self.datasets:
            for doi in ds.get("instrument_dois") or []:
                if doi not in self.doi_to_instrument:
                    out.setdefault(doi, {"names": [], "datasets": [], "variables": 0})["datasets"].append(ds)
        for v in self.catalog["variables"]:
            entry = out.get(v.get("instrument_doi") or "")
            if entry is not None:
                entry["variables"] += 1
                if v.get("instrument_name") and v["instrument_name"] not in entry["names"]:
                    entry["names"].append(v["instrument_name"])
        return out

    def doi_instruments_page(self) -> None:
        found = self.doi_instruments()
        rows = []
        for doi, e in sorted(found.items(), key=lambda kv: (-len(kv[1]["datasets"]), kv[0])):
            name = " / ".join(e["names"]) or "Published instrument"
            vars_link = (f' · <a href="../../variables/?instrument=doi:{h(doi)}">{e["variables"]} variable'
                         f'{"s" if e["variables"] != 1 else ""}</a>') if e["variables"] else ""
            rows.append(f'<li><strong>{h(name)}</strong> · {ext("https://doi.org/" + doi, "doi:" + doi)}{vars_link}<br>'
                        f'{len(e["datasets"])} dataset{"s" if len(e["datasets"]) != 1 else ""}: ' + "; ".join(
                            f'<a href="../../{self.url("datasets", d["id"])}">{h(d["title"])}</a>' for d in e["datasets"])
                        + "</li>")
        body = f"""<h1>Published instruments not yet in the Library</h1>
<p class="lead">Instruments that datasets in the {ext(DATA_COLLECTION_URL, "STEMEd+ Data collection")} say they used, by the DOI of their publication, that the HuMeta Library doesn't describe yet. Studies that give the same DOI are linked here, and in the HuMeta Portal's Module 6.</p>
<p class="note">When one of these is added to the Library with the same DOI as its original citation, its datasets move to its Library page automatically. Know one of them well? Recommend it in the {ext(PORTAL_URL or REPO_URL, "HuMeta Portal")} (Module 2, Recommend).</p>
{"<ul class='plain'>" + "".join(rows) + "</ul>" if rows else "<p>None yet. In the HuMeta Portal, a published instrument that isn't in the Library can be linked by its DOI (Modules 2 and 7); deposits then carry the keyword <code>humeta:instrument-doi:&lt;doi&gt;</code>.</p>"}"""
        self.write_page("instruments/published/", "Published instruments not yet in the Library", body,
                        "Instruments datasets used, linked by DOI, that the HuMeta Library doesn't describe yet.")

    # ---------- the variable catalog (metadata only)
    def variables_page(self) -> None:
        cat = self.catalog
        labels = {"constructs": {c: self.lib.constructs[c]["label"] for c in self.lib.constructs},
                  "instruments": {i: inst.get("name", i) for i, inst in self.lib.instruments.items()}}
        n_ds = len(cat["datasets"])
        labels_json = json.dumps(labels, ensure_ascii=False).replace("</", "<\\/")
        body = f"""<h1>Find variables across studies</h1>
<p class="lead">Every variable described in the {ext(DATA_COLLECTION_URL, "STEMEd+ Data collection")}, in one catalog. Pick the variables you want, by construct, instrument, or wording, and get a <strong>data request list</strong>: which datasets to get, where, which columns to take from each, how to cite them, and where the studies aren't directly comparable.</p>
<p class="note">Descriptions only: the data stay in the STEMEd+ Commons Library, open or on request as each depositor chose. {len(cat["variables"])} variables from {n_ds} dataset{"s" if n_ds != 1 else ""}{f" (checked {h(cat['fetched'])})" if cat.get("fetched") else ""}. Item wording appears only for a study's own items, or where the instrument's license allows it.</p>
<div id="variables-app" data-src="../data/variables.json">
<form class="controls" role="search" onsubmit="return false">
<div class="search"><label for="vq">Search names, labels, wording</label><input id="vq" type="search" autocomplete="off" placeholder="belonging, age, fit in…"></div>
<div><label for="vc">Construct</label><select id="vc"><option value="">Any</option></select></div>
<div><label for="vi">Instrument</label><select id="vi"><option value="">Any</option></select></div>
</form>
<p><label style="display:inline-flex;gap:8px;align-items:center;font-weight:400"><input type="checkbox" id="vs" checked style="width:auto"> Also show demographic and standard variables (age, race and ethnicity, …) from the same datasets</label></p>
<p><strong id="vcount">Loading…</strong> · <button type="button" id="vall">Pick all shown</button> <button type="button" id="vnone">Clear picks</button></p>
<p id="vempty" hidden>No deposited dataset has a HuMeta data dictionary or codebook yet. Describe yours in the {ext(PORTAL_URL or REPO_URL, "HuMeta Portal")} (Module 7 for data you already have), deposit the files, and your variables appear here within a day.</p>
<section id="vrequest" class="card" hidden><h2 id="vreqtitle">Your data request</h2><div id="vreqbody"></div>
<p><button type="button" class="btn" id="vcsv">Download the request list (.csv)</button> <button type="button" class="btn secondary" id="vmd">Instructions (.md)</button> <button type="button" class="btn secondary" id="vr">R script to combine</button></p>
<p class="note">Use each dataset only as its license and the participants' consent allow.</p></section>
<div style="overflow-x:auto"><table id="vtable"><thead><tr><th>Pick</th><th>Variable</th><th>Label</th><th>Construct</th><th>Instrument</th><th>Values</th><th>Wording</th><th>Dataset</th><th>Access</th></tr></thead><tbody id="vrows"></tbody></table></div>
</div>
<p class="note">Instruments not in the Library are listed by DOI: <a href="../instruments/published/">published instruments not yet in the Library</a>.</p>
<h2 id="add">How your variables get here</h2>
<ol>
<li>Describe the data in the {ext(PORTAL_URL or REPO_URL, "HuMeta Portal")}: Module 7 for data you already have (published or not) gives you <code>data-dictionary.csv</code>; Modules 1 to 3 for a new study give you <code>codebook.csv</code>.</li>
<li>Upload that file, with <code>README.md</code> and <code>humeta.json</code>, to your deposit in the {ext(DATA_COLLECTION_URL, "STEMEd+ Data collection")}.</li>
<li><strong>Data restricted?</strong> Knowledge Commons restricts all of a record's files together, so put the description files in a second, public record ("Documentation for: …") linked to the data record under Related works. Your variables still appear here, marked "request access".</li>
</ol>
<script type="application/json" id="catalog-labels">{labels_json}</script>
<script src="../assets/variables.js"></script>"""
        self.write_page("variables/", "Find variables across studies", body,
                        "Every variable described in the STEMEd+ Data collection: pick the ones you want and get a data request list.")

    # ---------- registered studies (STEMEd+ Library Studies collection)
    def studies_with(self, kind: str, rid: str) -> list[dict]:
        """Registered studies whose humeta.json or HuMeta keywords name this instrument, construct, or theory."""
        return [st for st in self.studies if rid in (st.get(kind) or [])]

    def studies_section(self, found: list[dict], root: str, what: str) -> str:
        if not found:
            return ""
        return (f'<h2 id="studies">Studies in the STEMEd+ Library</h2><p class="note">Registered studies that use {h(what)}.</p><ul>'
                + "".join(f'<li><a href="{root}{self.url("studies", st["id"])}">{h(st["title"])}</a>'
                          f'<span class="note">: {h(self.dataset_byline(st))}</span></li>' for st in found) + "</ul>")

    def study_of(self, ds: dict) -> dict | None:
        """The registered study a dataset belongs to: the study DOI in its humeta.json, or a related work's DOI."""
        dois = {(ds.get("profile_doi") or "").lower()} | {str(r).lower() for r in ds.get("related") or []}
        dois.discard("")
        return next((st for st in self.studies if st.get("doi") and st["doi"].lower() in dois
                     and st.get("id") != ds.get("id")), None)

    def study_page(self, st: dict) -> None:
        root = "../../"
        page = self.url("studies", st["id"])
        data = [d for d in self.datasets if self.study_of(d) is st]
        year = (st.get("date") or "")[:4]
        head = [self.card_header(
            '<p class="crumb"><a href="../">Studies</a></p>', st["title"],
            " · ".join(x for x in ("; ".join(st.get("creators") or []), f"Registered {year}" if year else "") if x),
            [("Type", "Registered study"), ("DOI", h(st.get("doi"))),
             ("Participants", f'{st["sample_size"]} planned or actual' if st.get("sample_size") else ""),
             ("Data sets", str(len(data)) if data else "")],
            [(st["url"], "See the registration", True), ("#cite", "Cite", False)], flag=self.made_up(st)),
            self.card_tags(st, root, "Who takes part", "How data are collected")]
        data_list = ('<h2 id="datasets">Data sets from this study</h2><ul>'
                     + "".join(f'<li><a href="{root}{self.url("datasets", d["id"])}">{h(d["title"])}</a>'
                               f'<span class="note">: {h(self.dataset_byline(d))}</span></li>' for d in data) + "</ul>") if data else ""
        summary = f'<h2 id="summary">Summary</h2><p class="lead">{h(st.get("description")) or "No summary yet."}</p>'
        if not st.get("has_humeta"):
            # No HuMeta description: a short card, with an invitation where the missing sections would be
            main = [summary, self.describe_invite("study"), data_list, self.cite_box(self.entry_citation(st, "Registered study")),
                    self.correction_note()]
            head.append(self.jump_row([("summary", "Summary")] + ([("datasets", f"Data sets ({len(data)})")] if data else [])
                                      + [("cite", "Cite")]))
            self.write_page(page, st["title"], "".join(head) + self.card_body(main, []), st.get("description", ""))
            return
        questions = st.get("research_questions") or ""
        care = self.care_items(st)
        collected, who = self.collected_html(st, root), self.who_html(st, "Number (planned or actual)")
        main = [summary,
                '<h2 id="questions">What it asks</h2>'
                + (f"<p>{h(questions)}</p>" if questions else '<p class="note">No research questions recorded.</p>')
                + (f'<p>{h(st["framework_description"])}</p>' if st.get("framework_description") else ""),
                f'<h2 id="collected">How data are collected</h2>{collected or NOT_YET}',
                f'<h2 id="who">Who takes part</h2>{who or NOT_YET}',
                '<h2 id="responsible">Using the data responsibly</h2>'
                + ("<ul>" + "".join(f"<li>{h(x)}</li>" for x in care) + "</ul>" if care else '<p class="note">Not recorded yet.</p>'),
                data_list]
        if st.get("related"):
            main.append('<h2 id="works">Related works</h2><ul>' + "".join(
                f"<li>{doi_link(r) if r.startswith('10.') else ext(r)}</li>" for r in st["related"]) + "</ul>")
        main += [self.cite_box(self.entry_citation(st, "Registered study")), self.correction_note()]
        head.append(self.jump_row([("summary", "Summary"), ("questions", "What it asks"), ("collected", "How collected"),
                                   ("who", "Who takes part"), ("responsible", "Responsible use")]
                                  + ([("datasets", f"Data sets ({len(data)})")] if data else []) + [("cite", "Cite")]))
        aside = [self.completeness(
            [("Summary", bool(st.get("description")), "a short summary in the registration's description"),
             ("What it asks", bool(questions), "the research questions (HuMeta Module 1)"),
             ("How data are collected", bool(st.get("data_collection_methods") or st.get("study_designs")),
              "methods and design (HuMeta Module 1)"),
             ("Who takes part", bool(st.get("population_description") or st.get("participant_roles")),
              "who takes part (HuMeta Module 1)"),
             ("Using the data responsibly", bool(care), "ethics review, consent and sharing (HuMeta Module 1)"),
             ("How to cite", bool(st.get("doi")), "a DOI, which the STEMEd+ Library gives when the registration is published")],
            PORTAL_URL, "Update this card in HuMeta"),
            self.side_box("At a glance", self.facts([
                ("Topic", st.get("topic")), ("Disciplines", ", ".join(self.disc(x) for x in st.get("disciplines") or [])),
                ("License", "; ".join(st.get("licenses") or [])), ("Keywords", ", ".join(st.get("keywords") or []))]))]
        self.write_page(page, st["title"], "".join(head) + self.card_body(main, aside), st.get("description", ""))

    def studies_page(self) -> None:
        rows = sorted(self.studies, key=lambda d: (d.get("date") or ""), reverse=True)
        listing = "".join(
            f'<li data-text="{h(" ".join([d["title"], " ".join(d.get("creators") or []), " ".join(d.get("keywords") or []), d.get("topic") or "", " ".join(d.get("instruments") or []), " ".join(d.get("constructs") or [])]).lower())}">'
            f'<a href="{self.url("studies", d["id"])[len("studies/"):]}">{h(d["title"])}</a>'
            f'<span class="note">: {h(self.dataset_byline(d))}</span></li>' for d in rows)
        fetched = self.study_index.get("fetched")
        body = f"""<h1>Studies</h1>
<p class="lead">Studies registered in the {ext(STUDIES_COLLECTION_URL, "STEMEd+ Commons Library's Studies collection")}: each study's design, with its own DOI, linked to the theories, constructs, and instruments it uses.</p>
<p>A study is registered once its design is described, often before any data are collected. Its datasets and other outputs then link back to its DOI. This page lists the registrations' public descriptions{f" (checked {h(fetched)})" if fetched else ""}.</p>
{'<form class="controls" role="search" onsubmit="return false"><div class="search"><label for="sq">Search studies</label><input id="sq" type="search" placeholder="Title, author, topic, instrument, construct…" autocomplete="off"></div></form>' if rows else ""}
<h2>Registered studies <span class="count">({len(rows)})</span></h2>
{f'<ul id="studies-list" class="all">{listing}</ul>' if rows else "<p>No studies have been registered in the Studies collection yet. Be the first: see below.</p>"}
<h2 id="add">How to register a study</h2>
<ol>
<li><strong>Define your study in the {ext(PORTAL_URL or REPO_URL, "HuMeta Portal")}</strong>: describe it (Module 1), then choose its theory and measures (Module 2).</li>
<li><strong>Register it in Module 3</strong> (Check, Register &amp; Export): download the study profile as a PDF and as <code>humeta.json</code>, and deposit both in the {ext(STUDIES_COLLECTION_URL, "Studies collection")} (free; sign in with Google, ORCID, GitHub, or your institution). Add the HuMeta keywords the portal gives you.</li>
<li><strong>Save the DOI</strong> the STEMEd+ Commons Library gives you back in the portal. Datasets you deposit later carry it, so they are listed under the study.</li>
</ol>
<p class="note">Registrations are public and permanent. Register when you are ready for the design to be public; add a new version if the study changes. Your study appears here within a day.</p>
<script>
(function () {{
  var q = document.getElementById("sq"), items = document.querySelectorAll("#studies-list li");
  if (!q) return;
  q.addEventListener("input", function () {{
    var words = q.value.toLowerCase().split(/\\s+/).filter(Boolean);
    items.forEach(function (li) {{
      var text = li.getAttribute("data-text");
      li.hidden = !words.every(function (w) {{ return text.indexOf(w) !== -1; }});
    }});
  }});
}})();
</script>"""
        self.write_page("studies/", "Studies", body, "Studies registered in the STEMEd+ Library, linked to the theories, constructs, and instruments they use.")

    # ---------- reference
    def reference_page(self) -> None:
        root = "../"
        parts = ['<h1>Response scales and standard variables</h1>',
                 '<p class="lead">Shared code lists and fixed variable definitions, so every study codes the same scale '
                 'and the same demographic question the same way.</p>', '<h2 id="scales">Response scales</h2>']
        doc = json.loads((self.lib.root / "scales.json").read_text(encoding="utf-8"))
        if doc.get("missing_codes"):
            parts.append('<p>Missing-value codes used across the library: '
                         + "; ".join(f'<code>{h(m["code"])}</code> {h(m["label"])}' for m in doc["missing_codes"]) + ".</p>")
        for s in self.lib.scales.values():
            parts.append(f'<h3 id="scale-{h(s.id)}">{h(s.label)} <code>{h(s.id)}</code></h3>')
            meta = [label(s.level)]
            if s.reverse_scoring:
                meta.append(f"reverse scoring: {s.reverse_scoring}")
            if s.anchors_only:
                meta.append("only the end points are labeled")
            parts.append(f'<p class="note">{h("; ".join(meta))}</p>')
            parts.append(self.table(["Code", "Label"], [[h(c), h(lbl or "")] for c, lbl in s.points]))
        parts.append('<h2 id="variables">Standard variables</h2>')
        for v in self.lib.standard_variables.values():
            parts.append(f'<h3 id="var-{h(v["name"])}">{h(v["label"])} <code>{h(v["name"])}</code></h3>')
            facts = [("Question", v.get("question")), ("Instruction", v.get("instruction")),
                     ("Data type", label(v.get("data_type"))), ("Unit", v.get("unit")),
                     ("Valid range", f'{v["valid_range"]["min"]}–{v["valid_range"]["max"]}' if v.get("valid_range") else ""),
                     ("Sensitivity", label(v.get("sensitivity"))),
                     ("Source", (h(v.get("source")) + (" " + ext(v["source_url"], "Link") if v.get("source_url") else ""))
                      if v.get("source") else ""),
                     ("ICPSR term", ext(v["icpsr_term"]["url"], v["icpsr_term"]["term"]) if v.get("icpsr_term") else ""),
                     ("Code list", ext(v["code_list"]["url"], v["code_list"]["name"]) if v.get("code_list") else ""),
                     ("Notes", v.get("notes"))]
            parts.append(self.facts(facts, raw_keys={"Source", "ICPSR term", "Code list"}))
            if v.get("options"):
                parts.append(self.table(["Code", "Label", "Column suffix"],
                                        [[h(o.get("code")), h(o.get("label")), f'<code>{h(o["suffix"])}</code>' if o.get("suffix") else ""]
                                         for o in v["options"]]))
        parts.append(f'<p class="dl">Download: <a href="{root}data/scales.json">Scales (JSON)</a> · '
                     f'<a href="{root}data/standard_variables.json">Standard variables (JSON)</a></p>')
        self.write_page("reference/", "Response scales and standard variables", "\n".join(parts))

    # ---------- about
    # ---------- contributors
    def person_anchor(self, person: dict) -> str:
        return "p-" + slug(person["orcid"] or person["name"])

    def credit_note(self, page: str, root: str) -> str:
        """"Recommended by" and "Corrections suggested by" lines for a record page."""
        found = self.credits_by_page.get(page) if page else None
        if not found:
            return ""
        lines: dict[str, list[str]] = {}
        for kind, person in found:
            label = "Corrections suggested by" if kind == "correction" else (
                "Reviewed by" if kind == "reviewed" else "Recommended by" if kind in ("instrument", "framework") else "With help from")
            link = f'<a href="{root}contributors/#{self.person_anchor(person)}">{h(person["name"])}</a>'
            if link not in lines.setdefault(label, []):
                lines[label].append(link)
        return "".join(f'<p class="note credit"><strong>{h(label)}:</strong> {", ".join(names)}</p>'
                       for label, names in lines.items())

    def contributors_page(self) -> None:
        root = "../"
        counts: dict[str, int] = {}
        for p in self.people:
            for c in p["contributions"]:
                counts[c["type"]] = counts.get(c["type"], 0) + 1
        parts = ['<h1>Contributors</h1>',
                 '<p class="lead">HuMeta is built by the people who use it. Everyone here recommended an instrument or theory, '
                 'suggested a correction, reviewed a record, or tested the HuMeta Portal and reported a problem that was then '
                 'fixed, and agreed to be listed.</p>']
        if counts:
            parts.append("<ul>" + "".join(f"<li>{h(contributors.TYPES[k])}: {n}</li>"
                                          for k, n in sorted(counts.items(), key=lambda kv: -kv[1])) + "</ul>")
            items = []
            for p in self.people:
                orcid = (f' <a class="orcid" href="https://orcid.org/{h(p["orcid"])}" rel="noopener">ORCID {h(p["orcid"])}</a>'
                         if p["orcid"] else "")
                work = []
                for c in p["contributions"]:
                    what = h(c["what"]) if c["what"] else ""
                    if c["record"] and what:
                        what = f'<a href="{root}{h(c["record"])}">{what}</a>'
                    elif c["link"] and what:
                        what = f'<a href="{h(c["link"])}" rel="noopener">{what}</a>'
                    when = f' <span class="note">({h(c["date"])})</span>' if c["date"] else ""
                    work.append(f"<li>{h(contributors.TYPES[c['type']])}{': ' + what if what else ''}{when}</li>")
                items.append(f'<li id="{self.person_anchor(p)}"><strong>{h(p["name"])}</strong>{orcid}<ul>{"".join(work)}</ul></li>')
            parts.append(f"<h2>People ({len(self.people)})</h2><ul class=\"contributors\">" + "".join(items) + "</ul>")
        else:
            parts.append('<p>No one is listed yet. Be the first: recommend something, suggest a correction, or send feedback '
                         'from the HuMeta Portal.</p>')
        parts += ['<h2>How to be listed</h2><ul>'
                  f'<li><strong>Recommend</strong> an instrument or theory, or <strong>suggest a correction</strong>, from the '
                  f'<a href="{root}recommend/">Recommend</a> page or the HuMeta Portal. You are credited when it is added.</li>'
                  '<li><strong>Send feedback</strong> from the HuMeta Portal. You are credited when your feedback leads to a fix.</li>'
                  '<li><strong>Review a record</strong>, test the portal in a workshop, or help another way: maintainers add you '
                  'with your agreement.</li></ul>'
                  '<p>No GitHub account is needed. The portal asks whether to list you, and the box starts ticked; untick it, '
                  'and your contribution still counts but your name is not shown. Your name and ORCID iD (if you give one) are '
                  'public on this page and in the record of the suggestion. To be removed or to change how you are listed, '
                  f'{ext(REPO_URL + "/issues/new", "open an issue")} or write to the maintainers.</p>',
                  f'<p class="dl">Download: <a href="{root}data/contributors.json">Contributors (JSON)</a></p>']
        self.write_page("contributors/", "Contributors", "\n".join(parts),
                        "People who recommended, corrected, reviewed, or tested HuMeta.")
        (self.out / "data").mkdir(parents=True, exist_ok=True)
        (self.out / "data" / "contributors.json").write_text(
            json.dumps({"contributors": self.people}, ensure_ascii=False, indent=2), encoding="utf-8")

    def about_page(self) -> None:
        root = "../"
        n = len(self.lib.instruments), len(self.lib.frameworks), len(self.lib.constructs)
        parts = ['<h1>About the HuMeta Library</h1>',
                 f'<p class="lead">A community-curated library of research instruments ({n[0]}), theories and lenses ({n[1]}), '
                 f'and shared constructs ({n[2]}) for education, social science, and humanities research. It started with '
                 'STEM education research.</p>',
                 '<h2>What is in a record</h2><ul>'
                 '<li><strong>Instruments</strong>: what each one measures, its versions and adaptations, subscales, scoring, '
                 'how to get it, and the reliability and validity evidence reported for it in different samples.</li>'
                 '<li><strong>Theories and lenses</strong>: their constructs, expected relationships, and key source.</li>'
                 '<li><strong>Constructs</strong>: the shared vocabulary that links instruments, theories, and study variables.</li>'
                 '</ul>',
                 '<h2>Review status</h2><p>Every record shows its review status. <strong>Draft</strong> records were entered by '
                 'maintainers and have not yet been checked by experts in the field; many list the open questions a reviewer '
                 'still needs to settle. Construct mappings are <strong>provisional</strong> until a governance committee '
                 'approves them. The library describes instruments; it does not establish that an instrument is valid for '
                 'your study or grant permission to use it.</p>',
                 self.rubric_section(),
                 '<h2>Item text</h2><p>The library describes instruments and never republishes item text unless the instrument\'s '
                 'terms allow it. Even freely downloadable instruments are linked, not copied, unless there is an open license, '
                 'public-domain status, or written permission. Answer keys are shared only where that is allowed too.</p>',
                 '<h2>Downloads</h2><p>Every record is available as JSON, the same files the HuMeta Portal reads. Lists as CSV: '
                 f'<a href="{root}data/instruments.csv">instruments</a>, <a href="{root}data/frameworks.csv">theories and lenses</a>, '
                 f'<a href="{root}data/constructs.csv">constructs</a>, <a href="{root}data/evidence.csv">evidence</a>. '
                 f'The record format is published as JSON Schemas in the {ext(REPO_URL + "/tree/main/schema", "library schema folder")}.</p>',
                 f'<h2>Contribute</h2><p><a href="{root}recommend/">Recommend an instrument</a> that is missing, or use the '
                 '"Suggest a correction" link at the bottom of any record. Suggestions are reviewed before they are added. '
                 f'Everyone who helps can be credited, with or without a GitHub account: see <a href="{root}contributors/">Contributors</a>.</p>',
                 f'<h2>Cite</h2><p>HuMeta Instrument Library, HuMeta Portal. {h(LIBRARY_SITE_URL)} (accessed {self.today}).</p>']
        self.write_page("about/", "About the HuMeta Library", "\n".join(parts))

    def lib_rubric_credit(self) -> str:
        doc = json.loads((self.lib.root / "evidence_rubric.json").read_text(encoding="utf-8"))
        return doc.get("title", "Reliability and validity rubric") + (f", by {doc['credit']}" if doc.get("credit") else "")

    def rubric_section(self) -> str:
        out = ['<h2 id="rubric">Reliability and validity rubric</h2>',
               f'<p class="note">Rubric: {h(self.lib_rubric_credit())}.</p>',
               '<p>Each instrument\'s evidence profile checks its recorded evidence against this rubric. Instruments do not '
               'need a theory behind them to be included; they need a clear account of what they measure, and the profile '
               'shows how well the evidence supports using them. Item writing categories apply only to multiple-choice or '
               'Likert-type instruments. Numbers in the rubric (alpha > 0.7, item separation > 0.9) are guides, not cut-offs: '
               'the profile records that a value was measured and shows it next to the guide, so readers can judge it in '
               'context.</p>']
        for c in self.lib.rubric:
            out.append(f'<h3>{h(c["numeral"])}. {h(c["label"])} <span class="tag k">{h(EV.KIND_LABELS[c["kind"]])}</span></h3>'
                       f'<p class="note">{h(c["description"])}</p><ul class="rubric">')
            for x in c["criteria"]:
                out.append(f'<li><strong>{h(x["id"])}.</strong> {h(x["label"])}'
                           + (f' <span class="tag k">{h(x["approach"])}</span>' if x.get("approach") else "") + "</li>")
            out.append("</ul>")
        return "".join(out)

    # ---------- home
    def home_page(self, index: list[dict]) -> None:
        kinds = [("instrument", "Instruments"), ("theory", "Theories and lenses"), ("construct", "Constructs")]
        lists = []
        for k, title in kinds:
            items = [r for r in index if r["type"] == k]
            lists.append(f'<section class="all" id="{k}"><h2>{h(title)} <span class="count">({len(items)})</span></h2><ul>'
                         + "".join(f'<li><a href="{h(r["url"])}">{h(r["title"])}</a></li>' for r in items) + "</ul></section>")
        fields = sorted({f for r in index for f in r.get("fields", [])})
        index_json = json.dumps(index, ensure_ascii=False).replace("</", "<\\/")

        def facet_select(key: str, name: str, everything: str, labeller) -> str:
            values = sorted({v for r in index for v in r.get("facets", {}).get(key, []) if v}, key=lambda v: labeller(v).lower())
            if not values:
                return ""
            opts = "".join(f'<option value="{h(v)}">{h(labeller(v))}</option>' for v in values)
            return (f'<div><label for="f-{key}">{h(name)}</label><select id="f-{key}" data-facet="{key}">'
                    f'<option value="">{h(everything)}</option>{opts}</select></div>')

        facets = "".join([facet_select("itype", "Instrument type", "Any type", label),
                          facet_select("part", "Gathers data about", "Anyone", lambda v: self.term("participant_role", v)),
                          facet_select("level", "Education level", "Any level", lambda v: self.term("education_level", v)),
                          facet_select("disc", "Discipline", "Any discipline", self.disc),
                          facet_select("evid", "Evidence", "Any evidence", lambda v: EVID_LABELS.get(v, v)),
                          facet_select("dev", "How it was developed", "Any basis", lambda v: DEV_SHORT.get(v, v))])
        body = f"""<div class="hero">
<h1>HuMeta Library</h1>
<p class="lead">Research instruments, theories, and constructs for education, social science, and humanities research: what each instrument measures, how to get it, and the evidence reported for it.</p>
<p class="cta"><a class="btn secondary" href="recommend/">Recommend an instrument</a> <a href="compare/">Compare instruments by their evidence</a></p>
</div>
<form class="controls" role="search" onsubmit="return false">
<div class="search"><label for="q">Search</label><input id="q" type="search" placeholder="Try belonging, self-efficacy, climate, Rasch…" autocomplete="off"></div>
<div><label for="type">Show</label><select id="type"><option value="">Everything</option><option value="instrument">Instruments</option><option value="theory">Theories and lenses</option><option value="construct">Constructs</option></select></div>
<div><label for="field">Field</label><select id="field"><option value="">All fields</option>{"".join(f'<option value="{h(f)}">{h(label(f))}</option>' for f in fields)}</select></div>
</form>
<fieldset class="controls facets"><legend>Instrument filters <span class="note">(show instruments only)</span></legend>{facets}</fieldset>
<p id="count" class="note" aria-live="polite"></p>
<ol id="results" class="results" hidden></ol>
<div id="browse">
{"".join(lists)}
</div>
<script type="application/json" id="index">{index_json}</script>"""
        self.write_page("", "HuMeta Library", body, depth=0)

    # ---------- shared bits
    @staticmethod
    def facts(rows, raw_keys=frozenset()) -> str:
        out = ['<dl class="facts">']
        for k, v in rows:
            if v:
                out.append(f"<dt>{h(k)}</dt><dd>{v if k in raw_keys else h(v)}</dd>")
        out.append("</dl>")
        return "".join(out)

    @staticmethod
    def table(headers, rows, cls="") -> str:
        keep = [i for i in range(len(headers)) if any(str(r[i]).strip() for r in rows)]
        headers = [headers[i] for i in keep]
        rows = [[r[i] for i in keep] for r in rows]
        head = "".join(f'<th scope="col">{h(x)}</th>' for x in headers)
        body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
        return f'<div class="tbl {cls}"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'

    def record_footer(self, what: str, data_path: str, root: str, extra: str = "", name: str = "", page: str = "") -> str:
        return (self.credit_note(page, root) + f'<p class="dl">Download: <a href="{root}{data_path}">This {h(what.split()[0])} data (JSON)</a>{extra}</p>'
                + self.recommend_note(what, name, page))

    # ---------- data
    def write_archive(self, data: Path) -> None:
        """data/library.tar.gz: the library's own files under library/, for the HuMeta Portal to read.

        The archive is byte-for-byte the same for the same files (sorted, no times or owners), and
        data/library.json gives its checksum, so the portal can tell whether anything changed.
        """
        root = self.lib.root
        paths = [root / name for name in DATA_FILES if (root / name).is_file()]
        for folder in DATA_DIRS:
            paths += [p for p in (root / folder).rglob("*") if p.is_file() and "__pycache__" not in p.parts]
        paths = sorted(paths, key=lambda p: p.relative_to(root).as_posix())
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
            for path in paths:
                info = tarfile.TarInfo("library/" + path.relative_to(root).as_posix())
                content = path.read_bytes()
                info.size, info.mode, info.mtime = len(content), 0o644, 0
                tar.addfile(info, io.BytesIO(content))
        packed = gzip.compress(raw.getvalue(), mtime=0)
        (data / "library.tar.gz").write_bytes(packed)
        manifest = {
            "format": "humeta-library-archive",
            "archive": "library.tar.gz",
            "sha256": hashlib.sha256(packed).hexdigest(),
            "files": len(paths),
            "built": self.today,
            "commit": os.environ.get("GITHUB_SHA", ""),
            "source": REPO_URL,
            "counts": {"instruments": len(self.lib.instruments), "constructs": len(self.lib.constructs),
                       "frameworks": len(self.lib.frameworks), "evidence": len(self.lib.evidence)},
        }
        (data / "library.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    def write_data(self) -> None:
        data = self.out / "data"
        (data / "instruments").mkdir(parents=True, exist_ok=True)
        (data / "evidence").mkdir(parents=True, exist_ok=True)
        for iid, inst in self.lib.instruments.items():
            (data / "instruments" / f"{iid}.json").write_text(json.dumps(inst, indent=2, ensure_ascii=False), encoding="utf-8")
            ev = self.lib.evidence_for(iid)
            if ev:
                (data / "evidence" / f"{iid}.json").write_text(json.dumps(ev, indent=2, ensure_ascii=False), encoding="utf-8")
        (data / "datacite").mkdir(parents=True, exist_ok=True)
        for iid in self.lib.instruments:
            (data / "datacite" / f"{iid}.json").write_text(
                json.dumps(IM.to_datacite_json(self.lib, iid, self.profile), indent=2, ensure_ascii=False), encoding="utf-8")
        for (iid, vid), rec in self.lib.item_files.items():
            clean = {k: v for k, v in rec.items() if not k.startswith("_")}
            dest = data / "items" / iid / f"{vid}.json"
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")
        for name in ("frameworks.json", "constructs.json", "scales.json", "standard_variables.json"):
            shutil.copyfile(self.lib.root / name, data / name)
        (data / "datasets.json").write_text(json.dumps(self.dataset_index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (data / "variables.json").write_text(json.dumps(self.catalog, ensure_ascii=False) + "\n", encoding="utf-8")
        (data / "studies.json").write_text(json.dumps(self.study_index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self.write_archive(data)

        def write_csv(name, header, rows):
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(header)
            w.writerows(rows)
            (data / name).write_text(buf.getvalue(), encoding="utf-8")

        write_csv("instruments.csv",
                  ["id", "name", "acronym", "type", "data_collection_method", "constructs", "participants", "education_levels", "settings",
                   "access", "item_text_shareable",
                   "versions", "evidence_records", "review_status", "page"],
                  [[i["id"], i["name"], i.get("acronym", ""), i.get("instrument_type", ""),
                    i.get("data_collection_method") or IM.DATA_COLLECTION_METHOD.get(i.get("instrument_type"), ""), ";".join(i.get("construct_ids", [])),
                    ";".join(i.get("participants", [])), ";".join(i.get("education_levels", [])), ";".join(i.get("settings", [])),
                    i.get("access", {}).get("access_type", ""), bool(i.get("access", {}).get("item_text_shareable")),
                    len(i.get("versions", [])), len(self.lib.evidence_for(i["id"])), i.get("review", {}).get("status", ""),
                    LIBRARY_SITE_URL + self.url("instruments", i["id"])] for i in self.lib.instruments.values()])
        write_csv("frameworks.csv", ["id", "label", "kind", "fields", "status", "citation", "doi", "constructs", "page"],
                  [[f["id"], f["label"], f.get("kind", ""), ";".join(f.get("fields", [])), f.get("status", ""),
                    f.get("citation", ""), f.get("doi", ""), ";".join(c["label"] for c in f.get("constructs", [])),
                    LIBRARY_SITE_URL + self.url("frameworks", f["id"])] for f in self.lib.frameworks.values()])
        write_csv("constructs.csv", ["id", "label", "domain", "definition", "synonyms", "eric", "page"],
                  [[c["id"], c["label"], c.get("domain", ""), c.get("definition", ""), ";".join(c.get("synonyms", [])),
                    ";".join(c.get("eric", [])), LIBRARY_SITE_URL + self.url("constructs", c["id"])]
                   for c in self.lib.constructs.values()])
        shutil.copyfile(self.lib.root / "evidence_rubric.json", data / "evidence_rubric.json")
        prof_rows = []
        for i in self.lib.instruments.values():
            prof = EV.profile(self.lib, i["id"])
            row = [i["id"], i["name"], (i.get("development") or {}).get("basis", "")]
            row += ["n/a" if not c.applies else "".join(c.met_letters) for c in prof.categories]
            row += [prof.samples, prof.independent, ";".join(IM.measurement_evidence(self.lib, i["id"])), " | ".join(prof.flags)]
            prof_rows.append(row)
        write_csv("evidence_profiles.csv",
                  ["id", "name", "development_basis"] + [f"{c['numeral']} {c['label']}" for c in self.lib.rubric]
                  + ["samples", "independent_records", "humeta_measurement_evidence", "cautions"], prof_rows)
        write_csv("evidence.csv",
                  ["id", "instrument_id", "version_id", "dimension_id", "evidence_type", "humeta_measurement_evidence", "statistic",
                   "value", "sample_n", "education_level", "participants", "country", "source_kind", "citation", "doi", "review_status"],
                  [[e["id"], e.get("instrument_id"), e.get("version_id"), e.get("dimension_id", ""), e.get("evidence_type"),
                    ";".join(IM.record_evidence(self.lib, e)),
                    e.get("statistic", {}).get("name"), e.get("statistic", {}).get("value"), e.get("sample", {}).get("n"),
                    e.get("sample", {}).get("education_level", ""), ";".join(e.get("sample", {}).get("participants", [])),
                    e.get("sample", {}).get("country", ""),
                    e.get("source", {}).get("kind"), e.get("source", {}).get("citation", ""), e.get("source", {}).get("doi", ""),
                    (e.get("review") or {}).get("status", "")] for e in self.lib.evidence])

    def index_records(self) -> list[dict]:
        out = []
        for i in sorted(self.lib.instruments.values(), key=lambda x: x["name"].lower()):
            words = [i.get("acronym", ""), i.get("description", ""), label(i.get("instrument_type"))]
            words += [self.lib.constructs[c]["label"] for c in i.get("construct_ids", []) if c in self.lib.constructs]
            words += [d["name"] for d in i.get("dimensions", [])]
            out.append({"type": "instrument", "title": i["name"] + (f" ({i['acronym']})" if i.get("acronym") else ""),
                        "url": self.url("instruments", i["id"]), "kind": label(i.get("instrument_type")),
                        "status": label(i.get("review", {}).get("status")), "summary": i.get("description", ""),
                        "fields": ["education"], "text": " ".join(words),
                        "facets": {"itype": [i.get("instrument_type", "")], "part": i.get("participants", []),
                                   "level": i.get("education_levels", []), "disc": i.get("disciplines", []),
                                   "evid": EV.profile(self.lib, i["id"]).tags,
                                   "dev": [(i.get("development") or {}).get("basis", "")]}})
        for f in sorted(self.lib.frameworks.values(), key=lambda x: x["label"].lower()):
            if f.get("kind") in ("own", "exploratory"):
                continue
            words = [f.get("description", ""), f.get("citation", "")] + [c["label"] for c in f.get("constructs", [])]
            out.append({"type": "theory", "title": f["label"], "url": self.url("frameworks", f["id"]),
                        "kind": label(f.get("kind")), "status": label(f.get("status")), "summary": f.get("description", ""),
                        "fields": f.get("fields", []), "text": " ".join(words)})
        for c in sorted(self.lib.constructs.values(), key=lambda x: x["label"].lower()):
            fields = sorted({x for fw, _ in self.construct_frameworks(c["id"]) for x in fw.get("fields", [])}
                            | ({"education"} if self.construct_instruments(c["id"]) else set()))
            out.append({"type": "construct", "title": c["label"], "url": self.url("constructs", c["id"]),
                        "kind": label(c.get("domain")), "status": "", "summary": c.get("definition", ""),
                        "fields": fields, "text": " ".join([c.get("definition", "")] + c.get("synonyms", []) + c.get("eric", []))})
        return out

    def added_dates(self) -> dict[str, str]:
        """Instrument id -> the day its record was first added, from git history ({} without full history)."""
        try:
            if subprocess.run(["git", "rev-parse", "--is-shallow-repository"], cwd=REPO, capture_output=True,
                              text=True, check=True).stdout.strip() == "true":
                return {}
            log = subprocess.run(["git", "log", "--diff-filter=A", "--name-only", "--format=%x00%as", "--",
                                  "instruments/"], cwd=REPO, capture_output=True, text=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            return {}
        dates, day = {}, ""
        for line in log.splitlines():
            if line.startswith("\x00"):
                day = line[1:]
            elif line.startswith("instruments/") and line.endswith(".json"):
                dates[Path(line).stem] = day  # newest first: the last date seen is when it was first added
        return dates

    def instruments_feed(self) -> None:
        """feeds/instruments.xml: library instruments, most recently added first."""
        added = self.added_dates()
        insts = sorted(self.lib.instruments.values(), key=lambda i: (added.get(i["id"], ""), i["name"].lower()),
                       reverse=True)
        items = []
        for inst in insts:
            name = inst["name"] + (f" ({inst['acronym']})" if inst.get("acronym") else "")
            link = LIBRARY_SITE_URL + self.url("instruments", inst["id"])
            date = ""
            if added.get(inst["id"]):
                day = datetime.strptime(added[inst["id"]], "%Y-%m-%d").replace(tzinfo=timezone.utc)
                date = f"<pubDate>{format_datetime(day)}</pubDate>"
            cats = "".join(f"<category>{xml_escape(self.disc(d))}</category>" for d in inst.get("disciplines") or [])
            desc = re.sub(r"\s+", " ", str(inst.get("description") or "")).strip()
            items.append(f"<item><title>{xml_escape(name)}</title><link>{xml_escape(link)}</link>"
                         f'<guid isPermaLink="true">{xml_escape(link)}</guid>{date}{cats}'
                         f"<description>{xml_escape(desc)}</description></item>")
        feed = ('<?xml version="1.0" encoding="utf-8"?>\n<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
                "<title>HuMeta Library: instruments</title>"
                f"<link>{LIBRARY_SITE_URL}</link>"
                f'<atom:link href="{LIBRARY_SITE_URL}feeds/instruments.xml" rel="self" type="application/rss+xml"/>'
                "<description>Research instruments in the HuMeta Library, most recently added first.</description>"
                "<language>en</language>" + "".join(items) + "</channel></rss>\n")
        (self.out / "feeds").mkdir(exist_ok=True)
        (self.out / "feeds" / "instruments.xml").write_text(feed, encoding="utf-8")

    def build(self) -> None:
        if self.out.exists():
            shutil.rmtree(self.out)
        self.out.mkdir(parents=True)
        shutil.copytree(ASSETS, self.out / "assets")
        (self.out / ".nojekyll").write_text("", encoding="utf-8")
        for inst in self.lib.instruments.values():
            self.instrument_page(inst)
        for fw in self.lib.frameworks.values():
            if fw.get("kind") not in ("own", "exploratory"):
                self.framework_page(fw)
        for c in self.lib.constructs.values():
            self.construct_page(c)
        for ds in self.datasets:
            self.dataset_page(ds)
        self.datasets_page()
        self.variables_page()
        self.doi_instruments_page()
        for st in self.studies:
            self.study_page(st)
        self.studies_page()
        self.compare_page()
        self.recommend_page()
        self.reference_page()
        self.about_page()
        self.contributors_page()
        self.home_page(self.index_records())
        self.write_page("404.html", "Page not found",
                        '<h1>Page not found</h1><p>That record may have been renamed. '
                        f'<a href="{LIBRARY_SITE_URL}">Search the library</a>.</p>', depth=0)
        self.write_data()
        self.instruments_feed()
        urls = "".join(f"<url><loc>{h(LIBRARY_SITE_URL + p)}</loc></url>" for p in self.pages)
        (self.out / "sitemap.xml").write_text(
            f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>',
            encoding="utf-8")
        (self.out / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {LIBRARY_SITE_URL}sitemap.xml\n", encoding="utf-8")


def gather_people(lib: Library, library: Path, portal_credits: Path | None) -> list[dict]:
    """Everyone credited, from merged suggestions, the portal's credits, and contributors.json."""
    names = {}
    for iid, inst in lib.instruments.items():
        for n in (inst.get("name"), inst.get("acronym")):
            if n:
                names[("instrument", n.strip().lower())] = Site.url("instruments", iid)
    for fid, fw in lib.frameworks.items():
        if fw.get("label"):
            names[("framework", fw["label"].strip().lower())] = Site.url("frameworks", fid)

    def record_for(kind: str, data: dict) -> str:
        if kind == "correction":
            target = {"instrument": "instruments", "framework": "frameworks", "construct": "constructs"}.get(data.get("target_kind", ""))
            return Site.url(target, data["target_id"]) if target and data.get("target_id") else ""
        for n in (data.get("name"), data.get("acronym")):
            if n and (kind, n.strip().lower()) in names:
                return names[(kind, n.strip().lower())]
        return ""

    manual = contributors.from_manual(library)
    for c in manual:  # contributors.json names a record as "instruments/gci"
        if c["record"] and "/" in c["record"].strip("/"):
            kind, rid = c["record"].strip("/").split("/", 1)
            c["record"] = Site.url(kind, rid)
    return contributors.merge(contributors.from_suggestions(library, record_for)
                              + contributors.from_portal(portal_credits) + manual)


def humeta_labels() -> dict[str, dict[str, str]]:
    """Term labels of every HuMeta vocabulary: {vocabulary: {term id: label}}."""
    vocab = json.loads((HUMETA / "standard" / "humeta" / "vocabularies.json").read_text(encoding="utf-8"))
    return {name: {t["id"]: t["label"] for t in v.get("terms", [])} for name, v in vocab["vocabularies"].items()}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=REPO / "_site")
    ap.add_argument("--library", type=Path, default=REPO, help="library folder (default: this repository)")
    ap.add_argument("--datasets", type=Path, default=REPO / "_datasets.json",
                    help="dataset index from scripts/fetch_datasets.py (default: _datasets.json, if present)")
    ap.add_argument("--studies", type=Path, default=REPO / "_studies.json",
                    help="study index from scripts/fetch_datasets.py --kind studies (default: _studies.json, if present)")
    ap.add_argument("--portal-credits", type=Path, default=REPO / "_portal_credits.json",
                    help="the HuMeta Portal's credits from scripts/fetch_contributions.py (default: _portal_credits.json, if present)")
    args = ap.parse_args(argv)
    datasets = json.loads(args.datasets.read_text(encoding="utf-8")) if args.datasets.is_file() else None
    studies = json.loads(args.studies.read_text(encoding="utf-8")) if args.studies.is_file() else None
    lib = Library.load(args.library)
    site = Site(lib, args.out, humeta_labels(), datasets, studies,
                people=gather_people(lib, args.library, args.portal_credits))
    site.build()
    print(f"Built {len(site.pages)} pages in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
