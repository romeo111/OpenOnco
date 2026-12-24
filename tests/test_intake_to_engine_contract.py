"""Contract between the intake forms and the rule engine.

Each case here once produced a plan for the wrong disease or disease state,
or silently skipped a safety gate.
"""

from pathlib import Path

import pytest

from knowledge_base.engine.plan import generate_plan
from knowledge_base.engine.questionnaire_eval import (
    assemble_profile,
    evaluate_partial,
    list_questions,
)
from knowledge_base.engine.redflag_eval import (
    _value_matches,
    ecog_performance_status,
    evaluate_redflag_trigger,
)
from knowledge_base.validation.loader import _unsupported_clause_keys, load_content

KB_ROOT = Path(__file__).parent.parent / "knowledge_base" / "hosted" / "content"
LOADED = load_content(KB_ROOT)
ENTITIES = LOADED.entities_by_id
QUESTIONNAIRES = sorted(
    (i["data"] for i in ENTITIES.values() if i["type"] == "questionnaires"),
    key=lambda q: q["id"],
)


def _defaults(quest: dict) -> dict:
    return {
        q["field"]: q["default_value"]
        for q in list_questions(quest)
        if q.get("default_value") is not None
    }


def _states(disease_id: str, line: int) -> tuple[set, bool]:
    algos = [
        i["data"]
        for i in ENTITIES.values()
        if i["type"] == "algorithms"
        and i["data"]["applicable_to_disease"] == disease_id
        and i["data"]["applicable_to_line_of_therapy"] == line
    ]
    states = {a.get("applicable_to_disease_state") for a in algos}
    return states - {None}, None in states


@pytest.mark.parametrize("quest", QUESTIONNAIRES, ids=lambda q: q["id"])
def test_questionnaire_reaches_an_algorithm_for_its_own_disease(quest):
    disease_id, line = quest["disease_id"], quest["line_of_therapy"]
    states, has_agnostic = _states(disease_id, line)
    answers = _defaults(quest)
    variants = [answers]
    if len(states) > 1 and not has_agnostic:
        question = next(
            q for q in list_questions(quest) if q["field"] == "disease_state"
        )
        assert {o["value"] for o in question["options"]} == states
        assert "default_value" not in question, "the clinician must choose the state"
        assert generate_plan(assemble_profile(quest, answers), kb_root=KB_ROOT).plan is None
        variants = [{**answers, "disease_state": s} for s in sorted(states)]

    for variant in variants:
        profile = assemble_profile(quest, variant)
        result = generate_plan(profile, kb_root=KB_ROOT)
        assert result.disease_id == disease_id
        assert result.algorithm_id is not None, result.warnings
        algorithm = ENTITIES[result.algorithm_id]["data"]
        assert algorithm["applicable_to_disease"] == disease_id
        if "disease_state" in variant:
            assert algorithm["applicable_to_disease_state"] == variant["disease_state"]


def test_preview_uses_the_same_algorithm_as_the_plan():
    quest = ENTITIES["QUEST-CRC-1L-STUB"]["data"]
    answers = {**_defaults(quest), "disease_state": "metastatic"}
    profile = assemble_profile(quest, answers)
    preview = evaluate_partial(profile, quest, loaded_kb=LOADED)
    plan = generate_plan(profile, kb_root=KB_ROOT)
    assert plan.algorithm_id == "ALGO-CRC-METASTATIC-1L"
    assert preview.would_select_indication == plan.default_indication_id


def test_shared_morphology_is_not_guessed():
    result = generate_plan({"disease": {"icd_o_3_morphology": "8140/3"}}, kb_root=KB_ROOT)
    assert result.plan is None
    assert "ambiguous" in result.warnings[-1] and "DIS-PROSTATE" in result.warnings[-1]


@pytest.mark.parametrize(
    "morphology, topography, expected",
    [("8500/3", "C25.0", "DIS-PDAC"), ("8140/3", ["C16.2"], "DIS-GASTRIC")],
)
def test_topography_resolves_shared_morphology(morphology, topography, expected):
    disease = {"icd_o_3_morphology": morphology, "icd_o_3_topography": topography}
    result = generate_plan({"disease": disease}, kb_root=KB_ROOT)
    assert result.disease_id == expected


def test_null_disease_id_and_line_are_treated_as_absent():
    disease = {"id": None, "icd_o_3_morphology": "8500/3", "icd_o_3_topography": "C25"}
    result = generate_plan({"disease": disease, "line_of_therapy": None}, kb_root=KB_ROOT)
    assert result.algorithm_id == "ALGO-PDAC-METASTATIC-1L"


