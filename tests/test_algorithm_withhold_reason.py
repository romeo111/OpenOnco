"""An authored stop in a decision tree withholds the plan and says why."""

from __future__ import annotations

from pathlib import Path

import pytest

from knowledge_base.engine import generate_plan
from knowledge_base.engine.algorithm_eval import withhold_reason
from knowledge_base.engine.render import render_plan_html
from knowledge_base.validation.loader import (
    LoadResult,
    _check_algorithm_decision_tree_integrity,
)

KB_ROOT = Path(__file__).parent.parent / "knowledge_base" / "hosted" / "content"


def _plan(disease: str, line: int = 1, **data):
    return generate_plan(
        {
            "patient_id": "SYNTHETIC-STOP",
            "disease": {"id": disease},
            "line_of_therapy": line,
            "demographics": {"age": 55, "ecog": 1},
            "biomarkers": data.pop("biomarkers", {}),
            "findings": data,
        },
        kb_root=KB_ROOT,
    )


STOPS = [
    ("DIS-HCL", 2, {}, "BRAF V600E"),
    ("DIS-HCL", 2, {"biomarkers": {"BIO-BRAF-V600E": "negative"}}, "BRAF V600E"),
    ("DIS-HCV-MZL", 2, {}, "not recorded"),
    ("DIS-HCV-MZL", 2, {"biomarkers": {"BIO-HCV-RNA": "positive"}}, "detectable"),
    ("DIS-HCV-MZL", 2, {"svr12_achieved": True, "hcv_rna_positive": True}, "detectable"),
    ("DIS-IFS", 1, {}, "NTRK"),
    ("DIS-IFS", 1, {"biomarkers": {"BIO-NTRK-FUSION": "negative"}}, "NTRK"),
    ("DIS-IMT", 1, {}, "ALK"),
    ("DIS-IMT", 1, {"biomarkers": {"BIO-ALK-FUSION": "negative"}}, "ALK"),
]


@pytest.mark.parametrize("disease,line,data,text", STOPS)
def test_stop_selects_nothing_and_states_the_reason(disease, line, data, text):
    result = _plan(disease, line, **data)
    state = result.plan.knowledge_base_state
    assert result.plan.tracks == []
    assert result.plan.sequencing_tracks == []
    assert result.default_indication_id is None
    assert state["planning_selection_withheld"] is True
    assert text in state["planning_withholding_reason"]


@pytest.mark.parametrize(
    "disease,line,data,expected",
    [
        ("DIS-HCL", 2, {"biomarkers": {"BIO-BRAF-V600E": "positive"}}, "IND-HCL-2L-VEMURAFENIB"),
        (
            "DIS-HCV-MZL",
            2,
            {"biomarkers": {"BIO-HCV-RNA": "undetectable"}},
            "IND-HCV-MZL-POST-DAA-SURVEILLANCE",
        ),
        ("DIS-IFS", 1, {"biomarkers": {"BIO-NTRK-FUSION": "positive"}}, "IND-IFS-NTRK-LAROTRECTINIB"),
        ("DIS-IMT", 1, {"biomarkers": {"BIO-ALK-FUSION": "positive"}}, "IND-IMT-ALK-CRIZOTINIB"),
    ],
)
def test_confirmed_marker_still_selects_the_encoded_option(disease, line, data, expected):
    result = _plan(disease, line, **data)
    assert result.default_indication_id == expected
    assert result.plan.knowledge_base_state["algorithm_stop"] is None


def test_reason_is_rendered_in_both_languages_and_modes():
    result = _plan("DIS-IFS")
    for mode in ("clinician", "patient"):
        assert "Перебудова NTRK негативна або не зазначена" in render_plan_html(result, mode=mode)
        assert "An NTRK fusion is negative or not recorded" in render_plan_html(
            result, mode=mode, target_lang="en"
        )


def test_bare_null_result_is_not_a_stop():
    assert withhold_reason([]) is None
    assert withhold_reason([{"branch": {"result": None}}]) is None
    assert withhold_reason([{"branch": {"result": "IND-X", "withhold_reason": "no"}}]) is None
    assert withhold_reason([{"branch": {"result": None, "withhold_reason": " why "}}]) == "why"


@pytest.mark.parametrize(
    "branch,errors",
    [
        ({"result": None, "withhold_reason": "Why"}, 0),
        ({"result": None, "withhold_reason": " "}, 1),
        ({"result": "IND-X", "withhold_reason": "Why"}, 1),
        ({"withhold_reason": "Why"}, 1),
        ({"result": None, "next_step": 1, "withhold_reason": "Why"}, 1),
    ],
)
def test_validator_rejects_an_unusable_reason(branch, errors):
    loaded = LoadResult()
    path = Path("algo.yaml")
    algo = {
        "id": "ALGO-X",
        "output_indications": ["IND-X"],
        "default_indication": "IND-X",
        "decision_tree": [{"step": 1, "evaluate": {"any_of": []}, "if_true": branch}],
    }
    loaded.entities_by_id["ALGO-X"] = {"type": "algorithms", "data": algo, "path": path}
    loaded.entities_by_id["IND-X"] = {"type": "indications", "data": {"id": "IND-X"}, "path": path}
    _check_algorithm_decision_tree_integrity(loaded)
    found = [m for _, m in loaded.contract_errors if "withhold_reason" in m]
    assert len(found) == errors
    if not errors:
        assert not loaded.contract_warnings
