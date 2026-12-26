"""Tazemetostat was withdrawn from the market in 2026: no profile may be routed to it."""
import copy
import json
from pathlib import Path

import pytest
import yaml

from knowledge_base.engine import generate_plan, render_plan_html

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "knowledge_base/hosted/content"
EXAMPLES = ROOT / "examples"


def _profile(name):
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))


def _indications(result):
    return [t.indication_id for t in result.plan.tracks + result.plan.sequencing_tracks]


@pytest.mark.parametrize("name", [
    "patient_coverage_epithelioid_sarcoma_tazemetostat_1l.json",
    "auto_epithelioid_sarcoma.json",
    "bma_bma_smarcb1_epithelioid_sarcoma.json",
])
def test_epithelioid_sarcoma_plan_is_withheld_with_the_reason(name):
    result = generate_plan(_profile(name), kb_root=KB)
    assert _indications(result) == []
    assert result.default_indication_id is None
    assert result.plan.knowledge_base_state["planning_selection_withheld"]
    assert any("withdrawn from the market" in w for w in result.warnings)
    for lang in ("en", "uk"):
        for mode in ("clinician", "patient"):
            assert "800 mg" not in render_plan_html(result, target_lang=lang, mode=mode)


@pytest.mark.parametrize("prior_lines", [1, 2, 3])
@pytest.mark.parametrize("ezh2", [True, False])
def test_follicular_lymphoma_keeps_its_other_options(prior_lines, ezh2):
    patient = copy.deepcopy(_profile("bma_bma_ezh2_y641_fl.json"))
    patient["line_of_therapy"] = 2
    patient["findings"].update(prior_lines=prior_lines, ezh2_mutation=ezh2)
    result = generate_plan(patient, kb_root=KB)
    assert set(_indications(result)) == {
        "IND-FL-2L-OBG-BENDA", "IND-FL-2L-R2",
        "IND-FL-3L-AXICEL-CART", "IND-FL-3L-MOSUNETUZUMAB",
    }
    assert not result.plan.knowledge_base_state["planning_selection_withheld"]


def test_every_record_using_tazemetostat_is_withheld():
    regimens = [yaml.safe_load(p.read_text(encoding="utf-8")) for p in (KB / "regimens").glob("*.yaml")]
    using = {
        r["id"]: r for r in regimens
        if any(c.get("drug_id") == "DRUG-TAZEMETOSTAT" for c in r.get("components") or [])
    }
    assert using and all(r.get("planning_status") == "withheld" for r in using.values())
    for path in (KB / "indications").glob("*.yaml"):
        ind = yaml.safe_load(path.read_text(encoding="utf-8"))
        if ind.get("recommended_regimen") in using:
            assert ind.get("planning_status") == "withheld", ind["id"]
    drug = yaml.safe_load((KB / "drugs/tazemetostat.yaml").read_text(encoding="utf-8"))
    assert drug["regulatory_status"]["fda"]["approved"] is False


def test_no_actionability_tier_rests_on_the_withdrawn_drug():
    for path in (KB / "biomarker_actionability").glob("*.yaml"):
        text = path.read_text(encoding="utf-8")
        if not text.count("WITHDRAWN. Tazemetostat"):
            continue
        record = yaml.safe_load(text)
        assert "escat_tier" not in record, record["id"]
        assert record["actionability_review_required"] is True


def test_epithelioid_sarcoma_reason_names_who_decides():
    result = generate_plan(_profile("auto_epithelioid_sarcoma.json"), kb_root=KB)
    reason = result.plan.knowledge_base_state["planning_withholding_reason"]
    assert "sarcoma team" in reason and "awaiting clinical review" in reason
