"""Acceptance + integration tests for the post-CSD-2
`regulatory_status.ukraine_registration` data block on every drug entity.

CSD-2 verified the NSZU/МОЗ Реєстр status of all 167 oncology drugs in
the OpenOnco KB. This suite enforces the 100%-bar acceptance criteria
(Section A), exercises the NSZU badge lookup helper end-to-end against
the live KB (Section B), and pins the high-level distribution numbers
that back the completion report (Section C).

Render-time-only contract: per CHARTER §8.3 these badges MUST NOT feed
the engine's treatment-selection logic. The tests deliberately verify
*schema + lookup behaviour* only — they do not call any rule-engine
code that would reintroduce that coupling.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
import yaml

from knowledge_base.engine._nszu import NszuBadge, effective_ua_value, lookup_nszu_status
from knowledge_base.validation.loader import load_content

REPO_ROOT = Path(__file__).parent.parent
KB_ROOT = REPO_ROOT / "knowledge_base" / "hosted" / "content"
DRUGS_DIR = KB_ROOT / "drugs"

# Freeze the audited cohort, not the size of the growing catalog. This
# manifest is the original point-in-time audit's list (73 + 52 + 42 IDs).
CSD2_COHORT_MANIFEST = REPO_ROOT / "docs/plans/archive/csd_2_categorization.md"
CSD2_AUDIT_DATE = date(2026, 4, 27)


@pytest.fixture(scope="module")
def csd2_drug_yamls(drug_yamls):
    ids = re.findall(r"^- (DRUG-[A-Z0-9-]+)\s*$",
                     CSD2_COHORT_MANIFEST.read_text(encoding="utf-8"), re.MULTILINE)
    assert len(ids) == len(set(ids)) == 167, "Historical CSD-2 manifest drift"
    cohort = [row for row in drug_yamls if row[1].get("id") in set(ids)]
    assert len(cohort) == 167, "Missing or duplicate audited CSD-2 drug IDs"
    assert {row[1]["id"] for row in cohort} == set(ids)
    return cohort


# Pathway keywords that satisfy the "unregistered drug must mention an
# access route" rule. Mix of EN + UA — clinicians authored notes in
# both. Lower-case substring match (see _has_pathway_keyword).
PATHWAY_KEYWORDS: tuple[str, ...] = (
    "named-patient",
    "named patient",
    "eap",
    "cross-border",
    "cross border",
    "trial",
    "charity",
    "import",
    "імпорт",
    "ввезення",
    "компасіон",
    "compassionate",
    "програм",  # "програма доступу", "програма раннього доступу"
)


# ── Loader fixtures ──────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def kb_entities() -> dict:
    """Load the entire KB once per module — the loader is the same one
    the engine uses, so passing this guarantees we test the data shape
    that lookup_nszu_status() actually receives at render time."""
    res = load_content(KB_ROOT)
    assert res.ok, (
        f"KB did not load cleanly: {len(res.schema_errors)} schema errors. "
        f"First few: {res.schema_errors[:3]}"
    )
    return res.entities_by_id


@pytest.fixture(scope="module")
def drug_files() -> list[Path]:
    return sorted(DRUGS_DIR.glob("*.yaml"))


@pytest.fixture(scope="module")
def drug_yamls(drug_files: list[Path]) -> list[tuple[str, dict, str]]:
    """List of (path_str, parsed_yaml, raw_text) for every drug file.

    Raw text is kept so the placeholder-string scan can run without
    re-reading. Parsed YAML is used for field-level assertions."""
    out: list[tuple[str, dict, str]] = []
    for f in drug_files:
        raw = f.read_text(encoding="utf-8")
        parsed = yaml.safe_load(raw) or {}
        out.append((str(f), parsed, raw))
    return out


def _ua_block(drug: dict) -> dict:
    """Convenience accessor for the per-drug ukraine_registration dict.
    Returns {} when the block is absent (so callers can assert against
    the actual key value)."""
    rs = drug.get("regulatory_status") or {}
    return rs.get("ukraine_registration") or {}


def _has_pathway_keyword(text: str) -> bool:
    """True iff `text` (case-insensitive) contains any pathway keyword.

    Used to validate that an unregistered drug surfaces *some* access
    route to the clinician (named-patient import, EAP, cross-border, …).
    Empty / None text fails by design."""
    if not text:
        return False
    lc = str(text).lower()
    return any(kw in lc for kw in PATHWAY_KEYWORDS)


# ───────────────────────────────────────────────────────────────────────
# Section A — Acceptance criteria from the CSD-2 spec (100% bar)
# ───────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("field,key", [
    ("registered", "registration_evidence"),
    ("reimbursed_nszu", "reimbursement_evidence"),
])
def test_all_drugs_have_explicit_regulatory_state(drug_yamls, field, key):
    """Unknown status must be explicit, scoped, and never silently derived."""
    failures = []
    for path, drug, _raw in drug_yamls:
        ua = _ua_block(drug)
        value = ua.get(field)
        if field not in ua or (value is not None and type(value) is not bool):
            failures.append(f"{drug.get('id', path)}: absent/invalid {field}={value!r}")
        elif value is None and (key not in ua or not str(ua.get("notes") or "").strip()):
            failures.append(f"{drug.get('id', path)}: unknown {field} needs evidence slot and notes")
    assert not failures, "Invalid regulatory status:\n  " + "\n  ".join(failures)


def test_csd2_cohort_retains_verification_stamp(csd2_drug_yamls):
    """Retain the historical cohort's date guard; never apply its exact date
    to drugs added later. A future CSD-2 refresh must deliberately update
    this historical checkpoint with the corresponding audit record."""
    failures = [
        f"{drug.get('id', path)}: last_verified={_ua_block(drug).get('last_verified')!r}"
        for path, drug, _raw in csd2_drug_yamls
        if _ua_block(drug).get("last_verified") != CSD2_AUDIT_DATE.isoformat()
    ]
    assert not failures, "CSD-2 cohort stamp changed:\n  " + "\n  ".join(failures)


def test_all_drugs_have_valid_verification_date(drug_yamls):
    """Each known claim requires independent evidence or a historical joint date."""
    failures = []
    for path, drug, _raw in drug_yamls:
        ua = _ua_block(drug)
        for field in ("registered", "reimbursed_nszu"):
            if ua.get(field) is not None and effective_ua_value(ua, field) is None:
                failures.append(f"{drug.get('id', path)}: {field} lacks valid evidence/date")
        if ua.get("last_verified") is not None:
            value = ua["last_verified"]
            try:
                stamp = date.fromisoformat(value)
                if value != stamp.isoformat() or not CSD2_AUDIT_DATE <= stamp <= datetime.now(UTC).date():
                    raise ValueError("noncanonical or out-of-range date")
                if any(ua.get(field) is None for field in ("registered", "reimbursed_nszu")):
                    raise ValueError("joint date attached to an unknown status")
            except (TypeError, ValueError):
                failures.append(f"{drug.get('id', path)}: invalid joint last_verified={value!r}")
    assert not failures, "Missing/invalid verification evidence:\n  " + "\n  ".join(failures)


def test_no_placeholder_strings_remain(drug_yamls):
    """The literal string `[verify-clinical-co-lead]` was an authoring
    stub. CSD-2 acceptance: zero remaining occurrences anywhere in any
    drug YAML."""
    placeholder = "[verify-clinical-co-lead]"
    failures: list[str] = []
    for path, drug, raw in drug_yamls:
        if placeholder in raw:
            failures.append(f"{drug.get('id', path)} contains {placeholder!r}")
    assert not failures, "Placeholder strings remain:\n  " + "\n  ".join(failures)


def test_reimbursed_drugs_have_indications(drug_yamls):
    """Every drug flagged `reimbursed_nszu=True` must list ≥1
    `reimbursement_indications` entry. NSZU онкопакет coverage is
    indication-scoped — empty list = "we believe it's covered but never
    wrote down for what" = unactionable for the badge layer."""
    failures: list[str] = []
    for path, drug, _raw in drug_yamls:
        ua = _ua_block(drug)
        if not ua.get("reimbursed_nszu"):
            continue
        inds = ua.get("reimbursement_indications") or []
        if not inds:
            failures.append(f"{drug.get('id', path)}: reimbursed_nszu=True but no indications")
    assert not failures, "Reimbursed drugs missing indications:\n  " + "\n  ".join(failures)


