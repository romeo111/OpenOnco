from __future__ import annotations

import textwrap
import tomllib
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from packaging.version import Version

import knowledge_base
from knowledge_base.release_manifest import build_release_artifacts
from knowledge_base.validation.loader import clear_load_cache


def _write(root: Path, rel: str, content: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(content).strip() + "\n", encoding="utf-8")


def _make_minimal_kb(root: Path) -> None:
    _write(root, "diseases/dis_test.yaml", """
        id: DIS-TEST
        names: {preferred: Test disease}
        codes: {icd_10: C00}
        schema_version: '1.0'
    """)
    _write(root, "drugs/drug_test.yaml", """
        id: DRUG-TEST
        names: {preferred: Test drug}
        drug_class: test
        schema_version: '1.0'
    """)
    _write(root, "sources/src_test.yaml", """
        id: SRC-TEST
        source_type: guideline
        title: Test guideline
        doi: 10.1000/test
        schema_version: '1.0'
    """)
    _write(root, "regimens/reg_test.yaml", """
        id: REG-TEST
        name: Test regimen
        components: [{drug_id: DRUG-TEST}]
        clinical_claims:
          - claim_id: REG-TEST-1
            text: A source-addressable test statement.
            source_ids: [SRC-TEST]
            scope: synthetic test only
        schema_version: '1.0'
    """)
    _write(root, "indications/ind_test.yaml", """
        id: IND-TEST
        applicable_to: {disease_id: DIS-TEST, line_of_therapy: 1}
        recommended_regimen: REG-TEST
        clinical_claims:
          - claim_id: IND-TEST-1
            text: A second source-addressable test statement.
            source_ids: [SRC-TEST]
        schema_version: '1.0'
    """)


def test_release_manifest_and_graph_are_deterministic(tmp_path: Path) -> None:
    kb_root = tmp_path / "content"
    _make_minimal_kb(kb_root)
    clear_load_cache()

    manifest, graph = build_release_artifacts(kb_root)
    clear_load_cache()
    repeated_manifest, repeated_graph = build_release_artifacts(kb_root)

    assert manifest == repeated_manifest
    assert graph == repeated_graph
    assert manifest["entity_count"] == 5
    assert manifest["validation"] == {
        "schema_errors": 0,
        "reference_errors": 0,
        "contract_errors": 0,
        "contract_warnings": 0,
        "strict_source_refs": False,
    }
    assert manifest["claim_grounding"]["claim_fields"] == 2
    assert manifest["claim_grounding"]["anchored_claim_fields"] == 2
    assert manifest["sources"]["with_doi"] == 1
    assert manifest["schema_extensions"] == {}
    assert any(
        edge["from"] == "IND-TEST"
        and edge["to"] == "SRC-TEST"
        and edge["relation"] == "cites"
        for edge in graph["edges"]
    )


def test_release_manifest_exposes_legacy_signoff_inventory(tmp_path: Path) -> None:
    kb_root = tmp_path / "content"
    _make_minimal_kb(kb_root)
    _write(kb_root, "algorithms/algo_test.yaml", """
        id: ALGO-TEST
        applicable_to_disease: DIS-TEST
        applicable_to_line_of_therapy: 1
        output_indications: [IND-TEST]
        default_indication: IND-TEST
        reviewer_signoffs: 2
    """)
    clear_load_cache()

    manifest, _graph = build_release_artifacts(kb_root)

    assert manifest["clinical_review"]["legacy_signoff_counters"] == 1
    assert manifest["schema_extensions"] == {}


def test_software_release_metadata_is_consistent() -> None:
    """Prevent citation, installed package and runtime version drift."""
    root = Path(__file__).resolve().parent.parent
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    citation = yaml.safe_load((root / "CITATION.cff").read_text(encoding="utf-8"))
    assert project["project"]["version"] == knowledge_base.__version__ == citation["version"]
    if Version(knowledge_base.__version__).is_devrelease:
        assert knowledge_base.__release_date__ is None
        assert "date-released" not in citation
    else:
        assert isinstance(knowledge_base.__release_date__, str)
        assert date.fromisoformat(knowledge_base.__release_date__).isoformat() == citation["date-released"]


@pytest.mark.parametrize(
    ("version", "release_date", "expected_en", "expected_uk"),
    [
        (
            "0.2.0.dev0",
            None,
            "Development snapshot: v0.2.0.dev0. Not a tagged release.",
            "Збірка в розробці: v0.2.0.dev0. Це не тегований реліз.",
        ),
        (
            "0.2.0",
            "2026-12-28",
            "Current public build: v0.2.0, released 2026-12-28.",
            "Поточна публічна збірка: v0.2.0. Дані та правила версіонуються; дата релізу — 2026-12-28.",
        ),
    ],
)
def test_about_distinguishes_development_snapshot_from_dated_release(
    monkeypatch, version, release_date, expected_en, expected_uk
):
    """Exercise both language branches without making a release or building the site."""
    from scripts import build_site

    monkeypatch.setattr(build_site, "OPENONCO_VERSION", version)
    monkeypatch.setattr(build_site, "OPENONCO_RELEASE_DATE", release_date)
    stats = SimpleNamespace(entities=[])
    assert expected_en in build_site.render_about(stats, target_lang="en")
    assert expected_uk in build_site.render_about(stats, target_lang="uk")
    if release_date is None:
        assert "released None" not in build_site.render_about(stats, target_lang="en")
        assert "дата релізу — None" not in build_site.render_about(stats, target_lang="uk")
