"""Recorded values satisfy their step again without a duplicate confirmation box.

See docs/reviews/lost-algorithm-conditions-2026-12-24.md. Each case runs the
whole engine twice: with the recorded value, and without it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from knowledge_base.engine import generate_plan

KB_ROOT = Path(__file__).parent.parent / "knowledge_base" / "hosted" / "content"


def _default(disease: str, line: int, values: dict, boxes: tuple[str, ...]) -> str | None:
    result = generate_plan(
        {
            "patient_id": "SYNTHETIC-RESTORED",
            "disease": {"id": disease},
            "line_of_therapy": line,
            "demographics": {},
            "biomarkers": {k: v for k, v in values.items() if k.startswith("BIO-")},
            "findings": {k: v for k, v in values.items() if not k.startswith("BIO-")},
            "clinician_confirmations": {box: True for box in boxes},
        },
        kb_root=KB_ROOT,
    )
    return result.default_indication_id


# disease, line, other recorded values, restored values, remaining boxes, default without, default with
CASES = [
    (
        "DIS-GIST", 2, {}, {"pdgfra_mutation": "D842V"}, (),
        "IND-GIST-2L-SUNITINIB", "IND-GIST-1L-AVAPRITINIB-PDGFRA-D842V",
    ),
    (
        "DIS-GASTRIC", 2, {"ecog": 1}, {"her2_status": "positive"},
        ("CC-ALGO-GASTRIC-2L-B216ACCE9DF4",),
        "IND-GASTRIC-METASTATIC-2L-RAMUCIRUMAB-PACLITAXEL", "IND-GASTRIC-METASTATIC-2L-HER2-TDXD",
    ),
    (
        "DIS-GBM", 1, {}, {"mgmt_methylation_status": "methylated"},
        ("CC-ALGO-GBM-NEWLY-DIAGNOSED-1L-AD59F748339F",),
        "IND-GBM-NEWLY-DIAGNOSED-ELDERLY-HYPORT", "IND-GBM-NEWLY-DIAGNOSED-ELDERLY-TMZ",
    ),
    (
        "DIS-HCV-MZL", 1, {}, {"BIO-HCV-RNA": "positive"},
        ("CC-ALGO-HCV-MZL-1L-CD83B6A63EE4",),
        "IND-HCV-MZL-1L-BR-AGGRESSIVE", "IND-HCV-MZL-1L-ANTIVIRAL",
    ),
    (
        "DIS-MF-SEZARY", 2, {"cd30_positive": True}, {"brentuximab_naive": True}, (),
        "IND-MF-ADVANCED-2L-BEXAROTENE", "IND-MF-ADVANCED-1L-BV",
    ),
    (
        "DIS-PTLD", 1, {"BIO-CD20-IHC": "positive"}, {"ebv_status_tumor": "positive"}, (),
        "IND-PTLD-1L-RCHOP", "IND-PTLD-1L-REDUCE-IS",
    ),
    (
        "DIS-NK-T-NASAL", 1, {"ecog": 1}, {"age": 70}, ("CC-ALGO-NK-T-NASAL-1L-324AD3477CB1",),
        "IND-NK-T-NASAL-1L-P-GEMOX", "IND-NK-T-NASAL-1L-SMILE",
    ),
    (
        "DIS-MELANOMA", 2, {"braf_v600": "positive", "ecog": 1},
        {"active_autoimmune_disease": False}, (),
        "IND-MELANOMA-3L-LIFILEUCEL", "IND-MELANOMA-2L-POST-BRAFI-IPI-NIVO",
    ),
    (
        "DIS-ALCL", 2, {"prior_bv_received": False}, {"peripheral_neuropathy_grade": 1}, (),
        "IND-ALCL-2L-BENDAMUSTINE", "IND-ALCL-2L-BRENTUXIMAB-MONO",
    ),
]


@pytest.mark.parametrize(
    "disease,line,base,restored,boxes,before,after", CASES, ids=[c[0] for c in CASES]
)
def test_recorded_value_satisfies_its_step(disease, line, base, restored, boxes, before, after):
    assert _default(disease, line, base, boxes) == before
    assert _default(disease, line, {**base, **restored}, boxes) == after


@pytest.mark.parametrize(
    "disease,line,values,boxes,not_expected",
    [
        # A hepatitis C antibody is not viraemia.
        (
            "DIS-HCV-MZL", 1, {"hcv_status": "positive", "anti_hcv": "positive"},
            ("CC-ALGO-HCV-MZL-1L-CD83B6A63EE4",), "IND-HCV-MZL-1L-ANTIVIRAL",
        ),
        # Other PDGFRA variants are not D842V.
        (
            "DIS-GIST", 2, {"pdgfra_mutation": "V561D"}, (),
            "IND-GIST-1L-AVAPRITINIB-PDGFRA-D842V",
        ),
        # Autoimmune disease not recorded: not treated as absent.
        (
            "DIS-MELANOMA", 2, {"braf_v600": "positive", "ecog": 1}, (),
            "IND-MELANOMA-2L-POST-BRAFI-IPI-NIVO",
        ),
        # Withdrawn drug: the gate removed on purpose stays out.
        ("DIS-FL", 2, {"ezh2_y641_mutation": True, "prior_lines": 2}, (), "IND-FL-3L-TAZEMETOSTAT"),
    ],
)
def test_near_miss_does_not_open_the_route(disease, line, values, boxes, not_expected):
    assert _default(disease, line, values, boxes) != not_expected