def test_unregistered_drugs_have_notes_pathway(drug_yamls):
    """Every drug flagged `registered=False` must mention at least one
    access pathway keyword somewhere in its notes (block-level or
    drug-level). The badge tooltip surfaces this excerpt to the
    clinician — without a keyword the patient's only signal is "✗ not
    registered" with no next-step guidance."""
    failures: list[str] = []
    for path, drug, _raw in drug_yamls:
        ua = _ua_block(drug)
        if ua.get("registered") is not False:
            continue
        # Concatenate all candidate fields where a pathway might be authored.
        haystack = " ".join(
            str(x or "")
            for x in (ua.get("notes"), drug.get("notes"))
        )
        if not _has_pathway_keyword(haystack):
            failures.append(
                f"{drug.get('id', path)}: registered=False but no pathway keyword in notes"
            )
    assert not failures, "Unregistered drugs lacking access-pathway notes:\n  " + "\n  ".join(failures)


# ───────────────────────────────────────────────────────────────────────
# Section B — NSZU badge logic (mirrors _nszu.py contract)
# ───────────────────────────────────────────────────────────────────────


# A small set of disease ids spread across haematology + solid tumours
# so we exercise both the DLBCL-style abbreviated stems and the longer
# Ukrainian full-name matches.
SAMPLE_DISEASE_IDS: tuple[str, ...] = (
    "DIS-DLBCL-NOS",
    "DIS-FL",
    "DIS-MM",
    "DIS-CLL",
    "DIS-OVARIAN",
    "DIS-PROSTATE",
    "DIS-BREAST",
    "DIS-NSCLC",
)


