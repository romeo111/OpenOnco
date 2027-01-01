"""A recorded test result has to change what the engine offers."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from knowledge_base.engine import generate_plan
from knowledge_base.engine.redflag_eval import evaluate_redflag_trigger, hcv_infection_state

KB_ROOT = Path(__file__).parent.parent / "knowledge_base" / "hosted" / "content"


def _plan(disease, line=1, biomarkers=None, **findings):
    return generate_plan(
        {
            "patient_id": "SYNTHETIC-MARKER",
            "disease": {"id": disease},
            "line_of_therapy": line,
            "demographics": {"age": 55, "ecog": 1},
            "biomarkers": biomarkers or {},
            "findings": findings,
        },
        kb_root=KB_ROOT,
    )


# disease, line, marker, default when the marker is not recorded
TARGETS = [
    ("DIS-DLBCL-NOS", 1, "BIO-CD20-IHC", "IND-DLBCL-1L-RCHOP"),
    ("DIS-MCL", 1, "BIO-CD20-IHC", "IND-MCL-1L-BTKI-R"),
    ("DIS-BREAST", 1, "BIO-ESTROGEN-RECEPTOR", "IND-BREAST-HR-POS-MET-1L-CDKI"),
    ("DIS-IFS", 1, "BIO-NTRK-FUSION", "IND-IFS-NTRK-LAROTRECTINIB"),
    ("DIS-IMT", 1, "BIO-ALK-FUSION", "IND-IMT-ALK-CRIZOTINIB"),
    ("DIS-T-PLL", 1, "BIO-CD52-IHC", "IND-T-PLL-1L-ALEMTUZUMAB"),
]


@pytest.mark.parametrize("disease,line,marker,drug", TARGETS, ids=[t[0] for t in TARGETS])
def test_negative_target_withholds_the_drug_and_names_the_field(disease, line, marker, drug):
    positive = _plan(disease, line, {marker: "positive"})
    assert positive.default_indication_id == drug

    negative = _plan(disease, line, {marker: "negative"})
    assert negative.default_indication_id is None
    assert negative.plan.tracks == []
    state = negative.plan.knowledge_base_state
    assert state["unconfirmed_profile_fields"] == [f"biomarkers.{marker}"]


def test_negative_target_drops_an_alternative_and_keeps_the_default():
    result = _plan("DIS-MELANOMA", 1, {"BIO-BRAF-V600E": "negative"})
    shown = [t.indication_id for t in result.plan.tracks]
    assert "IND-MELANOMA-BRAF-METASTATIC-1L-DABRA-TRAME" not in shown
    assert result.default_indication_id in shown


def test_marker_that_only_defines_the_disease_does_not_withhold():
    result = _plan("DIS-MCL", 1, {"BIO-CD5-IHC": "negative"})
    assert result.default_indication_id == "IND-MCL-1L-BTKI-R"


@pytest.mark.parametrize(
    "findings,state",
    [
        ({}, None),
        ({"hcv_status": "active"}, "positive"),
        ({"hcv_status": "cured"}, "negative"),
        ({"hcv_status": "negative"}, "negative"),
        ({"hcv_status": "rna_undetectable_post_svr"}, "negative"),
        ({"BIO-HCV-STATUS": "positive_svr"}, "negative"),
        ({"anti_hcv": "positive"}, "antibody_only"),
        ({"hcv_status": "positive"}, "antibody_only"),
        ({"anti_hcv": "positive", "BIO-HCV-RNA": "undetectable"}, "negative"),
        ({"anti_hcv": "positive", "hcv_rna_positive": False}, "negative"),
        ({"anti_hcv": "positive", "hcv_rna": "detectable"}, "positive"),
        ({"BIO-HCV-RNA": "detectable, SVR12 not achieved"}, "positive"),
        ({"hcv_rna": "positive", "hcv_status": "cured"}, "positive"),
        ({"hcv_rna_iu_ml": 0}, "negative"),
        ({"hcv_rna": "pending"}, None),
    ],
)
def test_hcv_state(findings, state):
    assert hcv_infection_state(findings) == state


def _screening_flags():
    for path in sorted((KB_ROOT / "redflags").glob("*.yaml")):
        flag = yaml.safe_load(path.read_text(encoding="utf-8"))
        clauses = str((flag or {}).get("trigger"))
        if "hcv" in clauses and "INFECTION-SCREENING" in flag["id"]:
            yield flag


FLAGS = list(_screening_flags())


@pytest.mark.parametrize("flag", FLAGS, ids=[f["id"] for f in FLAGS])
def test_every_hcv_screening_flag_reads_the_same_state(flag):
    fires = lambda **f: evaluate_redflag_trigger(flag["trigger"], f)  # noqa: E731
    assert fires(hcv_status="active")
    assert fires(anti_hcv="positive")  # RNA still has to be checked
    assert not fires(anti_hcv="positive", hcv_rna="negative")
    assert not fires(hcv_status="cured")
    assert not fires(hcv_status="negative")


def test_a_proven_viraemia_gate_does_not_open_on_an_antibody():
    trigger = {"any_of": [{"finding": "hcv_rna", "value": "detectable"}]}
    assert not evaluate_redflag_trigger(trigger, {"anti_hcv": "positive"})
    assert evaluate_redflag_trigger(trigger, {"hcv_status": "active"})
