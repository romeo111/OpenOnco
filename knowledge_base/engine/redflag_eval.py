"""RedFlag trigger evaluation.

A RedFlag.trigger looks like (simplified):

    type: symptom_composite | imaging_finding | lab_value | ...
    any_of:   [ <clause>, ... ]   # OR
    all_of:   [ <clause>, ... ]   # AND
    none_of:  [ <clause>, ... ]   # NAND (none must match)

Each clause is one of:
    {finding: "X", threshold: N, comparator: ">="}
    {finding: "X", value: True}
    {finding: "X", value: "some_string"}
    {all_of: [...]}  / {any_of: [...]}  (nested)
    {condition: "<free text>"}  — treated as a named condition lookup

`patient_findings` is a flat dict: {finding_name: value}. Values can be
numeric, boolean, or string.

This evaluator is intentionally tight:
- Unknown findings default to False (trigger doesn't fire if data absent).
- Unknown comparators raise.
- Free-text conditions are looked up in `patient_findings` by the exact
  condition string; if absent, treated as False.

Prose-condition warning
-----------------------
`{condition: "ECOG PS 0-2"}` style clauses look like predicates to a human
reader but the evaluator can only resolve them as flat lookup keys. When
the lookup misses (the common case), the clause silently returns False.
The audit `docs/reviews/openonco-state-audit-2026-05-17.md` showed 376 of
443 algorithm `condition:` strings are prose-shaped, and ~27% of audited
algorithms had step-1 made entirely of prose clauses (decision tree falls
through to `default_indication` on every patient). To avoid changing
routing semantics retroactively, this module *warns* — it does not
re-interpret. Routing is unchanged; authors get told the tree isn't
walked the way it reads.

Those counts are a historical baseline. The Algorithm catalog now migrates
prose-shaped gates to explicit `clinician_confirmation` mappings; this
warning remains for historical or third-party content.
"""

from __future__ import annotations

import logging
import re
from typing import Any

_log = logging.getLogger(__name__)

# Tokens / shapes that indicate `condition:` is English prose, not a flat
# finding key. Pure ALL-CAPS / digit / hyphen / underscore strings (BRCA1,
# KIT, BIO-HER2, ECOG_PS, hcv_status) are legitimate finding keys and are
# NOT treated as prose. Anything containing operators, boolean
# connectives, parens, or a space followed by lowercase letters is prose.
_PROSE_TOKENS = re.compile(
    r"[<>=≥≤]"           # threshold operator characters
    r"|\s(or|and)\s"      # English boolean connectives
    r"|[(),]"             # punctuation typical in prose
    r"|\s[a-z]"           # space followed by lowercase = multi-word prose
    r"|[A-Z]\s[A-Z]"      # ALL-CAPS followed by space + ALL-CAPS, e.g. "ECOG PS"
)

# Dedup so a 500-patient batch doesn't print the same warning 500x per
# clause. Cleared between processes; reset hook below for tests.
_PROSE_WARNED: set[str] = set()


def _looks_like_prose_condition(text: str) -> bool:
    """True if `text` reads as English prose rather than a flat finding key.

    Authors sometimes write `condition: "ECOG PS 0-2"` or
    `condition: "BRCA1 or BRCA2 somatic pathogenic"`. The evaluator
    cannot parse these and silently returns False. This helper detects
    that shape so the caller can warn once per unique string.
    """
    if not isinstance(text, str) or not text:
        return False
    return _PROSE_TOKENS.search(text) is not None


def _warn_prose_once(text: str) -> None:
    if text in _PROSE_WARNED:
        return
    _PROSE_WARNED.add(text)
    _log.warning(
        "engine.condition.prose_unevaluable: %r reads as English prose "
        "but the clause evaluator only resolves flat finding keys. "
        "Result will be False. Restructure as "
        "{finding: ..., threshold/value: ...} or add an explicit "
        "patient_findings entry with the same string as the key.",
        text,
    )


def _reset_prose_warnings_for_tests() -> None:
    """Clear the warned-strings cache. Test helper only."""
    _PROSE_WARNED.clear()


_COMPARATORS = {
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
}