def test_lookup_returns_badge_for_every_drug(kb_entities):
    """Cartesian-product smoke: for every drug × every sample disease
    the helper must return a NszuBadge with the status field set. No
    exceptions, no None statuses, regardless of the drug's regulatory
    state. This catches regressions where a missing field (e.g. ua block
    fully absent) would crash the helper."""
    drugs = [
        (drug_id, info["data"])
        for drug_id, info in kb_entities.items()
        if drug_id.startswith("DRUG-")
    ]
    assert len(drugs) >= 167, f"Expected ≥167 drug entities (CSD-2 baseline), got {len(drugs)}"
    valid_statuses = {"covered", "partial", "oop", "not-registered", "unknown", "reimbursement-unknown"}

    failures: list[str] = []
    for drug_id, drug_data in drugs:
        for disease_id in SAMPLE_DISEASE_IDS:
            disease_info = kb_entities.get(disease_id)
            disease_names = (disease_info["data"].get("names") if disease_info else None) or {}
            try:
                badge = lookup_nszu_status(drug_data, disease_id, disease_names=disease_names)
            except Exception as e:  # noqa: BLE001
                failures.append(f"{drug_id} × {disease_id}: raised {type(e).__name__}: {e}")
                continue
            if not isinstance(badge, NszuBadge):
                failures.append(f"{drug_id} × {disease_id}: returned {type(badge).__name__}, not NszuBadge")
                continue
            if badge.status not in valid_statuses:
                failures.append(f"{drug_id} × {disease_id}: invalid status {badge.status!r}")
            if not badge.label:
                failures.append(f"{drug_id} × {disease_id}: empty label")
    assert not failures, "lookup_nszu_status failures:\n  " + "\n  ".join(failures[:30])


