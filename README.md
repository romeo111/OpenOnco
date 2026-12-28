# OpenOnco

Additional editions: [Italiano](https://openonco.info/it/), [Dansk](https://openonco.info/da/), [Svenska](https://openonco.info/sv/), [Norsk bokmål](https://openonco.info/nb/) and [Suomi](https://openonco.info/fi/). Their clinical readers share the original documents and apply full-corpus saved display catalogs. Medical passages rejected by translation checks and canonical diagnosis names retain their source language. Clinical translation review remains pending. See [localization scope](docs/LOCALIZATION.md).

OpenOnco is a solo project. One maintainer delivers updates with automated
checks and source traceability. External clinical review is optional and is
recorded separately; it is not a prerequisite for development or publication.
Technical checks do not constitute clinical validation or individual treatment approval.

[![Validate Knowledge Base](https://github.com/romeo111/OpenOnco/actions/workflows/validate-kb.yml/badge.svg)](https://github.com/romeo111/OpenOnco/actions/workflows/validate-kb.yml)
[![Code: MIT](https://img.shields.io/badge/code-MIT-blue.svg)](LICENSE)
[![Content: CC BY 4.0](https://img.shields.io/badge/content-CC%20BY%204.0-lightgrey.svg)](https://creativecommons.org/licenses/by/4.0/)
[![Release](https://img.shields.io/github/v/release/romeo111/OpenOnco)](https://github.com/romeo111/OpenOnco/releases)
[![Website](https://img.shields.io/badge/website-openonco.info-14532d.svg)](https://openonco.info/)

**Free, open-source oncology knowledge base and tools for source-cited clinical discussion.** A deterministic Python rule engine drafts alternative plans from versioned YAML. An LLM does not select regimens or doses.

[Live website](https://openonco.info/) · [Українською](README.uk.md) · [Documentation](docs/README.md) · [Roadmap](DEVELOPMENT_ROADMAP.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

OpenOnco is an early-stage informational project. Clinical content can be draft, incomplete or awaiting review. Technical tests and source citations do not constitute clinical approval. A qualified clinician must verify outputs against original sources and the full clinical context. Patient-facing material supports education and preparation of questions for an oncologist.

## Explore the project

| Tool | English | Українська | What to expect |
| --- | --- | --- | --- |
| Onco Wiki | [Search](https://openonco.info/kb.html) | [Пошук](https://openonco.info/ukr/kb.html) | Diseases, drugs, biomarkers, risk signals and source links |
| Plan builder | [Try](https://openonco.info/try.html) | [Спробувати](https://openonco.info/ukr/try.html) | Python engine runs in the browser through Pyodide |
| Synthetic examples | [Gallery](https://openonco.info/gallery.html) | [Приклади](https://openonco.info/ukr/gallery.html) | Public, synthetic examples of rendered outputs |
| Coverage | [Capabilities](https://openonco.info/capabilities.html) | [Про проєкт](https://openonco.info/ukr/about.html) | Counts and limitations; coverage is not clinical readiness |
| Tumor-board questions | [Ask](https://openonco.info/ask.html) | [Запитати](https://openonco.info/ukr/ask.html) | Server-backed prototype; submitted inputs leave the browser |
| Handbook | [Read](https://openonco.info/handbook.html) | [Читати](https://openonco.info/ukr/handbook.html) | 9 chapters / 27 questions; Ukrainian translation awaits clinical review; no ESMO endorsement or CME credit |
| Clinician review | [DLBCL 1L packet](https://openonco.info/review/dlbcl-1l/) | English packet | 26 synthetic scenarios, actual plans, traces and local feedback export |

In Plan Builder’s normal form, expand **Concomitant medicines**, choose list completeness and catalog medicines, then select **Save medication list**. JSON editing is optional; medicines are retained in local drafts and form/JSON transfers. If a medicine is missing from the catalog, keep the list partial. Completeness is user-reported and does not establish that all interactions have been checked.

Use synthetic profiles for public demos and feedback. Do not submit identifiable patient data to the question prototype or GitHub. The browser plan builder processes profiles locally; that privacy property does not apply to server-backed tools.

Onco Wiki records, Handbook chapters and quizzes, interactive tools and result displays also have draft [Español](https://openonco.info/es/), [Português](https://openonco.info/pt/), [Deutsch](https://openonco.info/de/) and [Français](https://openonco.info/fr/) translations. Clinical translation review is pending. Original English pages remain accessible; identifiers, questionnaire values, answer keys and engine decisions stay unchanged. See the [localization scope and maintenance guide](docs/LOCALIZATION.md).

Patient reports show recorded data-completeness checks before treatment options when an MDT summary is available. Missing profile information does not mean a test was not performed. Completed technical checks do not establish clinical approval; without a summary, completeness is explicitly unassessed. English patient reports and the additional-language versions remain incomplete translation drafts.

Patient option labels describe roles in the report: the main option, alternatives, or a single option. A main/default flag can be provisional or assigned after filtering; it does not establish that an option is standard treatment, clinically recommended or suitable for the patient.

Retained original excerpts in translation drafts carry source-language tags and are protected from automatic translation and abbreviation expansion. Field contracts determine the language; free-form snippets with no declared language use `und` (unknown). Provenance captions are translated separately from the retained text.

Patient rationale distinguishes a record's evidence tier from its clinical review readiness. A missing or false readiness flag produces an explicit pending-review notice and does not present that record as a reviewed reason to choose treatment. This display does not change engine decisions. Report-wide biomarker context is shown separately from track explanations. Only a recorded algorithm result matching that exact indication can substantiate its path explanation; unlinked or provisional options remain explicitly unexplained. Evidence tiers do not explain treatment selection. All recorded signals remain available as separate report-wide context, including when no treatment branch was selected. Their original field language and source IDs are retained.


## Current repository snapshot

Measured on **2026-10-10** with `python -m knowledge_base.stats --format json`:

| Entity | Count | Entity | Count |
| --- | ---: | --- | ---: |
| Diseases | 103 | Indications | 831 |
| Regimens | 404 | Algorithms | 189 |
| Drugs | 321 | Biomarkers | 257 |
| Red flags | 671 | Sources | 542 |

These are entity counts, not independently validated treatment pathways. The published wiki index can differ because it is a separately generated snapshot. Check [live coverage](https://openonco.info/diseases.html) and each entity's provenance and review status. The source version is **v0.2.0.dev0**, a development snapshot, not a tagged release. See [tagged software releases](https://github.com/romeo111/OpenOnco/releases) for published snapshots; the website also includes subsequent changes from `master`.

## Run locally

Python **3.12** is recommended and used in CI; the package declares Python 3.11+.

```bash
git clone https://github.com/romeo111/OpenOnco.git
cd OpenOnco
python -m venv .venv
```

Activate with `source .venv/bin/activate` on Linux/macOS or `.venv/Scripts/Activate.ps1` in PowerShell, then:

```bash
python -m pip install -r requirements.lock
python -m pip install --no-build-isolation --no-deps -e .
python scripts/audit_validator.py --human
python -m pytest tests/test_kb_wiki.py tests/test_site_head_faq.py tests/test_site_discovery.py -q
python -m http.server 8000 --directory docs
```

Open [localhost:8000](http://localhost:8000/). To regenerate into a separate preview, run `python -m scripts.build_site --output build/site-preview`, then serve `build/site-preview`. For selected clinical pages, use the manifest-based `python -m scripts.finalize_partial_site` workflow in [development and deployment](docs/DEVELOPMENT.md#partial-clinical-releases). Run the broader suite with `python -m pytest tests/`; some integrations use optional dependencies or fixtures. See [development and deployment](docs/DEVELOPMENT.md) for CI gates.

## Use the engine through MCP

```bash
python -m pip install -e ".[mcp]"
python -m mcp_server.server
```

Tools include `engine_info`, `list_diseases`, `generate_treatment_plan` and `generate_diagnostic_brief`. See the [MCP guide](mcp_server/README.md) for client setup. The assistant relays the engine's output, provenance and limitations; it does not independently choose treatment.

## Architecture

```text
knowledge_base/hosted/content/   Versioned YAML entities and source records
knowledge_base/engine/           Deterministic rules, plans and renderers
knowledge_base/clients/          External source clients
scripts/                        Builders, audits and discovery metadata
docs/                           Published site and project documentation
specs/                          Governance, schemas and clinical standards
tests/                          Contracts, regressions and synthetic fixtures
mcp_server/                     Local MCP interface
api/, serverless/               Optional server-backed question interface
legacy/                         Historical implementation; not authoritative
```

Read the [Charter](specs/CHARTER.md) first. English specifications are canonical; Ukrainian originals are retained under [specs/uk/](specs/uk/). Sources are referenced under their upstream licensing terms.

The Charter describes project ownership, intended use and engineering
constraints. It does not establish regulatory classification, clearance or
clinical validation. FDA CDS guidance is a design reference; internal names
such as `Plan.fda_compliance` denote transparency metadata, not agency approval.

Plan Builder's service worker stores the public questionnaire and example
catalogs for later offline opening. Online requests fetch fresh data; failed
requests can reuse a valid retained copy. This cache excludes submitted
profiles, POST requests, API endpoints and other origins. Its regression check
is `node tests/browser_workspace_cache.cjs`. Complete offline plan generation
still needs a separate browser test of the runtime and disease-module loading;
catalog caching alone does not verify that whole workflow.

The worker separately retains ten exact pinned Pyodide 0.26.4 runtime files
(20,815,756 bytes), including the complete pydantic/pyyaml dependency closure.
Every retained or downloaded file must match its SHA-256 and size; unrelated
CDN URLs, other versions, query-bearing URLs and POST requests are excluded.
First uncontrolled visits and worker upgrades prepare the fixed inventory
after generation, without sending profiles or DOM content. Runtime fetches
omit credentials and referrers. Storage denial preserves valid online loading.
`python -m scripts.audit_pyodide_runtime --download-dir .tmp/pyodide-runtime`
and `node tests/offline_pyodide_engine.mjs .tmp/pyodide-runtime` reproduce a
synthetic AML report with fetch and TCP disabled. This proves the Node WASM
workflow; browser cache retention, offline reopening and printing still need
end-to-end browser evidence. See the [pinned Pyodide deployment documentation](https://pyodide.org/en/0.26.4/usage/downloading-and-deploying.html).

Visited Plan Builder pages in all eleven languages are also retained. A first
visit requests a public-page copy after worker activation; it sends only the
page path, never the populated form or profile. Online navigation refreshes
the saved shell, with fallback on network/server failure. The worker caches
only the explicit Plan Builder URL allowlist and excludes query-bearing
navigation from new cache writes. Check with `node tests/browser_plan_navigation.cjs`.

## Help improve OpenOnco

- Review the [DLBCL packet](https://openonco.info/review/dlbcl-1l/): inspect plans, traces and sources; export feedback locally. Engineering checks are not clinical sign-off.
  Report review badges describe current knowledge-base content reviews by
  explicitly authorized, distinct reviewers; they do not approve a patient's
  treatment plan. Placeholder and unverified profiles cannot confer coverage.
- Report reproducible bugs or source discrepancies through [Issues](https://github.com/romeo111/OpenOnco/issues/new/choose), using synthetic data.
- Follow [CONTRIBUTING.md](CONTRIBUTING.md) for code, translations and clinical changes. Do not independently mark content reviewed.
- For vulnerabilities, use [private reporting](https://github.com/romeo111/OpenOnco/security/advisories/new), not a public issue containing exploit details or secrets.

## License and citation

Code: [MIT](LICENSE). Specifications and generated project content: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Cited sources retain their own licenses and are not relicensed or redistributed. See [CITATION.cff](CITATION.cff) for software citation. OpenOnco is not an emergency service or a substitute for a qualified oncologist.

Developer setup, synthetic clinical review, interoperability gaps and launch materials are collected in the [participation hub](https://openonco.info/participate.html).