# RedFlag triggers and patient questionnaires evolved separately, so the
# same clinical concept ended up with different field names. Rather than
# rewrite hundreds of YAMLs, we resolve aliases at lookup time. A RF
# referencing `age_years` finds the value the questionnaire stored under
# `age` (and vice versa). Each entry maps a name → set of equivalents
# (any of which the engine will accept as the source of truth). Audit
# 2026-04-27 showed these 8 aliases close ~150 of 1396 unevaluated-RF
# hits across 65 questionnaires — biggest single lever short of new
# questionnaire content.
FINDING_ALIASES: dict[str, tuple[str, ...]] = {
    "age": ("age_years",),
    "age_years": ("age",),
    "ecog": ("ecog_status", "ecog_performance_status"),
    "ecog_status": ("ecog", "ecog_performance_status"),
    "ecog_performance_status": ("ecog", "ecog_status"),
    "comorbidity_count": ("comorbidities_count",),
    "comorbidities_count": ("comorbidity_count",),
    "severe_neuropathy_grade": ("peripheral_neuropathy_grade",),
    "peripheral_neuropathy_grade": ("severe_neuropathy_grade",),
    "ldh_ratio_to_uln": ("ldh_ulnratio",),
    "ldh_ulnratio": ("ldh_ratio_to_uln",),
    "hcv_status": ("hcv_rna", "anti_hcv", "BIO-HCV-RNA", "BIO-HCV-STATUS"),
    "hcv_rna": (
        "BIO-HCV-RNA", "hcv_rna_positive", "hcv_rna_status", "hcv_status", "anti_hcv",
    ),
    "anti_hcv": ("hcv_status", "hcv_rna", "BIO-HCV-STATUS"),
    "her2_status": ("BIO-HER2-SOLID", "BIO-HER2"),
    "BIO-HER2-SOLID": ("her2_status",),
    "hiv_status": ("hiv_serology", "BIO-HIV"),
    "hiv_serology": ("hiv_status", "BIO-HIV"),
    "tp53_mutation": ("BIO-TP53-MUTATION", "tp53_mut"),
    "BIO-TP53-MUTATION": ("tp53_mutation", "tp53_mut"),
    "bilirubin_uln_x": ("bilirubin_ratio_to_uln", "total_bilirubin_ulnratio"),
    "bilirubin_ratio_to_uln": ("bilirubin_uln_x", "total_bilirubin_ulnratio"),
    "total_bilirubin_ulnratio": ("bilirubin_uln_x", "bilirubin_ratio_to_uln"),
    "egfr_mutation": ("BIO-EGFR-MUTATION",),
}


# Intake forms can be more specific than the RedFlag vocabulary. Each entry
# maps finding -> {canonical intake value: value the triggers are written for}.
# Only add pairs that are definitionally the same fact (a controlled HIV
# infection is still HIV-positive); anything needing clinical judgement
# belongs in the RedFlag YAML instead.
_HIV_VALUES = {"positivecontrolled": "positive", "positiveuncontrolled": "positive"}
VALUE_ALIASES: dict[str, dict[str, str]] = {
    "hiv_status": _HIV_VALUES,
    "hiv_serology": _HIV_VALUES,
    "BIO-HIV": _HIV_VALUES,
    "BIO-HIV-STATUS": _HIV_VALUES,
    "BIO-EGFR-MUTATION": {
        "exon19deletion": "positive",
        "exon20insertion": "positive",
    },
}

# Separators between two digits are kept: "1-2" is not "12". A trailing sign
# ("ER-") is kept too, because it carries meaning.
_VALUE_SEPARATORS = re.compile(r"(?<=[^\W\d_])[\s_-]+(?=[^\W_])|(?<=\d)[\s_-]+(?=[^\W\d_])")


def _canonical_value(value: str) -> str:
    return _VALUE_SEPARATORS.sub("", value.strip().casefold())


def _value_matches(key: str, actual: Any, expected: Any) -> bool:
    """Equality that ignores case and separator spelling of string values."""
    if actual == expected:
        return True
    if not isinstance(actual, str) or not isinstance(expected, str):
        return False
    actual_c, expected_c = _canonical_value(actual), _canonical_value(expected)
    return actual_c == expected_c or (
        VALUE_ALIASES.get(key, {}).get(actual_c) == expected_c
    )


def _as_number(value: Any) -> Any:
    """Turn a plain numeric string ("3", "4.0") into a number; else unchanged."""
    if isinstance(value, str) and re.fullmatch(r"\s*[+-]?\d+(\.\d+)?\s*", value):
        return float(value)
    return value


_ECOG_TEXT = re.compile(
    r"\s*(?:ecog\s*(?:ps)?\s*[:=]?\s*)?([0-5])(?:\.0+)?\s*", re.IGNORECASE
)