# Spot-check sets — chosen from drugs that the audit + categorization
# locked in as falling clearly into one bucket. A re-categorization of
# any of these (e.g. axi-cel becomes registered in a future quarter)
# means this list also has to be revisited in the next CSD refresh.
_NOT_REGISTERED_SPOT_CHECK = (
    "DRUG-AXICABTAGENE-CILOLEUCEL",
    "DRUG-TECLISTAMAB",
    "DRUG-TISAGENLECLEUCEL",
    "DRUG-MOSUNETUZUMAB",
    "DRUG-GILTERITINIB",
)


_OOP_SPOT_CHECK = (
    "DRUG-ALPELISIB",
    "DRUG-BRIGATINIB",
    "DRUG-DEGARELIX",
    "DRUG-RAMUCIRUMAB",
    "DRUG-TRIFLURIDINE-TIPIRACIL",
)


def test_unregistered_drug_returns_not_registered_badge(kb_entities):
    """Spot-check ~5 drugs that CSD-2 marked registered=False — the
    helper must return status='not-registered' regardless of the
    patient's disease (no indication match path is reachable when
    registered=False)."""
    for drug_id in _NOT_REGISTERED_SPOT_CHECK:
        info = kb_entities.get(drug_id)
        assert info is not None, f"{drug_id} missing from KB"
        ua = _ua_block(info["data"])
        # Sanity-pin the data assumption — if this fires, the data moved
        # and the spot-check list needs a refresh, not the helper.
        assert ua.get("registered") is False, f"{drug_id} no longer registered=False — refresh spot-check"
        badge = lookup_nszu_status(info["data"], "DIS-DLBCL-NOS")
        assert badge.status == "not-registered", f"{drug_id}: got {badge.status!r}"
        assert badge.indication_match is None
        assert badge.label.startswith("✗")


def test_oop_drug_returns_oop_badge(kb_entities):
    """Spot-check ~5 drugs that are registered=True, reimbursed_nszu=
    False (out-of-pocket). Helper must return 'oop' independent of
    disease."""
    for drug_id in _OOP_SPOT_CHECK:
        info = kb_entities.get(drug_id)
        assert info is not None, f"{drug_id} missing from KB"
        ua = _ua_block(info["data"])
        assert ua.get("registered") is True, f"{drug_id} no longer registered=True — refresh spot-check"
        assert ua.get("reimbursed_nszu") is False, f"{drug_id} no longer reimbursed=False — refresh spot-check"
        badge = lookup_nszu_status(info["data"], "DIS-DLBCL-NOS")
        assert badge.status == "oop", f"{drug_id}: got {badge.status!r}"
        assert "Поза НСЗУ" in badge.label


def test_covered_drug_returns_covered_badge_when_disease_matches_indication(kb_entities):
    """Rituximab × DLBCL is the canonical covered case: the
    reimbursement_indications list contains 'Дифузна великоклітинна
    B-клітинна лімфома (R-CHOP)' which substring-matches the disease's
    Ukrainian name."""
    drug_info = kb_entities["DRUG-RITUXIMAB"]
    disease_info = kb_entities["DIS-DLBCL-NOS"]
    badge = lookup_nszu_status(
        drug_info["data"],
        "DIS-DLBCL-NOS",
        disease_names=disease_info["data"].get("names") or {},
    )
    assert badge.status == "covered", badge
    assert badge.indication_match is not None
    assert "Дифузна великоклітинна" in badge.indication_match
    assert badge.label.startswith("✓")


