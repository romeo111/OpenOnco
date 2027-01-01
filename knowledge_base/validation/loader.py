"""YAML loader + Pydantic validation + referential integrity check.

Usage:
    python -m knowledge_base.validation.loader knowledge_base/hosted/content
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml
from pydantic import ValidationError

# LibYAML implements the same safe YAML constructors with a compiled parser.
# Keep the portable safe loader for environments without the extension.
_SAFE_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

from knowledge_base.schemas import ENTITY_BY_DIR
from knowledge_base.schemas.biomarker_actionability import (
    normalize_legacy_biomarker_actionability_payload,
)
from knowledge_base.schemas.indication import normalize_legacy_indication_payload
from knowledge_base.schemas.regimen import normalize_legacy_regimen_payload
from knowledge_base.schemas.source import normalize_legacy_source_payload


# Days after which a `review_status: reviewed` Handbook entity should be
# transitioned to `needs_refresh`. Per HANDBOOK_MODE_SPEC §4 — annual
# refresh cycle is the standard for educational clinical content.
HANDBOOK_REVIEW_STALE_DAYS = 365


# Which fields on which entity types carry IDs that must resolve elsewhere.
# Keys are dir names under hosted/content/; values are the entity_dir_name
# of the target, expected in a specific field or nested path.
#
# This is explicit (not reflection-based) so we can control what we check
# and produce useful messages. Extend as entities grow.
REF_FIELDS: dict[str, list[tuple[str, str]]] = {
    # (dotted field path relative to YAML root, target entity dir)
    "indications": [
        ("recommended_regimen", "regimens"),
        ("applicable_to.disease_id", "diseases"),
        # sources is list[Citation]; handled specially
    ],
    "regimens": [
        # components list handled specially (list of RegimenComponent.drug_id)
        ("monitoring_schedule_id", "monitoring"),
    ],
    "algorithms": [
        ("applicable_to_disease", "diseases"),
        ("default_indication", "indications"),
        ("alternative_indication", "indications"),
        # output_indications handled specially (list)
    ],
    "contraindications": [
        # affects_indications, affects_drugs, affects_regimens handled specially
    ],
    "redflags": [
        # shifts_algorithm handled specially
    ],
    "supportive_care": [
        # standard_intervention.drug_id handled specially
    ],
    "monitoring": [
        ("linked_to_regimen", "regimens"),
    ],
    "biomarkers": [],
    "biomarker_actionability": [
        ("biomarker_id", "biomarkers"),
        ("disease_id", "diseases"),
        # primary_sources handled specially (list of SRC-* IDs, ≥1 required)
    ],
    "tests": [],
    "drugs": [],
    "drug_indications": [
        ("drug_id", "drugs"),
        ("indication_id", "indications"),
        ("disease_id", "diseases"),
    ],
    "diseases": [],
    "sources": [],
    "workups": [
        # required_tests handled specially (list of Test IDs)
    ],
    "handbook_chapters": [
        # disease_ids, source_ids, and linked_entities handled specially
    ],
    "handbook_questions": [
        ("chapter_id", "handbook_chapters"),
        # source_ids and linked_entity_ids handled specially
    ],
    "reviewers": [],
    # §17 ratified 2026-05-07 — Surgery + RadiationCourse first-class entities.
    "procedures": [
        # applicable_diseases handled specially (list of Disease IDs)
    ],
    "radiation_courses": [
        ("concurrent_chemo_regimen", "regimens"),
    ],
}


# Entity types whose `reviewer_signoffs[]` items carry FK reviewer_ids that
# must resolve to a ReviewerProfile (REV-*) under reviewers/. This list
# mirrors the schema migration in CSD-5 (see schemas/_reviewer_signoff.py).
# Legacy YAML with `reviewer_signoffs: 0` is coerced to [] by the schema
# validator and produces no ref-check work here.
REVIEWER_SIGNOFF_TYPES: tuple[str, ...] = (
    "indications",
    "algorithms",
    "regimens",
    "redflags",
    "biomarker_actionability",
)


# PR4 — citation-verifier slice 1: SRC-* referential integrity
#
# `_SRC_TOKEN_RE` is greedy (`+`) so multi-segment IDs like
# `SRC-NCCN-BCELL-2025` capture in one token, not in pieces. The trailing
# `(?=$|[^A-Z0-9_-])` is a manual word-end so we don't truncate at digits.
_SRC_TOKEN_RE = re.compile(r"\bSRC-[A-Z0-9_-]+(?=$|[^A-Z0-9_-])")

# Banned-source IDs per CHARTER §2 (non-commercial-only KB) — referencing
# any of these as an unresolved citation gets a "banned" hint instead of
# "did you mean…" or "file a stub". Note: `SRC-ONCOKB` IS currently defined
# as a Source entity (legacy migration metadata), so structural references
# resolve normally; banned-detection only fires on UNRESOLVED IDs that
# happen to match one of these names.
BANNED_SOURCE_IDS: frozenset[str] = frozenset({
    "SRC-ONCOKB",
    "SRC-SNOMED",
    "SRC-MEDDRA",
})

# Narrative free-text fields where authors mention SRC-XXX inline. The
# loader scans these for unresolved tokens (warn-only by default — see
# `strict_source_refs` on `load_content`).
_NARRATIVE_FIELDS: tuple[str, ...] = (
    "notes",
    "evidence_summary",
    "rationale",
)


def _levenshtein(a: str, b: str, cap: int = 3) -> int:
    """Bounded Levenshtein. Returns `cap` if distance ≥ cap (so we don't
    waste cycles on long mismatches). Used only for typo suggestions on
    unresolved SRC-* IDs — call sites compare ≤ 2.
    """
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if abs(la - lb) >= cap:
        return cap
    # Standard DP, single-row optimization
    prev = list(range(lb + 1))
    for i, ca in enumerate(a, 1):
        curr = [i] + [0] * lb
        row_min = curr[0]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            curr[j] = min(
                prev[j] + 1,        # deletion
                curr[j - 1] + 1,    # insertion
                prev[j - 1] + cost, # substitution
            )
            if curr[j] < row_min:
                row_min = curr[j]
        if row_min >= cap:
            return cap
        prev = curr
    return min(prev[lb], cap)


def _categorize_unresolved_src(
    ref: str, known_src_ids: set[str]
) -> tuple[str, str]:
    """Bucket an unresolved SRC-* token + format the actionable hint.

    Returns ``(category, hint)`` where category is one of:
      - ``"banned"``   — matches CHARTER §2 banned list
      - ``"typo"``     — Levenshtein ≤ 2 to a known SRC-* ID
      - ``"gap"``      — neither; authentic missing Source entity
    """
    if ref in BANNED_SOURCE_IDS:
        return "banned", "banned per CHARTER §2 — non-commercial KB only"

    best: tuple[int, str] | None = None
    for known in known_src_ids:
        d = _levenshtein(ref, known, cap=3)
        if d <= 2 and (best is None or d < best[0]):
            best = (d, known)
            if d == 1:
                break
    if best is not None:
        return "typo", f"did you mean {best[1]!r}?"

    return "gap", f"file a source_stub_{ref.lower()}.yaml under sources/"


def _format_unresolved_src_msg(
    ref: str,
    field_label: str,
    known_src_ids: set[str],
) -> str:
    """Standard error/warning text for an unresolved SRC-* citation.

    Format anchors test #1's substring assertion ('Unresolved citation ref').
    """
    _category, hint = _categorize_unresolved_src(ref, known_src_ids)
    return (
        f"Unresolved citation ref {ref!r} at field {field_label!r} — "
        f"no entity defined under sources/. Hint: {hint}"
    )


@dataclass
class LoadResult:
    entities_by_id: dict[str, dict] = field(default_factory=dict)
    # id -> {"type": "diseases", "data": {...raw yaml...}, "path": Path}
    schema_errors: list[tuple[Path, str]] = field(default_factory=list)
    ref_errors: list[tuple[Path, str]] = field(default_factory=list)
    # Exact missing foreign keys, kept separately so a packaged, partially
    # loaded KB can distinguish deferred modules from broken references.
    missing_refs: list[tuple[Path, str, str, str | None]] = field(default_factory=list)
    contract_errors: list[tuple[Path, str]] = field(default_factory=list)
    contract_warnings: list[tuple[Path, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not (self.schema_errors or self.ref_errors or self.contract_errors)


def _extract(obj: dict, dotted: str):
    cur = obj
    for part in dotted.split("."):
        if cur is None:
            return None
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


def _sync_regimen_phases_to_components(raw: dict) -> None:
    """Phases-aware regimen migration back-compat shim.

    PR2/PR3 of regimen-phases-refactor migrated 18 high-stakes regimens to
    `phases: [...]` shape with `components: []` at the top level. The render
    layer iterates `phases` preferentially via `_iter_regimen_components`,
    but **engine-side consumers** read `regimen_data["components"]` directly
    (e.g., `test_burkitt_engine::test_codoxm_ivac_includes_methotrexate`,
    `test_mcl_engine::test_intensive_regimen_uses_alternating_chop_dhap`).

    To keep both consumer styles working without touching ~30 engine code
    sites, we **populate `components` as the flat concatenation of
    `phases[*].components`** when phases is authored and components is empty.
    The render layer is unaffected (still iterates phases first); engine
    code that reads components keeps seeing the same drug list it used to.

    No-op for legacy regimens (phases empty, components populated) and for
    regimens that explicitly authored both fields.
    """
    phases = raw.get("phases") or []
    if not phases:
        return  # legacy shape; components is already canonical
    components = raw.get("components") or []
    if components:
        return  # both populated; treat phases as canonical, leave alone
    flat: list[dict] = []
    for phase in phases:
        if not isinstance(phase, dict):
            continue
        for comp in phase.get("components") or []:
            if isinstance(comp, dict):
                flat.append(comp)
    if flat:
        raw["components"] = flat


# Module-level cache: load_content() walks ~1700 YAMLs and Pydantic-validates
# every one (~3.7s on the current KB), and engine entry points (generate_plan,
# orchestrate_mdt, generate_diagnostic_brief, evaluate_partial) each call it
# fresh on every invocation. A batch build of 99 × 2 cases issues ~400 such
# calls — over an hour of redundant CPU work in aggregate.
#
# Caching is keyed on the *resolved* path PLUS the strict-flag, so toggling
# `strict_source_refs` between calls returns fresh results. Tests that
# need a fresh load (e.g., after writing a temporary KB to a tmp_path) call
# `clear_load_cache()` explicitly.
_LOAD_CACHE: dict[tuple[Path, bool], "LoadResult"] = {}


def clear_load_cache() -> None:
    """Drop all cached LoadResults. Call between tests that mutate the KB
    on disk and re-load it."""
    _LOAD_CACHE.clear()


def load_content(
    root: Path,
    *,
    strict_source_refs: bool = False,
) -> LoadResult:
    """Walk hosted/content/, validate each YAML against its schema, then do
    a referential-integrity pass. Result is cached per (resolved-root,
    strict_source_refs) tuple — re-calls with the same KB return the same
    instance.

    Parameters
    ----------
    strict_source_refs:
        Structured source foreign keys always land in `result.ref_errors`:
        a missing source must never permit a clinical plan. When False
        (default), unresolved SRC-* tokens found only in narrative prose
        land in `result.contract_warnings`. When True, those narrative
        tokens also land in `result.ref_errors`, suitable for a fully
        source-complete production gate.
    """
    key = (Path(root).resolve(), bool(strict_source_refs))
    cached = _LOAD_CACHE.get(key)
    if cached is not None:
        return cached
    result = _load_content_impl(key[0], strict_source_refs=key[1])
    _LOAD_CACHE[key] = result
    return result


def _load_content_impl(
    root: Path,
    *,
    strict_source_refs: bool = False,
) -> LoadResult:
    """The real loader (uncached). Public callers go through `load_content`."""
    result = LoadResult()

    # Pass 1: load + validate
    for entity_dir, model in ENTITY_BY_DIR.items():
        d = root / entity_dir
        if not d.is_dir():
            continue
        # Recursive — entity types like redflags/ permit subfolders
        # (e.g., redflags/universal/) for organizing cross-disease flags.
        for path in sorted(d.rglob("*.yaml")):
            try:
                raw = yaml.load(path.read_text(encoding="utf-8"), Loader=_SAFE_YAML_LOADER)
            except yaml.YAMLError as e:
                result.schema_errors.append((path, f"YAML parse error: {e}"))
                continue

            if not isinstance(raw, dict):
                result.schema_errors.append((path, "Root is not a mapping"))
                continue

            if entity_dir == "regimens":
                raw = normalize_legacy_regimen_payload(raw)
            elif entity_dir == "indications":
                raw = normalize_legacy_indication_payload(raw)
            elif entity_dir == "sources":
                raw = normalize_legacy_source_payload(raw)
            elif entity_dir == "biomarker_actionability":
                raw = normalize_legacy_biomarker_actionability_payload(raw)

            try:
                model.model_validate(raw)
            except ValidationError as e:
                result.schema_errors.append((path, str(e)))
                continue

            # Phases-aware regimen migration back-compat shim — see
            # _sync_regimen_phases_to_components docstring above.
            if entity_dir == "regimens":
                _sync_regimen_phases_to_components(raw)

            entity_id = raw.get("id")
            if not entity_id:
                result.schema_errors.append((path, "Missing 'id' field"))
                continue
            if entity_id in result.entities_by_id:
                existing = result.entities_by_id[entity_id]["path"]
                result.schema_errors.append(
                    (path, f"Duplicate id '{entity_id}' — already seen at {existing}")
                )
                continue

            result.entities_by_id[entity_id] = {
                "type": entity_dir,
                "data": raw,
                "path": path,
            }

    # Pass 2: referential integrity
    by_type: dict[str, set[str]] = {}
    for eid, info in result.entities_by_id.items():
        by_type.setdefault(info["type"], set()).add(eid)

    # PR4 — SRC-* index, used for typo-suggestion + structural resolution
    known_src_ids: set[str] = by_type.get("sources", set())

    def check_ref(path: Path, ref_id, target_type: str, field_label: str) -> None:
        if ref_id is None or ref_id == "":
            return
        if ref_id not in result.entities_by_id:
            # SRC-* citations get enriched diagnostics (typo / banned / gap)
            # and respect the `strict_source_refs` toggle.
            if (
                target_type == "sources"
                and isinstance(ref_id, str)
                and ref_id.startswith("SRC-")
            ):
                msg = _format_unresolved_src_msg(ref_id, field_label, known_src_ids)
                # This path is only reached from typed source-reference
                # fields (for example, `sources[]`). Unlike a prose mention,
                # a dangling FK can affect provenance of an engine decision
                # and must always make the KB invalid.
                result.ref_errors.append((path, msg))
                return
            msg = f"{field_label}: '{ref_id}' not found in any loaded entity"
            result.ref_errors.append((path, msg))
            result.missing_refs.append((path, msg, str(ref_id), target_type))
            return
        actual_type = result.entities_by_id[ref_id]["type"]
        if actual_type != target_type:
            result.ref_errors.append(
                (path,
                 f"{field_label}: '{ref_id}' found but as {actual_type}, expected {target_type}")
            )

    def check_any_ref(path: Path, ref_id, field_label: str) -> None:
        if ref_id is None or ref_id == "":
            return
        if ref_id not in result.entities_by_id:
            msg = f"{field_label}: '{ref_id}' not found in any loaded entity"
            result.ref_errors.append((path, msg))
            result.missing_refs.append((path, msg, str(ref_id), None))

    for eid, info in result.entities_by_id.items():
        etype = info["type"]
        data = info["data"]
        path = info["path"]

        for dotted, target in REF_FIELDS.get(etype, []):
            val = _extract(data, dotted)
            if val is None:
                continue
            check_ref(path, val, target, dotted)

        # Entity-specific special cases
        if etype == "regimens":
            for i, comp in enumerate(data.get("components") or []):
                check_ref(path, comp.get("drug_id"), "drugs", f"components[{i}].drug_id")
            for sid in data.get("mandatory_supportive_care") or []:
                if isinstance(sid, str) and not sid.startswith("SUP-"):
                    result.contract_warnings.append((
                        path,
                        "mandatory_supportive_care[] carries legacy free text; "
                        f"convert to a SUP-* SupportiveCare entity when authored: {sid!r}",
                    ))
                    continue
                check_ref(path, sid, "supportive_care", "mandatory_supportive_care[]")
            # PR4 — dose_adjustments[].source_refs[] are SRC-* citations.
            # Drafts skip resolution because authors leave SRC-TODO placeholders.
            if not data.get("draft"):
                for da_i, adj in enumerate(data.get("dose_adjustments") or []):
                    if not isinstance(adj, dict):
                        continue
                    for j, sid in enumerate(adj.get("source_refs") or []):
                        if isinstance(sid, str):
                            check_ref(
                                path,
                                sid,
                                "sources",
                                f"dose_adjustments[{da_i}].source_refs[{j}]",
                            )
        elif etype == "algorithms":
            for sid in data.get("output_indications") or []:
                check_ref(path, sid, "indications", "output_indications[]")
        elif etype == "drug_indications":
            for i, regimen_id in enumerate(data.get("regimen_ids") or []):
                check_ref(path, regimen_id, "regimens", f"regimen_ids[{i}]")
            for i, source_id in enumerate(data.get("evidence_sources") or []):
                check_ref(path, source_id, "sources", f"evidence_sources[{i}]")
            for status_i, status in enumerate(data.get("statuses") or []):
                if not isinstance(status, dict):
                    continue
                for source_i, source_id in enumerate(status.get("source_ids") or []):
                    check_ref(
                        path,
                        source_id,
                        "sources",
                        f"statuses[{status_i}].source_ids[{source_i}]",
                    )

            indication_info = result.entities_by_id.get(data.get("indication_id"))
            indication = indication_info.get("data") if indication_info else None
            applicable = indication.get("applicable_to") if isinstance(indication, dict) else None
            indication_disease_id = (
                applicable.get("disease_id") if isinstance(applicable, dict) else None
            )
            if indication_disease_id and indication_disease_id != data.get("disease_id"):
                result.contract_errors.append((
                    path,
                    "disease_id must match indication.applicable_to.disease_id "
                    f"({data.get('disease_id')!r} != {indication_disease_id!r})",
                ))
        elif etype == "indications":
            for i, cit in enumerate(data.get("sources") or []):
                if isinstance(cit, dict):
                    check_ref(path, cit.get("source_id"), "sources", f"sources[{i}].source_id")
                elif isinstance(cit, str):
                    check_ref(path, cit, "sources", f"sources[{i}]")
            for sid in data.get("hard_contraindications") or []:
                if isinstance(sid, str) and not sid.startswith("CI-"):
                    result.contract_warnings.append((
                        path,
                        "hard_contraindications[] carries legacy free text; "
                        f"convert to a CI-* Contraindication entity when authored: {sid!r}",
                    ))
                    continue
                check_ref(path, sid, "contraindications", "hard_contraindications[]")
            for sid in data.get("red_flags_triggering_alternative") or []:
                if isinstance(sid, str) and not sid.startswith("RF-"):
                    result.contract_warnings.append((
                        path,
                        "red_flags_triggering_alternative[] carries legacy free text; "
                        f"convert to an RF-* RedFlag entity when authored: {sid!r}",
                    ))
                    continue
                check_ref(path, sid, "redflags", "red_flags_triggering_alternative[]")
            for sid in data.get("required_tests") or []:
                if isinstance(sid, str) and not sid.startswith("TEST-"):
                    result.contract_warnings.append((
                        path,
                        "required_tests[] carries legacy free text; "
                        f"convert to a TEST-* entity when authored: {sid!r}",
                    ))
                    continue
                check_ref(path, sid, "tests", "required_tests[]")
            for sid in data.get("desired_tests") or []:
                if isinstance(sid, str) and not sid.startswith("TEST-"):
                    result.contract_warnings.append((
                        path,
                        "desired_tests[] carries legacy free text; "
                        f"convert to a TEST-* entity when authored: {sid!r}",
                    ))
                    continue
                check_ref(path, sid, "tests", "desired_tests[]")
            # §17 ratified 2026-05-07 — phased indications. Each phase's
            # populated FK (regimen_id / surgery_id / radiation_id) must
            # resolve to its target entity type (planning doc §2.4 rules
            # 1-3). The Pydantic model validator on IndicationPhase already
            # enforced exactly-one-FK; here we only check ref-integrity of
            # whichever was set.
            for i, phase in enumerate(data.get("phases") or []):
                if not isinstance(phase, dict):
                    continue
                if phase.get("regimen_id") is not None:
                    check_ref(
                        path, phase["regimen_id"], "regimens",
                        f"phases[{i}].regimen_id",
                    )
                if phase.get("surgery_id") is not None:
                    check_ref(
                        path, phase["surgery_id"], "procedures",
                        f"phases[{i}].surgery_id",
                    )
                if phase.get("radiation_id") is not None:
                    check_ref(
                        path, phase["radiation_id"], "radiation_courses",
                        f"phases[{i}].radiation_id",
                    )
        elif etype == "procedures":
            # §17 ratified 2026-05-07 — Surgery.applicable_diseases must
            # resolve to Disease entities (planning doc §2.4 rule 5).
            for i, did in enumerate(data.get("applicable_diseases") or []):
                if isinstance(did, str):
                    check_ref(
                        path, did, "diseases",
                        f"applicable_diseases[{i}]",
                    )
        elif etype == "contraindications":
            for sid in data.get("affects_indications") or []:
                check_ref(path, sid, "indications", "affects_indications[]")
            for sid in data.get("affects_drugs") or []:
                check_ref(path, sid, "drugs", "affects_drugs[]")
            for sid in data.get("affects_regimens") or []:
                check_ref(path, sid, "regimens", "affects_regimens[]")
        elif etype == "redflags":
            for sid in data.get("shifts_algorithm") or []:
                check_ref(path, sid, "algorithms", "shifts_algorithm[]")
        elif etype == "supportive_care":
            si = data.get("standard_intervention")
            if isinstance(si, dict):
                check_ref(path, si.get("drug_id"), "drugs", "standard_intervention.drug_id")
            for alt in data.get("alternatives") or []:
                if isinstance(alt, dict):
                    check_ref(path, alt.get("drug_id"), "drugs", "alternatives[].drug_id")
        elif etype == "biomarker_actionability":
            primary = data.get("primary_sources") or []
            if not primary:
                result.ref_errors.append(
                    (path, f"{eid}: primary_sources is empty (≥1 SRC-* required)")
                )
            for i, sid in enumerate(primary):
                check_ref(path, sid, "sources", f"primary_sources[{i}]")
            # PR4 — evidence_sources[].source are SRC-* citations (CIViC,
            # NCCN, OncoKB legacy, …). Drafts skip; authors may leave
            # placeholders during reconstruction.
            if not data.get("draft"):
                for j, es in enumerate(data.get("evidence_sources") or []):
                    if not isinstance(es, dict):
                        continue
                    sid = es.get("source")
                    if isinstance(sid, str):
                        check_ref(
                            path,
                            sid,
                            "sources",
                            f"evidence_sources[{j}].source",
                        )
        elif etype == "workups":
            for sid in data.get("required_tests") or []:
                check_ref(path, sid, "tests", "required_tests[]")
            roles_block = data.get("triggers_mdt_roles") or {}
            # role IDs are NOT validated against KB entities — they're a
            # closed enum in mdt_orchestrator._ROLE_CATALOG, not KB content

        elif etype == "handbook_chapters":
            for i, did in enumerate(data.get("disease_ids") or []):
                check_ref(path, did, "diseases", f"disease_ids[{i}]")
            for i, sid in enumerate(data.get("source_ids") or []):
                check_ref(path, sid, "sources", f"source_ids[{i}]")
            linked = data.get("linked_entities") or {}
            linked_targets = {
                "diseases": "diseases",
                "algorithms": "algorithms",
                "indications": "indications",
                "regimens": "regimens",
                "redflags": "redflags",
                "biomarkers": "biomarkers",
                "workups": "workups",
                "tests": "tests",
            }
            for field_name, target_type in linked_targets.items():
                for i, ref_id in enumerate(linked.get(field_name) or []):
                    check_ref(
                        path,
                        ref_id,
                        target_type,
                        f"linked_entities.{field_name}[{i}]",
                    )
            for section_i, section in enumerate(data.get("sections") or []):
                if not isinstance(section, dict):
                    continue
                for i, sid in enumerate(section.get("source_ids") or []):
                    check_ref(path, sid, "sources", f"sections[{section_i}].source_ids[{i}]")
                for i, ref_id in enumerate(section.get("linked_entity_ids") or []):
                    check_any_ref(path, ref_id, f"sections[{section_i}].linked_entity_ids[{i}]")
        elif etype == "handbook_questions":
            for i, sid in enumerate(data.get("source_ids") or []):
                check_ref(path, sid, "sources", f"source_ids[{i}]")
            for i, ref_id in enumerate(data.get("linked_entity_ids") or []):
                check_any_ref(path, ref_id, f"linked_entity_ids[{i}]")

        # Handbook review-workflow cross-checks (HANDBOOK_MODE_SPEC §4):
        # validate reviewer_id refs and surface stale `reviewed` content
        # so it can be transitioned to `needs_refresh`. The schema already
        # rejects status/metadata mismatches; here we do the cross-entity
        # and time-sensitive checks.
        if etype in {"handbook_chapters", "handbook_questions"}:
            for i, signoff in enumerate(data.get("reviewer_signoffs") or []):
                if not isinstance(signoff, dict):
                    continue
                rid = signoff.get("reviewer_id")
                if rid:
                    check_ref(path, rid, "reviewers", f"reviewer_signoffs[{i}].reviewer_id")
            review_status = data.get("review_status", "draft")
            last_reviewed = data.get("last_reviewed")
            if review_status == "reviewed" and last_reviewed:
                try:
                    review_date = date.fromisoformat(str(last_reviewed).split("T", 1)[0])
                except (TypeError, ValueError):
                    result.contract_warnings.append(
                        (path, f"{eid}: last_reviewed={last_reviewed!r} is not a valid ISO date")
                    )
                else:
                    age_days = (date.today() - review_date).days
                    if age_days > HANDBOOK_REVIEW_STALE_DAYS:
                        result.contract_warnings.append((
                            path,
                            f"{eid}: last_reviewed={last_reviewed} is {age_days} days old "
                            f"(>{HANDBOOK_REVIEW_STALE_DAYS}-day threshold); transition to "
                            "review_status: needs_refresh"
                        ))
            if review_status == "draft":
                result.contract_warnings.append(
                    (path, f"{eid}: handbook draft — needs clinical review before merge")
                )

        # Generic top-level sources list (lots of entities have it).
        # Drafts skip ref-check on sources because authors leave SRC-TODO
        # placeholders during scaffolding; the contract pass still emits
        # a draft warning so the work-in-progress is visible.
        if etype != "indications" and not data.get("draft"):
            for i, sid in enumerate(data.get("sources") or []):
                if isinstance(sid, str):
                    check_ref(path, sid, "sources", f"sources[{i}]")

        # CSD-5: structured reviewer_signoffs[] — every reviewer_id must
        # resolve to a ReviewerProfile entity. Legacy `reviewer_signoffs: 0`
        # is coerced to [] by the schema validator before we see it here,
        # but the raw YAML may still hold `0`; skip non-list values.
        # Structured clinical_claims[] are field-local provenance records.
        # Unlike narrative prose, their source_ids are explicit foreign keys:
        # a typed claim with a dangling source must not silently look
        # evidence-backed. Duplicate claim IDs within one entity would make a
        # future release graph/database mirror ambiguous, so reject them too.
        claims = data.get("clinical_claims") or []
        if isinstance(claims, list):
            seen_claim_ids: set[str] = set()
            for i, claim in enumerate(claims):
                if not isinstance(claim, dict):
                    continue
                claim_id = claim.get("claim_id")
                if isinstance(claim_id, str):
                    if claim_id in seen_claim_ids:
                        result.contract_errors.append((
                            path,
                            f"clinical_claims[{i}].claim_id duplicates {claim_id!r}",
                        ))
                    seen_claim_ids.add(claim_id)
                for j, source_id in enumerate(claim.get("source_ids") or []):
                    check_ref(
                        path,
                        source_id,
                        "sources",
                        f"clinical_claims[{i}].source_ids[{j}]",
                    )

        if etype in REVIEWER_SIGNOFF_TYPES:
            if "reviewer_signoffs_v2" in data:
                result.contract_errors.append((
                    path,
                    "reviewer_signoffs_v2 is deprecated and is not a validated "
                    "clinical approval; migrate entries to reviewer_signoffs",
                ))
            signoffs = data.get("reviewer_signoffs")
            if isinstance(signoffs, list):
                for i, so in enumerate(signoffs):
                    if not isinstance(so, dict):
                        continue
                    check_ref(
                        path,
                        so.get("reviewer_id"),
                        "reviewers",
                        f"reviewer_signoffs[{i}].reviewer_id",
                    )

    # Pass 2.5 — narrative SRC-* token scan. Authors mention citation IDs
    # inline in `notes:`, `evidence_summary:`, `rationale:` fields. Those
    # mentions aren't structural FKs (they're prose), but if they reference
    # a SRC-* ID that doesn't exist, downstream rendering surfaces a
    # dangling reference. Track them so the citation-verifier workstream
    # has a complete unresolved-ID inventory to work from.
    #
    # Drafts skip — author work-in-progress may include placeholders.
    seen_unresolved: set[tuple[str, str]] = set()  # (path, src_id) — dedupe
    for eid, info in result.entities_by_id.items():
        data = info["data"]
        if data.get("draft"):
            continue
        path = info["path"]
        for fld in _NARRATIVE_FIELDS:
            text = data.get(fld)
            if not isinstance(text, str):
                continue
            for token in _SRC_TOKEN_RE.findall(text):
                if token in result.entities_by_id:
                    continue
                if (str(path), token) in seen_unresolved:
                    continue
                seen_unresolved.add((str(path), token))
                msg = _format_unresolved_src_msg(token, fld, known_src_ids)
                if strict_source_refs:
                    result.ref_errors.append((path, msg))
                else:
                    result.contract_warnings.append((path, msg))

    # Pass 3: entity-contract checks (semantics beyond schema)
    _check_redflag_contracts(result)
    _check_source_precedence_policy(result)
    _check_algorithm_regimen_routing_contracts(result)
    _check_algorithm_decision_tree_integrity(result)
    _check_clause_vocabulary(result)

    return result


_VALID_DIRECTIONS = {"intensify", "de-escalate", "hold", "investigate"}
_VALID_SEVERITY = {"critical", "major", "minor"}


def _check_redflag_contracts(result: LoadResult) -> None:
    """RedFlag-specific contract validation (CHARTER §6.1, §8.3).

    Errors (block CI):
      - Non-draft RedFlag with empty sources (CHARTER §6.1 violation)
      - Unknown clinical_direction or severity value
      - relevant_diseases entry that doesn't resolve to a diseases/ entity
        (except "*" sentinel for universal RedFlags)
      - branch_targets key not present in shifts_algorithm

    Warnings (advisory):
      - draft: true RedFlag (kept loadable so authoring doesn't break)
      - shifts_algorithm non-empty but clinical_direction is "investigate"
        (investigate semantics shouldn't shift; flag for re-classification)
    """
    for eid, info in result.entities_by_id.items():
        if info["type"] != "redflags":
            continue
        data = info["data"]
        path = info["path"]

        is_draft = bool(data.get("draft"))

        sources = data.get("sources") or []
        if not is_draft and not sources:
            result.contract_errors.append(
                (path, f"{eid}: non-draft RedFlag missing sources (CHARTER §6.1)")
            )
        elif not is_draft and len(sources) < 2:
            result.contract_warnings.append(
                (path,
                 f"{eid}: only {len(sources)} source(s) — CLINICAL_CONTENT_STANDARDS §6.1 "
                 "asks for ≥2 independent Tier-1/2 sources for clinical content")
            )
        if is_draft:
            result.contract_warnings.append(
                (path, f"{eid}: draft — needs clinical review before merge")
            )

        direction = data.get("clinical_direction")
        if direction not in _VALID_DIRECTIONS:
            result.contract_errors.append(
                (path, f"{eid}: clinical_direction={direction!r} not in {sorted(_VALID_DIRECTIONS)}")
            )

        severity = data.get("severity", "major")
        if severity not in _VALID_SEVERITY:
            result.contract_errors.append(
                (path, f"{eid}: severity={severity!r} not in {sorted(_VALID_SEVERITY)}")
            )

        for d in data.get("relevant_diseases") or []:
            if d == "*":
                continue  # universal sentinel
            if d not in result.entities_by_id:
                result.contract_errors.append(
                    (path, f"{eid}: relevant_diseases entry {d!r} unresolved")
                )
                continue
            if result.entities_by_id[d]["type"] != "diseases":
                result.contract_errors.append(
                    (path,
                     f"{eid}: relevant_diseases entry {d!r} is "
                     f"{result.entities_by_id[d]['type']}, expected diseases")
                )

        algs = set(data.get("shifts_algorithm") or [])
        for alg_id in (data.get("branch_targets") or {}):
            if alg_id not in algs:
                result.contract_errors.append(
                    (path,
                     f"{eid}: branch_targets references {alg_id} which is not in shifts_algorithm")
                )

        if direction == "investigate" and algs:
            result.contract_warnings.append(
                (path,
                 f"{eid}: clinical_direction=investigate but shifts_algorithm is non-empty — "
                 "re-classify to intensify/de-escalate/hold or clear shifts_algorithm")
            )


_VALID_PRECEDENCE_POLICIES = {
    "leading",
    "confirmatory",
    "national_floor_only",
    "secondary_evidence_base",
}

_NON_REGIMEN_PLAN_TRACKS = {
    "surveillance",
    "trial",
    "palliative",
    "local_therapy",
    "transplant",
    "procedure",
    "supportive_care",
    "diagnostic",
    "active_surveillance",
}


def _collect_algorithm_indication_refs(algo: dict) -> set[str]:
    """Collect all Indication IDs an Algorithm can route or advertise."""
    refs: set[str] = set()
    for ind_id in algo.get("output_indications") or []:
        if isinstance(ind_id, str):
            refs.add(ind_id)
    for key in ("default_indication", "alternative_indication"):
        ind_id = algo.get(key)
        if isinstance(ind_id, str):
            refs.add(ind_id)

    def walk(node) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in {"result", "then_indication"} and isinstance(value, str):
                    refs.add(value)
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(algo.get("decision_tree") or [])
    return refs


def _has_authored_treatment_phases(indication: dict) -> bool:
    phases = indication.get("phases") or []
    if not isinstance(phases, list):
        return False
    for phase in phases:
        if not isinstance(phase, dict):
            continue
        if phase.get("regimen_id") or phase.get("surgery_id") or phase.get("radiation_id"):
            return True
    return False


def _check_algorithm_regimen_routing_contracts(result: LoadResult) -> None:
    """Algorithms must not route active treatment tracks without a Regimen.

    Non-regimen tracks are allowed for authored observation, palliative,
    transplant/procedure, trial-only, and local-therapy workflows. Active
    `standard` / `aggressive` tracks need a concrete `recommended_regimen`
    so Plan materialization cannot silently produce an empty treatment row.
    """
    for algo_id, info in result.entities_by_id.items():
        if info["type"] != "algorithms":
            continue
        algo = info["data"]
        path = info["path"]
        for ind_id in sorted(_collect_algorithm_indication_refs(algo)):
            ind_info = result.entities_by_id.get(ind_id)
            if not ind_info or ind_info["type"] != "indications":
                continue
            ind = ind_info["data"]
            if ind.get("recommended_regimen"):
                continue
            if _has_authored_treatment_phases(ind):
                continue
            plan_track = ind.get("plan_track")
            if plan_track in _NON_REGIMEN_PLAN_TRACKS:
                continue
            result.contract_errors.append((
                path,
                f"{algo_id}: routes to {ind_id} with recommended_regimen=null "
                f"and plan_track={plan_track!r}. Use an explicit non-regimen "
                f"plan_track ({sorted(_NON_REGIMEN_PLAN_TRACKS)}) or author "
                "a Regimen before routing.",
            ))


_CLAUSE_GROUPS = {"all_of", "any_of", "none_of"}
_STEP_CLAUSE_GROUPS = _CLAUSE_GROUPS | {"red_flags_all_of", "red_flags_any_of"}
_CLAUSE_KEYS = {
    "finding", "condition", "threshold", "comparator", "value",
    "clinician_confirmation",
}
_CLAUSE_ANNOTATIONS = {"type", "note", "notes", "description", "units"}


def _unsupported_clause_keys(node, *, allow_red_flag: bool):
    """Yield (clause, keys) for keys the clause evaluator silently ignores."""
    if isinstance(node, list):
        for item in node:
            yield from _unsupported_clause_keys(item, allow_red_flag=allow_red_flag)
        return
    if not isinstance(node, dict):
        return
    groups = (_STEP_CLAUSE_GROUPS if allow_red_flag else _CLAUSE_GROUPS) & set(node)
    if groups:
        allowed = groups | _CLAUSE_ANNOTATIONS
        for key in groups & _CLAUSE_GROUPS:
            yield from _unsupported_clause_keys(node[key], allow_red_flag=allow_red_flag)
    else:
        allowed = _CLAUSE_KEYS | _CLAUSE_ANNOTATIONS
        if allow_red_flag:
            allowed = allowed | {"red_flag"}
    unknown = sorted(set(node) - allowed)
    if unknown:
        yield node, unknown


def _check_clause_vocabulary(result: LoadResult) -> None:
    """Reject trigger / decision-tree keys that the engine would ignore.

    An ignored key does not fail at runtime: `operator: ">="` with `value: 75`
    quietly becomes "exactly 75", and `biomarker: X` is always False.
    """
    for eid, info in result.entities_by_id.items():
        if info["type"] == "redflags":
            found = _unsupported_clause_keys(
                info["data"].get("trigger"), allow_red_flag=False
            )
        elif info["type"] == "algorithms":
            found = _unsupported_clause_keys(
                [
                    s.get("evaluate")
                    for s in info["data"].get("decision_tree") or []
                    if isinstance(s, dict)
                ],
                allow_red_flag=True,
            )
        else:
            continue
        for clause, keys in found:
            result.contract_errors.append((
                info["path"],
                f"{eid}: clause {clause} has key(s) {keys} the rule engine ignores",
            ))


def _algorithm_step_keys(algo: dict) -> list:
    """Replicate the engine's step-keying (`s.get("step", i+1)` per dict entry
    in decision_tree — see knowledge_base/engine/algorithm_eval.py::evaluate_algorithm).
    Non-dict entries are skipped. Returns the keys in decision_tree order, so a
    step authored as ``01`` (YAML-octal int 1) collides with an explicit ``1``
    exactly as it would in the engine's step map.
    """
    keys: list = []
    for i, entry in enumerate(algo.get("decision_tree") or []):
        if not isinstance(entry, dict):
            continue
        keys.append(entry.get("step", i + 1))
    return keys


def _check_algorithm_decision_tree_integrity(result: LoadResult) -> None:
    """Decision-tree structural integrity for Algorithms.

    Mirrors the engine traversal in
    knowledge_base/engine/algorithm_eval.py::evaluate_algorithm (entry = first
    step in the list; each branch is terminal via `result` or jumps via
    `next_step`).

    Contract errors (block CI):
      E1  Duplicate step ids — two steps that key to the same value. Catches the
          YAML-octal collision (e.g. authored ``01`` and ``1`` both parse to
          int 1); the engine's ``{s.get("step", i+1): s}`` dict would silently
          drop one step.
      E2  Dangling next_step — an if_true/if_false ``next_step: N`` where N is
          not a step id in this algorithm's decision_tree.
      E3  result-not-in-output_indications — an if_true/if_false ``result:``
          that is an ``IND…`` string not listed in ``output_indications``.
      E4  default/alternative not in output_indications — ``default_indication``
          or ``alternative_indication``, when an ``IND…`` string, not listed in
          ``output_indications``.
      E5  result references a non-existent Indication — an if_true/if_false
          ``result:`` ``IND…`` string that is not a known Indication entity id.
          (The routing-contract check silently skips these; here it is hard.)
      E6  Unusable withhold_reason — the engine stops with the stated reason
          only when the branch has ``result: null`` and no ``next_step``.

    Contract warnings (advisory; do not affect ``.ok``):
      W1  Unreachable step — a step (other than the first/entry step) that is
          not the target of any ``next_step``.
      W2  Falsy result terminal — an if_true/if_false ``result:`` that is
          ``null`` or ``false`` (the engine collapses it to
          ``default_indication``; flag so authors make intent explicit).
          A ``null`` result with a ``withhold_reason`` is explicit.
          String results are never flagged here.
    """
    known_indication_ids = {
        eid
        for eid, info in result.entities_by_id.items()
        if info["type"] == "indications"
    }

    for algo_id, info in result.entities_by_id.items():
        if info["type"] != "algorithms":
            continue
        algo = info["data"]
        path = info["path"]
        tree = algo.get("decision_tree") or []
        if not isinstance(tree, list):
            continue

        output_inds = {
            ind
            for ind in (algo.get("output_indications") or [])
            if isinstance(ind, str)
        }

        step_keys = _algorithm_step_keys(algo)
        step_key_set = set(step_keys)
        entry_key = step_keys[0] if step_keys else None

        # E1 — duplicate step ids (report each colliding id once)
        seen: set = set()
        dup_reported: set = set()
        for key in step_keys:
            if key in seen and key not in dup_reported:
                dup_reported.add(key)
                result.contract_errors.append((
                    path,
                    f"{algo_id}: duplicate decision_tree step id {key!r} — two "
                    "steps key to the same value (YAML-octal / default-index "
                    "collision); the engine's step map silently drops one.",
                ))
            seen.add(key)

        # E4 — default / alternative indication must be advertised in output
        for key in ("default_indication", "alternative_indication"):
            ind = algo.get(key)
            if (
                isinstance(ind, str)
                and ind.startswith("IND")
                and ind not in output_inds
            ):
                result.contract_errors.append((
                    path,
                    f"{algo_id}: {key}={ind!r} is not listed in "
                    "output_indications.",
                ))

        next_step_targets: set = set()
        for i, entry in enumerate(tree):
            if not isinstance(entry, dict):
                continue
            step_key = entry.get("step", i + 1)
            for branch_name in ("if_true", "if_false"):
                branch = entry.get(branch_name)
                if not isinstance(branch, dict):
                    continue

                # E2 — next_step must resolve to a real step id
                if "next_step" in branch:
                    target = branch["next_step"]
                    next_step_targets.add(target)
                    if target not in step_key_set:
                        result.contract_errors.append((
                            path,
                            f"{algo_id}: step {step_key!r} {branch_name}."
                            f"next_step={target!r} is not a step id in "
                            "decision_tree.",
                        ))

                # E6 — a withhold reason only works on an explicit null result
                if "withhold_reason" in branch and (
                    "result" not in branch
                    or branch["result"] is not None
                    or "next_step" in branch
                    or not isinstance(branch["withhold_reason"], str)
                    or not branch["withhold_reason"].strip()
                ):
                    result.contract_errors.append((
                        path,
                        f"{algo_id}: step {step_key!r} {branch_name} has a "
                        "withhold_reason; it needs non-empty text and "
                        "`result: null` with no next_step.",
                    ))

                # E3/E5 for IND-string results; W2 for falsy terminals.
                # Only a str starting with "IND" is treated as an Indication
                # reference — bool/None/other results are covered by W2 or are
                # hereditary-risk-calculator classifications and are skipped.
                if "result" in branch:
                    res = branch["result"]
                    if isinstance(res, str) and res.startswith("IND"):
                        if res not in output_inds:
                            result.contract_errors.append((
                                path,
                                f"{algo_id}: step {step_key!r} {branch_name}."
                                f"result={res!r} is not listed in "
                                "output_indications.",
                            ))
                        if res not in known_indication_ids:
                            result.contract_errors.append((
                                path,
                                f"{algo_id}: step {step_key!r} {branch_name}."
                                f"result={res!r} does not resolve to a known "
                                "Indication entity.",
                            ))
                    elif res is None and isinstance(
                        branch.get("withhold_reason"), str
                    ) and branch["withhold_reason"].strip():
                        pass  # explicit stop: the plan is withheld with a reason
                    elif res is None or res is False:
                        result.contract_warnings.append((
                            path,
                            f"{algo_id}: step {step_key!r} {branch_name}.result "
                            f"is {res!r} (falsy) — the engine collapses this to "
                            "default_indication; set an explicit result or "
                            "next_step to make the intent clear.",
                        ))

        # W1 — unreachable steps (not the entry step, not any next_step target)
        seen_w1: set = set()
        for key in step_keys:
            if key in seen_w1:
                continue
            seen_w1.add(key)
            if key == entry_key:
                continue
            if key not in next_step_targets:
                result.contract_warnings.append((
                    path,
                    f"{algo_id}: decision_tree step {key!r} is unreachable — "
                    "not the entry step and not the target of any next_step.",
                ))


def _check_source_precedence_policy(result: LoadResult) -> None:
    """Source.precedence_policy contract — Phase A invariant of
    docs/plans/ua_ingestion_and_alternatives_2026-04-26.md §0+§2.4.

    Errors (block CI):
      - Unknown precedence_policy value (typo guard)
      - Indication declared as default in some Algorithm cites a
        national_floor_only Source while a paralleled Tier-1/2 Source
        for the same disease+line_of_therapy scenario also exists in
        the KB. UA national guidelines must NOT outrank NCCN/ESMO when
        both cover the same patient situation.
    """

    # Index sources by id, with their precedence_policy + evidence_tier
    src_by_id: dict[str, dict] = {}
    for eid, info in result.entities_by_id.items():
        if info["type"] != "sources":
            continue
        src_by_id[eid] = info["data"]

    # Validate enum values
    for sid, sdata in src_by_id.items():
        pol = sdata.get("precedence_policy")
        if pol is not None and pol not in _VALID_PRECEDENCE_POLICIES:
            path = result.entities_by_id[sid]["path"]
            result.contract_errors.append((
                path,
                f"{sid}: precedence_policy={pol!r} not in "
                f"{sorted(_VALID_PRECEDENCE_POLICIES)}",
            ))

    # Build (disease_id, line_of_therapy) -> list of indication ids
    # for paralleled-source detection.
    by_scenario: dict[tuple[str, object], list[str]] = {}
    for iid, info in result.entities_by_id.items():
        if info["type"] != "indications":
            continue
        d = info["data"]
        applicable = d.get("applicable_to") or {}
        scenario = (
            applicable.get("disease_id"),
            applicable.get("line_of_therapy"),
        )
        if scenario[0] is None:
            continue
        by_scenario.setdefault(scenario, []).append(iid)

    # Identify indications that are reachable as default_indication of any algo
    default_inds: set[str] = set()
    for info in result.entities_by_id.values():
        if info["type"] != "algorithms":
            continue
        di = info["data"].get("default_indication")
        if di:
            default_inds.add(di)

    def _ind_source_ids(ind_data: dict) -> list[str]:
        out: list[str] = []
        for cit in ind_data.get("sources") or []:
            if isinstance(cit, dict):
                sid = cit.get("source_id")
                if sid:
                    out.append(sid)
            elif isinstance(cit, str):
                out.append(cit)
        return out

    for ind_id in default_inds:
        info = result.entities_by_id.get(ind_id)
        if info is None:
            continue
        ind_data = info["data"]
        ind_path = info["path"]
        ind_source_ids = _ind_source_ids(ind_data)
        if not ind_source_ids:
            continue

        # Does this default Indication rely SOLELY on national_floor_only
        # sources? (Mixed citations — e.g. МОЗ + NCCN — are fine: the Tier-1
        # source carries the recommendation, МОЗ adds national context.)
        all_floor = all(
            (src_by_id.get(sid) or {}).get("precedence_policy")
            == "national_floor_only"
            for sid in ind_source_ids
        )
        if not all_floor:
            continue

        # Is there a paralleled Indication for the same scenario that
        # cites a Tier-1/2 source (and is NOT itself national_floor_only)?
        applicable = ind_data.get("applicable_to") or {}
        scenario = (
            applicable.get("disease_id"),
            applicable.get("line_of_therapy"),
        )
        peers = by_scenario.get(scenario) or []

        has_better_peer = False
        for peer_id in peers:
            if peer_id == ind_id:
                continue
            peer_data = (result.entities_by_id.get(peer_id) or {}).get("data")
            if not peer_data:
                continue
            peer_src_ids = _ind_source_ids(peer_data)
            for sid in peer_src_ids:
                sdata = src_by_id.get(sid) or {}
                tier = sdata.get("evidence_tier")
                pol = sdata.get("precedence_policy")
                if pol == "national_floor_only":
                    continue
                if isinstance(tier, int) and tier in (1, 2):
                    has_better_peer = True
                    break
                if pol == "leading":
                    has_better_peer = True
                    break
            if has_better_peer:
                break

        if has_better_peer:
            result.contract_errors.append((
                ind_path,
                f"{ind_id}: default-Indication cites national_floor_only "
                f"Source while a paralleled Tier-1/2 Indication exists for "
                f"scenario disease={scenario[0]} line={scenario[1]}. "
                f"Re-rank the Tier-1/2 Indication as default, or move this "
                f"one to alternative_indication."
            ))


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate OpenOnco knowledge-base YAML content.")
    parser.add_argument(
        "root",
        type=Path,
        help="Path to hosted/content/ (the parent of diseases/, drugs/, etc.)",
    )
    parser.add_argument(
        "--strict", action="store_true", help="Exit non-zero on ref errors (on by default)."
    )
    parser.add_argument(
        "--strict-source-refs",
        action="store_true",
        help=(
            "Promote unresolved SRC-* citations from contract_warnings to "
            "ref_errors. Off by default for back-compat — production CI flips on."
        ),
    )
    args = parser.parse_args()

    if not args.root.is_dir():
        print(f"ERROR: not a directory: {args.root}", file=sys.stderr)
        return 2

    result = load_content(args.root, strict_source_refs=args.strict_source_refs)
    print(f"Loaded {len(result.entities_by_id)} entities.")

    by_type: dict[str, int] = {}
    for info in result.entities_by_id.values():
        by_type[info["type"]] = by_type.get(info["type"], 0) + 1
    for t, n in sorted(by_type.items()):
        print(f"  {t}: {n}")

    if result.schema_errors:
        print(f"\nSchema errors ({len(result.schema_errors)}):", file=sys.stderr)
        for path, msg in result.schema_errors:
            print(f"  {path}:\n    {msg}", file=sys.stderr)

    if result.ref_errors:
        print(f"\nReferential-integrity errors ({len(result.ref_errors)}):", file=sys.stderr)
        for path, msg in result.ref_errors:
            print(f"  {path}: {msg}", file=sys.stderr)

    if result.contract_errors:
        print(f"\nContract errors ({len(result.contract_errors)}):", file=sys.stderr)
        for path, msg in result.contract_errors:
            print(f"  {path}: {msg}", file=sys.stderr)

    if result.contract_warnings:
        print(f"\nContract warnings ({len(result.contract_warnings)}):", file=sys.stderr)
        for path, msg in result.contract_warnings:
            print(f"  {path}: {msg}", file=sys.stderr)

    if result.ok:
        print("\nOK — all entities valid, all references resolve.")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