def ecog_performance_status(*sections: Any) -> int:
    """Highest ECOG PS recorded under any known name in the given dicts.

    Returns 0 when nothing readable is recorded. Sections may disagree; the
    highest value wins so a safety gate is never bypassed by the lower one.
    """
    best = 0
    for section in sections:
        if not isinstance(section, dict):
            continue
        for key in ("ecog", *FINDING_ALIASES["ecog"]):
            value = section.get(key)
            if value is None or isinstance(value, bool):
                continue
            match = _ECOG_TEXT.fullmatch(str(value))
            if match:
                best = max(best, int(match.group(1)))
    return best


# Hepatitis C. An antibody shows past or present exposure; only RNA shows
# current infection (CDC, Clinical Screening and Diagnosis for Hepatitis C).
_HCV_RNA_KEYS = (
    "hcv_rna", "BIO-HCV-RNA", "hcv_rna_positive", "hcv_rna_status", "hcv_rna_iu_ml",
)
_HCV_STATUS_KEYS = ("hcv_status", "BIO-HCV-STATUS")
_HCV_ANTIBODY_KEYS = ("anti_hcv", "hcv_antibody_positive")
_HCV_CLEARED = ("undetect", "not detect", "not_detect", "negative", "svr", "cured")


def _hcv_result(value: Any) -> str | None:
    if isinstance(value, bool) or isinstance(value, (int, float)):
        return "positive" if value else "negative"
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if text.startswith(("detect", "active")):
        return "positive"
    if any(token in text for token in _HCV_CLEARED):
        return "negative"
    return "positive" if text.startswith("positive") else None


def hcv_infection_state(findings: dict[str, Any]) -> str | None:
    """``positive`` / ``negative`` by RNA, ``antibody_only`` when RNA is unknown.

    A conflict between RNA results reads as ``positive``.
    """
    rna = {_hcv_result(findings.get(key)) for key in _HCV_RNA_KEYS}
    antibody = {_hcv_result(findings.get(key)) for key in _HCV_ANTIBODY_KEYS}
    for key in _HCV_STATUS_KEYS:
        value = findings.get(key)
        if not isinstance(value, str):
            continue
        text = value.strip().lower()
        if text.startswith("active"):
            rna.add("positive")
        elif "cured" in text or "svr" in text:
            rna.add("negative")
        elif text.startswith(("positive", "anti-hcv-positive")):
            antibody.add("positive")
        elif text.startswith(("negative", "anti-hcv-negative")):
            antibody.add("negative")
    if "positive" in rna:
        return "positive"
    if "negative" in rna:
        return "negative"
    if "positive" in antibody:
        return "antibody_only"
    return "negative" if "negative" in antibody else None


def _hcv_rna_matches(findings: dict[str, Any], expected: str) -> bool:
    """``positive`` is a screening gate: an antibody without RNA keeps it open
    until RNA is recorded. ``detectable`` needs a positive RNA result."""
    state = hcv_infection_state(findings)
    return state == "positive" or (state == "antibody_only" and expected == "positive")


def _resolve_finding(findings: dict[str, Any], key: str) -> Any:
    """Read a finding by name, falling back to known aliases. Returns the
    raw value (None if absent). Used by both trigger evaluation and the
    data-quality `unevaluated_red_flags` calculation so they stay
    consistent — if a RF can fire on a value, it's also marked evaluable."""
    v = findings.get(key)
    if v not in (None, ""):
        return v
    for alias in FINDING_ALIASES.get(key, ()):
        v = findings.get(alias)
        if v not in (None, ""):
            return v
    return None