def test_partial_drug_returns_partial_when_disease_doesnt_match(kb_entities):
    """Olaparib is registered+reimbursed (post-CSD-2 fix) for ovarian
    BRCA1/2 + breast BRCA1/2 — but NOT for pancreatic adenocarcinoma.
    Lookup with a synthetic pancreatic disease must yield 'partial'.

    `DIS-PANCREATIC` doesn't exist in the KB (the real id is `DIS-PDAC`)
    — using a non-resolvable id is exactly the safety case the helper
    handles via `disease_names`. We pass synthetic Ukrainian + English
    names that genuinely don't appear in olaparib's indication list."""
    drug_info = kb_entities["DRUG-OLAPARIB"]
    ua = _ua_block(drug_info["data"])
    # Pin the data assumption so a future CSD step that adds pancreatic
    # to olaparib's NSZU list fails this test loudly instead of silently.
    assert ua.get("reimbursed_nszu") is True, "olaparib should still be reimbursed_nszu=True"
    inds_concat = " ".join(ua.get("reimbursement_indications") or []).lower()
    assert "підшлунков" not in inds_concat, "pancreatic now in olaparib indications — refresh test"

    badge = lookup_nszu_status(
        drug_info["data"],
        "DIS-PANCREATIC",
        disease_names={
            "preferred": "Pancreatic adenocarcinoma",
            "ukrainian": "Аденокарцинома підшлункової залози",
        },
    )
    assert badge.status == "partial", badge
    assert badge.indication_match is None
    assert "не для цього показання" in badge.label


# ───────────────────────────────────────────────────────────────────────
# Section C — Completion-report data integrity
# ───────────────────────────────────────────────────────────────────────


def _count_states(drug_yamls: Iterable[tuple[str, dict, str]]) -> dict[str, int]:
    counts = {"total": 0, "registered": 0, "reimbursed": 0, "oop": 0, "not_registered": 0}
    for _path, drug, _raw in drug_yamls:
        ua = _ua_block(drug)
        counts["total"] += 1
        reg = bool(ua.get("registered"))
        reim = bool(ua.get("reimbursed_nszu"))
        if reg:
            counts["registered"] += 1
        if reim:
            counts["reimbursed"] += 1
        if reg and not reim:
            counts["oop"] += 1
        if not reg:
            counts["not_registered"] += 1
    return counts


def test_total_drug_count_167(drug_yamls):
    """The CSD-2 baseline audited 167 drugs. Solid-tumor expansion (CSD-3..7)
    has since grown the catalog to ~216 drugs (2026-04-27). The test now
    enforces the floor (≥167) rather than an exact pin so adding new drugs
    via the audit pipeline doesn't break CI; rename / replace the test
    when the next baseline is locked."""
    assert len(drug_yamls) >= 167, (
        f"Expected ≥167 drug YAMLs (CSD-2 floor), got {len(drug_yamls)}"
    )


def test_csd2_cohort_registration_baseline(csd2_drug_yamls):
    """Protect the 123 registered records reported by the original cohort
    audit; new agents cannot dilute this checkpoint."""
    counts = _count_states(csd2_drug_yamls)
    assert counts["registered"] >= 123, (
        f"CSD-2 registered records: {counts['registered']}/167; expected ≥123 "
        "(document any source-grounded baseline change)"
    )


def test_csd2_cohort_reimbursement_baseline(csd2_drug_yamls):
    """Protect the original 108 reimbursed records, independent of how many
    new therapies are added. The historical completion report is not a
    current reimbursement-rate estimate."""
    counts = _count_states(csd2_drug_yamls)
    assert counts["reimbursed"] >= 108, (
        f"CSD-2 reimbursed records: {counts['reimbursed']}/167; expected ≥108 "
        "(document any source-grounded baseline change)"
    )


def test_reimbursed_drugs_are_registered(drug_yamls):
    """All current records, not just the historical cohort, must be
    internally consistent. Do not inflate reimbursement to meet quotas."""
    failures = [
        drug.get("id", path)
        for path, drug, _raw in drug_yamls
        if _ua_block(drug).get("reimbursed_nszu") is True
        and _ua_block(drug).get("registered") is not True
    ]
    assert not failures, "Reimbursed without registration:\n  " + "\n  ".join(failures)
