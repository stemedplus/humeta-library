#!/usr/bin/env python3
# Copyright (C) 2026 Julie C. Libarkin
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Validate the HuMeta instrument library (this repository).

Checks every file against its JSON Schema, then checks cross-references:
file names match ids, construct ids exist, evidence points at a real
instrument/version/dimension, and source_verified records have no open
needs_check items.

HuMeta vocabulary terms (disciplines, participant roles, and so on) are checked
against the HuMeta profile's vocabularies.json, downloaded from
https://github.com/stemedplus/humeta-profile unless --vocabularies gives a local
copy. If it cannot be read, those checks are skipped with a warning.

Usage: python scripts/validate_library.py [path/to/library] [--vocabularies PATH_OR_URL]
Exit code 0 = valid, 1 = problems found.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import urllib.request

from jsonschema import Draft202012Validator, FormatChecker

VOCABULARIES_URL = "https://raw.githubusercontent.com/stemedplus/humeta-profile/main/vocabularies.json"


def load(path: Path):
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def schema_errors(validator: Draft202012Validator, data, label: str) -> list[str]:
    return [
        f"{label}: {'/'.join(str(p) for p in err.absolute_path) or '(root)'}: {err.message}"
        for err in sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
    ]


def main(library: Path, vocabularies: str | None = None) -> int:
    problems: list[str] = []
    schemas = library / "schema"
    fmt = FormatChecker()
    instrument_v = Draft202012Validator(load(schemas / "instrument.schema.json"), format_checker=fmt)
    evidence_v = Draft202012Validator(load(schemas / "evidence.schema.json"), format_checker=fmt)
    constructs_v = Draft202012Validator(load(schemas / "constructs.schema.json"), format_checker=fmt)

    # Constructs
    constructs_doc = load(library / "constructs.json")
    problems += schema_errors(constructs_v, constructs_doc, "constructs.json")
    construct_ids: set[str] = set()
    for c in constructs_doc.get("constructs", []):
        if c["id"] in construct_ids:
            problems.append(f"constructs.json: duplicate id {c['id']}")
        construct_ids.add(c["id"])
    for c in constructs_doc.get("constructs", []):
        naming = c.get("naming") or {}
        if naming.get("term") and naming.get("status") != "unresolved" and c["label"] != naming["term"]:
            problems.append(f"constructs.json: {c['id']} label '{c['label']}' must equal its official name '{naming['term']}'")
        if naming.get("doi") and naming.get("url") and naming["doi"] not in naming["url"]:
            problems.append(f"constructs.json: {c['id']} naming url should be the DOI link https://doi.org/{naming['doi']}")
    for c in constructs_doc.get("constructs", []):
        if c.get("broader") and c["broader"] not in construct_ids:
            problems.append(f"constructs.json: {c['id']} has unknown broader '{c['broader']}'")

    # Frameworks (theories, lenses, approaches) used by Module 2
    framework_count = 0
    frameworks_path = library / "frameworks.json"
    if frameworks_path.exists():
        fw_doc = load(frameworks_path)
        problems += schema_errors(Draft202012Validator(load(schemas / "frameworks.schema.json"), format_checker=fmt),
                                  fw_doc, "frameworks.json")
        seen_fw: set[str] = set()
        for fw in fw_doc.get("frameworks", []):
            framework_count += 1
            label = f"frameworks.json: {fw.get('id')}"
            if fw.get("id") in seen_fw:
                problems.append(f"{label}: duplicate id")
            seen_fw.add(fw.get("id"))
            theory_construct_ids = [c.get("id") for c in fw.get("constructs", [])]
            if len(theory_construct_ids) != len(set(theory_construct_ids)):
                problems.append(f"{label}: duplicate construct ids")
            for c in fw.get("constructs", []):
                if c.get("shared_construct_id") and c["shared_construct_id"] not in construct_ids:
                    problems.append(f"{label}: construct {c['id']} has unknown shared_construct_id {c['shared_construct_id']}")
            for path in fw.get("paths", []):
                if path.get("from") not in theory_construct_ids or path.get("to") not in theory_construct_ids:
                    problems.append(f"{label}: path {path.get('from')} -> {path.get('to')} uses an unknown construct")

    # HuMeta vocabularies: the library describes instruments and samples with the standard's own terms
    humeta: dict[str, set[str]] = {}
    vocab_doc = load_vocabularies(vocabularies)
    if vocab_doc is None and vocabularies:
        problems.append(f"could not read the HuMeta vocabularies from {vocabularies}")
    if vocab_doc:
        humeta = {name: {t["id"] for t in voc.get("terms", []) if not t.get("deprecated")}
                  for name, voc in vocab_doc["vocabularies"].items()}

    def check_terms(values, vocabulary: str, label: str, field: str):
        if not humeta:
            return
        for value in values if isinstance(values, list) else [values]:
            if value is not None and value not in humeta.get(vocabulary, set()):
                problems.append(f"{label}: {field} '{value}' is not a current term in the HuMeta {vocabulary} vocabulary"
                                f" (unknown or deprecated)")

    if frameworks_path.exists():
        for fw in fw_doc.get("frameworks", []):
            check_terms(fw.get("disciplines", []), "discipline", f"frameworks.json: {fw.get('id')}", "discipline")

    # Reliability and validity rubric
    rubric_criteria: dict[str, set[str]] = {}
    rubric_path = library / "evidence_rubric.json"
    if rubric_path.exists():
        rubric_doc = load(rubric_path)
        problems += schema_errors(Draft202012Validator(load(schemas / "evidence_rubric.schema.json"), format_checker=fmt),
                                  rubric_doc, "evidence_rubric.json")
        for cat in rubric_doc.get("categories", []):
            rubric_criteria[cat.get("id")] = {c.get("id") for c in cat.get("criteria", [])}

    def check_rubric_refs(pairs, label: str):
        for cat, crit in pairs:
            if rubric_criteria and crit not in rubric_criteria.get(cat, set()):
                problems.append(f"{label}: rubric category {cat} has no criterion {crit}")

    def check_review(review: dict, label: str):
        if review.get("status") == "source_verified" and review.get("needs_check"):
            problems.append(f"{label}: status is source_verified but needs_check is not empty")

    # Instruments
    instruments: dict[str, dict] = {}
    for path in sorted((library / "instruments").glob("*.json")):
        label = f"instruments/{path.name}"
        data = load(path)
        problems += schema_errors(instrument_v, data, label)
        iid = data.get("id")
        if iid != path.stem:
            problems.append(f"{label}: id '{iid}' does not match file name")
        if iid in instruments:
            problems.append(f"{label}: duplicate instrument id {iid}")
        instruments[iid] = data

        refs = list(data.get("construct_ids", []))
        version_ids = [v.get("version_id") for v in data.get("versions", [])]
        if len(version_ids) != len(set(version_ids)):
            problems.append(f"{label}: duplicate version_id")
        for v in data.get("versions", []):
            parent = v.get("adapted_from_version_id")
            if parent and parent not in version_ids:
                problems.append(f"{label}: version {v.get('version_id')} adapted from unknown version {parent}")
        dim_ids = [d.get("dimension_id") for d in data.get("dimensions", [])]
        if len(dim_ids) != len(set(dim_ids)):
            problems.append(f"{label}: duplicate dimension_id")
        for d in data.get("dimensions", []):
            refs += d.get("construct_ids", [])
            for vid in d.get("version_ids", []):
                if vid not in version_ids:
                    problems.append(f"{label}: dimension {d.get('dimension_id')} lists unknown version {vid}")
        for cid in sorted(set(refs) - construct_ids):
            problems.append(f"{label}: unknown construct id '{cid}' (add it to constructs.json)")
        check_review(data.get("review", {}), label)
        check_terms(data.get("disciplines", []), "discipline", label, "discipline")
        check_terms(data.get("education_levels", []), "education_level", label, "education level")
        check_terms(data.get("settings", []), "learning_environment", label, "setting")
        check_terms(data.get("participants", []), "participant_role", label, "participant")
        check_rubric_refs([(cat, crit) for cat, r in (data.get("rubric_review") or {}).items() for crit in r.get("criteria", [])],
                          label)
        dev = data.get("development") or {}
        for fid in dev.get("framework_ids", []):
            if frameworks_path.exists() and fid not in seen_fw:
                problems.append(f"{label}: development lists unknown framework '{fid}'")
        if dev.get("framework_ids") and dev.get("basis") != "theory":
            problems.append(f"{label}: development lists frameworks but its basis is not 'theory'")

    for iid, data in instruments.items():
        for rid in data.get("related_instrument_ids", []):
            if rid not in instruments:
                problems.append(f"instruments/{iid}.json: related instrument '{rid}' not found")

    # Evidence
    evidence_ids: set[str] = set()
    for path in sorted((library / "evidence").glob("*/*.json")):
        label = f"evidence/{path.parent.name}/{path.name}"
        data = load(path)
        problems += schema_errors(evidence_v, data, label)
        eid = data.get("id")
        if eid != path.stem:
            problems.append(f"{label}: id '{eid}' does not match file name")
        if eid in evidence_ids:
            problems.append(f"{label}: duplicate evidence id {eid}")
        evidence_ids.add(eid)
        check_rubric_refs([(r.get("category"), r.get("criterion")) for r in data.get("rubric", [])], label)
        sample = data.get("sample", {})
        check_terms(sample.get("education_level"), "education_level", label, "sample education level")
        check_terms(sample.get("participants", []), "participant_role", label, "sample participant")
        check_terms(sample.get("discipline"), "discipline", label, "sample discipline")
        check_terms(sample.get("setting"), "learning_environment", label, "sample setting")
        check_terms(sample.get("institution_type"), "institution_type", label, "sample institution type")
        iid = data.get("instrument_id")
        if iid != path.parent.name:
            problems.append(f"{label}: instrument_id '{iid}' does not match folder name")
        inst = instruments.get(iid)
        if inst is None:
            problems.append(f"{label}: unknown instrument '{iid}'")
        else:
            version_ids = {v["version_id"] for v in inst.get("versions", [])}
            if data.get("version_id") not in version_ids:
                problems.append(f"{label}: unknown version '{data.get('version_id')}' for {iid}")
            dim = data.get("dimension_id")
            dims = {d["dimension_id"]: d for d in inst.get("dimensions", [])}
            if dim is not None:
                if dim not in dims:
                    problems.append(f"{label}: unknown dimension '{dim}' for {iid}")
                elif dims[dim].get("version_ids") and data.get("version_id") not in dims[dim]["version_ids"]:
                    problems.append(f"{label}: dimension '{dim}' does not apply to version '{data.get('version_id')}'")
        check_review(data.get("review", {}), label)

    # Item files (crosswalks and, where permitted, item text)
    items_schema_path = schemas / "items.schema.json"
    item_file_count = 0
    if items_schema_path.exists() and (library / "items").exists():
        items_v = Draft202012Validator(load(items_schema_path), format_checker=fmt)
        item_ids_by_instrument: dict[str, set[str]] = {}
        derived_refs: list[tuple[str, str, str]] = []
        for path in sorted((library / "items").glob("*/*.json")):
            item_file_count += 1
            label = f"items/{path.parent.name}/{path.name}"
            data = load(path)
            problems += schema_errors(items_v, data, label)
            iid = data.get("instrument_id")
            if iid != path.parent.name:
                problems.append(f"{label}: instrument_id '{iid}' does not match folder name")
            if data.get("version_id") != path.stem:
                problems.append(f"{label}: version_id '{data.get('version_id')}' does not match file name")
            inst = instruments.get(iid)
            if inst is None:
                problems.append(f"{label}: unknown instrument '{iid}'")
                continue
            if data.get("version_id") not in {v["version_id"] for v in inst.get("versions", [])}:
                problems.append(f"{label}: unknown version '{data.get('version_id')}' for {iid}")
            access = inst.get("access", {})
            text_ok = access.get("item_text_shareable", False)
            key_ok = access.get("answer_key_shareable", False)
            dims = {d["dimension_id"] for d in inst.get("dimensions", [])}
            seen: set[str] = set()
            numbers: set[str] = set()
            for item in data.get("items", []):
                item_id = item.get("item_id", "?")
                where = f"{label}: item {item_id}"
                if item_id in seen:
                    problems.append(f"{where}: duplicate item_id in this version")
                seen.add(item_id)
                if item.get("number") in numbers:
                    problems.append(f"{where}: duplicate number {item.get('number')}")
                numbers.add(item.get("number"))
                has_text = (
                    "stem" in item or "figures" in item
                    or any("text" in o or "image" in o for o in item.get("options", []))
                )
                for rel in [f.get("path") for f in item.get("figures", [])] + [o.get("image") for o in item.get("options", [])]:
                    if rel and not (path.parent / rel).exists():
                        problems.append(f"{where}: missing image file {rel}")
                labels = [o.get("label") for o in item.get("options", [])]
                if len(labels) != len(set(labels)):
                    problems.append(f"{where}: duplicate option label")
                if has_text and not text_ok:
                    problems.append(f"{where}: contains item text but {iid} does not permit item text")
                if any("is_correct" in o for o in item.get("options", [])) and not key_ok:
                    problems.append(f"{where}: contains an answer key but {iid} does not permit answer keys")
                for did in item.get("dimension_ids", []):
                    if did not in dims:
                        problems.append(f"{where}: unknown dimension '{did}'")
                for cid in item.get("construct_ids", []):
                    if cid not in construct_ids:
                        problems.append(f"{where}: unknown construct '{cid}'")
                for req in item.get("requires_item_ids", []):
                    derived_refs.append((iid, req, where))
                if item.get("derived_from"):
                    derived_refs.append((iid, item["derived_from"]["item_id"], where))
            item_ids_by_instrument.setdefault(iid, set()).update(seen)
        for iid, ref, where in derived_refs:
            if ref not in item_ids_by_instrument.get(iid, set()):
                problems.append(f"{where}: referenced item '{ref}' not found in any {iid} version file")

    # Response scales and standard variables
    scale_ids: set[str] = set()
    scales_path = library / "scales.json"
    if scales_path.exists():
        scales_doc = load(scales_path)
        problems += schema_errors(Draft202012Validator(load(schemas / "scales.schema.json"), format_checker=fmt), scales_doc, "scales.json")
        for scale in scales_doc.get("scales", []):
            if scale["id"] in scale_ids:
                problems.append(f"scales.json: duplicate scale id {scale['id']}")
            scale_ids.add(scale["id"])
            codes = [p["code"] for p in scale.get("points", [])]
            if len(codes) != len(set(codes)):
                problems.append(f"scales.json: scale {scale['id']} has duplicate codes")
    std_path = library / "standard_variables.json"
    if std_path.exists():
        std_doc = load(std_path)
        problems += schema_errors(Draft202012Validator(load(schemas / "standard_variables.schema.json"), format_checker=fmt), std_doc, "standard_variables.json")
        seen_std: set[str] = set()
        for var in std_doc.get("variables", []):
            label = f"standard_variables.json: {var.get('name')}"
            if var.get("name") in seen_std:
                problems.append(f"{label}: duplicate name")
            seen_std.add(var.get("name"))
            if var.get("scale_id") and var["scale_id"] not in scale_ids:
                problems.append(f"{label}: unknown scale_id {var['scale_id']}")
            if var.get("data_type") == "select_all":
                suffixes = [o.get("suffix") for o in var.get("options", [])]
                if not suffixes or None in suffixes or len(suffixes) != len(set(suffixes)):
                    problems.append(f"{label}: select_all options need unique suffixes")
    if (library / "items").exists():
        for path in sorted((library / "items").glob("*/*.json")):
            for item in load(path).get("items", []):
                if item.get("scale_id") and item["scale_id"] not in scale_ids:
                    problems.append(f"items/{path.parent.name}/{path.name}: item {item.get('item_id')}: unknown scale_id {item['scale_id']}")
    prefixes = [inst.get("variable_prefix") for inst in instruments.values()]
    for prefix in sorted({p for p in prefixes if prefixes.count(p) > 1}):
        problems.append(f"variable_prefix '{prefix}' is used by more than one instrument")
    codes = [inst.get("metadata_code") for inst in instruments.values() if inst.get("metadata_code")]
    for code in sorted({c for c in codes if codes.count(c) > 1}):
        problems.append(f"metadata_code '{code}' is used by more than one instrument; add a letter (e.g. {code}a, {code}b)")
    for iid, inst in instruments.items():
        for rec in (inst.get("identifiers") or {}).get("records", []):
            if rec["registry"] == "psyctests" and not __import__("re").fullmatch(r"10\.1037/t\d{5}-\d{3}", rec.get("id") or ""):
                problems.append(f"instruments/{iid}.json: PsycTests id must be its DOI, e.g. 10.1037/t22083-000")

    # Every instrument with item text must appear in the LICENSE.md table with the same license
    license_doc = library / "LICENSE.md"
    license_text = license_doc.read_text(encoding="utf-8") if license_doc.exists() else ""
    for iid, inst in instruments.items():
        basis = inst.get("access", {}).get("item_text_basis")
        if inst.get("access", {}).get("item_text_shareable") and basis:
            lic = basis.get("license", "")
            short = lic.split(" (")[0]
            if short and short not in license_text:
                problems.append(f"instruments/{iid}.json: item text license '{lic}' is not listed in LICENSE.md")

    # Retired constructs point to a construct that is still in use
    constructs_doc = load(library / "constructs.json")
    all_constructs = {c["id"]: c for c in constructs_doc.get("constructs", [])}
    for cid, c in all_constructs.items():
        rep = (c.get("retired") or {}).get("replaced_by")
        if rep and (rep not in all_constructs or all_constructs[rep].get("retired")):
            problems.append(f"constructs.json: {cid} is replaced_by '{rep}', which is not a construct in use")

    # The governance committee's construct-name reviews
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import naming_review
    problems += naming_review.problems(library)

    if problems:
        print(f"Library validation failed with {len(problems)} problem(s):")
        for p in problems:
            print(f"  - {p}")
        return 1
    open_checks = sum(
        len(load(p).get("review", {}).get("needs_check", []))
        for p in list((library / "instruments").glob("*.json")) + list((library / "evidence").glob("*/*.json"))
    )
    print(
        f"Library OK: {len(construct_ids)} constructs, {framework_count} frameworks, {len(instruments)} instruments, "
        f"{len(evidence_ids)} evidence records, {item_file_count} item files "
        f"({open_checks} open needs_check items)."
    )
    return 0


def load_vocabularies(source: str | None) -> dict | None:
    """The HuMeta profile's vocabularies.json from a path or URL, or None (with a warning) if unreadable."""
    source = source or VOCABULARIES_URL
    try:
        if source.startswith(("https://", "http://")):
            with urllib.request.urlopen(source, timeout=30) as response:
                return json.loads(response.read().decode("utf-8"))
        return json.loads(Path(source).read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - any failure means "skip the vocabulary checks"
        print(f"Warning: could not read the HuMeta vocabularies ({source}): {exc}. "
              "Vocabulary terms were not checked.", file=sys.stderr)
        return None


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Validate the HuMeta instrument library.")
    ap.add_argument("library", nargs="?", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--vocabularies", help="path or URL of the HuMeta profile's vocabularies.json")
    args = ap.parse_args()
    sys.exit(main(args.library, args.vocabularies))