def _eval_clause(clause: dict, findings: dict[str, Any]) -> bool:
    if not isinstance(clause, dict):
        return False

    # Nested boolean groups
    if "all_of" in clause:
        return all(_eval_clause(c, findings) for c in clause["all_of"])
    if "any_of" in clause:
        return any(_eval_clause(c, findings) for c in clause["any_of"])
    if "none_of" in clause:
        return not any(_eval_clause(c, findings) for c in clause["none_of"])

    # A prose gate that cannot safely be inferred from other data is stored
    # as an explicit clinician/MDT confirmation. Omitted remains False: the
    # engine never turns an unanswered question into an affirmative fact.
    # `legacy_condition` retains compatibility with existing fixtures that
    # used the prose label itself as a findings key.
    if "clinician_confirmation" in clause:
        confirmation = clause["clinician_confirmation"]
        if isinstance(confirmation, str):
            confirmation_id = confirmation
            legacy_condition = None
        elif isinstance(confirmation, dict):
            confirmation_id = confirmation.get("id")
            legacy_condition = confirmation.get("legacy_condition")
        else:
            return False
        if not isinstance(confirmation_id, str) or not confirmation_id:
            return False
        actual = _resolve_finding(
            findings, f"clinician_confirmation.{confirmation_id}"
        )
        if actual in (None, "") and isinstance(legacy_condition, str):
            actual = _resolve_finding(findings, legacy_condition)
        return bool(actual)

    finding_key = clause.get("finding") or clause.get("condition")
    if finding_key is None:
        return False

    actual = _resolve_finding(findings, finding_key)

    if "threshold" in clause:
        if actual is None:
            return False
        comparator = clause.get("comparator", ">=")
        fn = _COMPARATORS.get(comparator)
        if fn is None:
            raise ValueError(f"Unknown comparator: {comparator}")
        try:
            return bool(fn(_as_number(actual), clause["threshold"]))
        except TypeError:
            return False

    if finding_key == "hcv_rna" and clause.get("value") in ("positive", "detectable"):
        return _hcv_rna_matches(findings, clause["value"])

    if "value" in clause:
        return _value_matches(finding_key, actual, clause["value"])

    # Named condition with no threshold / value — truthy lookup.
    # If the key didn't resolve to a finding and the text reads as English
    # prose ("ECOG PS 0-2", "BRCA1 or BRCA2 ...") emit a one-time warning
    # so the author sees that the clause is being treated as silent-False.
    # Result semantics are unchanged.
    result = bool(actual)
    if not result and "condition" in clause and _looks_like_prose_condition(finding_key):
        _warn_prose_once(finding_key)
    return result


def evaluate_redflag_trigger(trigger: dict, findings: dict[str, Any]) -> bool:
    """Evaluate a RedFlag.trigger dict against patient findings."""
    if not isinstance(trigger, dict):
        return False

    results: list[bool] = []

    if "all_of" in trigger:
        results.append(all(_eval_clause(c, findings) for c in trigger["all_of"]))
    if "any_of" in trigger:
        results.append(any(_eval_clause(c, findings) for c in trigger["any_of"]))
    if "none_of" in trigger:
        results.append(not any(_eval_clause(c, findings) for c in trigger["none_of"]))

    if not results:
        # No boolean group at top level — interpret the trigger itself as a single clause
        return _eval_clause(trigger, findings)

    # Multiple groups at top level are AND-combined
    return all(results)


# ── Conflict resolution (P2) ─────────────────────────────────────────────
# When two or more RedFlags fire in the same Algorithm step with conflicting
# clinical_directions, resolve deterministically. Spec: REDFLAG_AUTHORING_GUIDE §5.

_DIRECTION_PRECEDENCE = {
    "hold": 0,           # highest priority — contraindication wins
    "intensify": 1,
    "de-escalate": 2,
    "investigate": 3,    # lowest — surveillance only
}

_SEVERITY_PRECEDENCE = {
    "critical": 0,
    "major": 1,
    "minor": 2,
}


def resolve_redflag_conflict(
    fired_ids: list[str],
    redflag_lookup: dict[str, dict],
) -> tuple[str | None, list[str]]:
    """Pick the winning RedFlag from a list of fired ones.

    Returns (winner_id, ordered_full_list). winner_id is None iff fired_ids
    is empty. ordered_full_list is the full input sorted by the same
    precedence (winner first), useful for trace logging.

    Order: clinical_direction precedence > severity > priority (lower = wins) > id.
    """
    if not fired_ids:
        return None, []

    def sort_key(rf_id: str) -> tuple:
        rf = redflag_lookup.get(rf_id) or {}
        direction = rf.get("clinical_direction", "investigate")
        severity = rf.get("severity", "major")
        priority = rf.get("priority", 100)
        return (
            _DIRECTION_PRECEDENCE.get(direction, 99),
            _SEVERITY_PRECEDENCE.get(severity, 99),
            priority,
            rf_id,
        )

    ordered = sorted(fired_ids, key=sort_key)
    return ordered[0], ordered


def is_redflag_applicable(redflag: dict, disease_id: str | None) -> bool:
    """Whether a RedFlag applies in the given disease context.

    Universal RFs use ``relevant_diseases: ["*"]``; concrete RFs list
    explicit disease IDs. RFs with empty ``relevant_diseases`` are treated
    as applicable everywhere (legacy compatibility).
    """
    rel = redflag.get("relevant_diseases") or []
    if not rel:
        return True
    if "*" in rel:
        return True
    return disease_id in rel if disease_id is not None else False


__all__ = [
    "evaluate_redflag_trigger",
    "resolve_redflag_conflict",
    "is_redflag_applicable",
    "FINDING_ALIASES",
    "ecog_performance_status",
    "_resolve_finding",
]