@pytest.mark.parametrize(
    "demographics, findings",
    [
        ({"ecog": 4}, {}),
        ({"ecog_status": 4}, {}),
        ({"ecog_performance_status": "4.0"}, {}),
        ({"ecog": "ECOG 4"}, {}),
        ({"ecog": 4}, {"ecog": 1}),
    ],
)
def test_ecog_4_gate_cannot_be_bypassed_by_spelling(demographics, findings):
    patient = {
        "disease": {"id": "DIS-DLBCL-NOS"},
        "demographics": demographics,
        "findings": findings,
    }
    result = generate_plan(patient, kb_root=KB_ROOT)
    assert not {t.track_id for t in result.plan.tracks} & {"standard", "aggressive"}


def test_ecog_reader_ignores_unreadable_values():
    assert ecog_performance_status({"ecog": True}, {"ecog": "unknown"}, None) == 0


@pytest.mark.parametrize("value", ["positive", "positive_controlled", "positive_uncontrolled"])
def test_hiv_positive_form_answers_fire_hiv_redflags(value):
    trigger = ENTITIES["RF-BURKITT-INFECTION-SCREENING"]["data"]["trigger"]
    assert evaluate_redflag_trigger(trigger, {"hiv_status": value})
    assert not evaluate_redflag_trigger(trigger, {"hiv_status": "negative"})


@pytest.mark.parametrize("percent, fires", [(74, False), (75, True), (90, True), ("90", True)])
def test_cldn18_2_threshold(percent, fires):
    trigger = ENTITIES["RF-GASTRIC-CLDN18-2-ACTIONABLE"]["data"]["trigger"]
    assert evaluate_redflag_trigger(trigger, {"cldn18_2_ihc_2_3_pct": percent}) is fires


def _egfr_plan(value):
    patient = {
        "disease": {"id": "DIS-NSCLC"},
        "findings": {"histology": "adenocarcinoma"},
        "biomarkers": {"BIO-EGFR-MUTATION": value},
    }
    return generate_plan(patient, kb_root=KB_ROOT)


@pytest.mark.parametrize(
    "value", ["exon 19 deletion", "exon19_deletion", "L858R", "l858r", "exon 21 L858R"]
)
def test_egfr_variant_recorded_on_the_biomarker_reaches_the_egfr_branch(value):
    assert _egfr_plan(value).default_indication_id == "IND-NSCLC-EGFR-MUT-MET-1L"


@pytest.mark.parametrize(
    "value, text",
    [
        # Osimertinib's label covers exon 19 deletions and L858R, not exon 20 insertions.
        ("Exon 20 insertion", "exon 20 insertion is recorded"),
        ("exon20_insertion", "exon 20 insertion is recorded"),
        ("positive", "variant is not stated"),
        ("other_variant", "variant is not stated"),
    ],
)
def test_egfr_without_a_labelled_first_line_option_stops(value, text):
    result = _egfr_plan(value)
    assert result.default_indication_id is None
    assert text in result.plan.knowledge_base_state["planning_withholding_reason"]


def test_every_egfr_form_answer_is_read():
    form = ENTITIES["QUEST-NSCLC-1L-STUB"]["data"]
    question = next(
        q for g in form["groups"] for q in g["questions"]
        if q["field"] == "biomarkers.BIO-EGFR-MUTATION"
    )
    default = "IND-NSCLC-PDL1-LOW-NONSQ-MET-1L"
    routes = {o["value"]: _egfr_plan(o["value"]).default_indication_id for o in question["options"]}
    assert {v for v, route in routes.items() if route == default} == {"negative", "unknown"}


@pytest.mark.parametrize(
    "actual, expected, same",
    [
        ("Positive", "positive", True),
        ("MSI-H", "msi_h", True),
        ("1-2", "12", False),
        ("ER-", "ER", False),
        ("negative", "positive", False),
    ],
)
def test_value_spelling(actual, expected, same):
    assert _value_matches("any", actual, expected) is same


def test_validator_flags_keys_the_engine_ignores():
    def keys(node, **kw):
        return [k for _, k in _unsupported_clause_keys(node, **kw)]

    ignored = {"any_of": [{"finding": "x", "operator": ">=", "value": 75}]}
    assert keys(ignored, allow_red_flag=False) == [["operator"]]
    assert keys({"biomarker": "BIO-X"}, allow_red_flag=True) == [["biomarker"]]
    nested = {"all_of": [{"any_of": [{"red_flag": "RF-X"}]}]}
    assert keys(nested, allow_red_flag=True) == []
    assert keys(nested, allow_red_flag=False) == [["red_flag"]]
