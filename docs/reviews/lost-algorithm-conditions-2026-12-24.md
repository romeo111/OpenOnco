# Conditions lost on 2026-08-03: review of 2026-12-24

**Status: engineering review against labels and guidelines. Awaiting clinical review. This is not a clinical sign-off.**

The merge `7c43d2bb2d` (2026-08-03) replaced structured clauses in decision trees with
`clinician_confirmation` boxes. The data was still in the profile, but the tree read only the box.
80 such clauses in 46 algorithms were still missing on 2026-12-23. 57 of them are back in this
change and 23 are left out.

A restored clause sits next to its box in `any_of`, so either the recorded value or the box
satisfies the step. No box was removed. Steps with other boxes still need those boxes.

## Restored: 53 boxes in 35 algorithms

| Algorithm | Step | Box | Recorded value that now also satisfies it | Note |
|---|---|---|---|---|
| ALGO-ADVSM-1L | 2 | KIT D816V negative | `kit_d816v_positive: false` | same criterion as the box |
| ALGO-ALCL-2L | 2 | Brentuximab vedotin not used in prior line | `RF-PRIOR-BV-NAIVE` | same criterion as the box |
| ALGO-ALCL-2L | 2 | No baseline Grade ≥2 peripheral neuropathy | `peripheral_neuropathy_grade < 2` | same criterion as the box |
| ALGO-AML-1L | 7 | Fit for intensive chemotherapy (default if no fitness flags) | `fit_for_intensive_chemo: true` | same criterion as the box |
| ALGO-ANAL-SCC-1L | 3 | ECOG PS 0-2 | `ecog <= 2` | same criterion as the box |
| ALGO-ANAL-SCC-1L | 4 | ECOG PS 0-1 | `RF-FITNESS-ECOG-FIT` | same criterion as the box |
| ALGO-BCC-1L | 1 | Metastatic BCC (distant metastases) | `distant_metastasis: true` | same criterion as the box |
| ALGO-CERVICAL-METASTATIC-1L | 3 | Blood pressure controlled (< 150/100) | `uncontrolled_hypertension: false` | same criterion as the box |
| ALGO-CERVICAL-METASTATIC-1L | 3 | Urine protein < 2 g/24h (UPCR < 2) | `proteinuria_uncontrolled: false` | same criterion as the box |
| ALGO-CRC-METASTATIC-2L | 5 | BRAF V600E excluded (ruled out via step 2) | `braf_v600e_mutation: false` | same criterion as the box |
| ALGO-ESOPH-2L | 1 | PD-L1 CPS ≥10 (22C3 assay) | `pdl1_cps >= 10` and `histology: squamous` | Keytruda label: squamous histology and CPS ≥10 for a single agent after one line [3]; narrower than the old clause |
| ALGO-ESOPH-2L | 1 | No active autoimmune disease | `active_autoimmune_disease: false` | same criterion as the box |
| ALGO-ESOPH-2L | 2 | Squamous-cell histology | `histology: squamous` | same criterion as the box |
| ALGO-ESOPH-2L | 2 | No active autoimmune disease | `active_autoimmune_disease: false` | same criterion as the box |
| ALGO-ESOPH-METASTATIC-1L | 4 | PD-L1 CPS >= 10 | `pdl1_cps >= 10` | same criterion as the box |
| ALGO-FL-2L | 2 | ≥2 prior systemic lines | `prior_lines >= 2` | same criterion as the box |
| ALGO-GASTRIC-2L | 1 | HER2+ reconfirmed on archival or fresh biopsy (IHC 3+ OR 2+/ISH+) | `her2_status: positive` | Enhertu label: HER2-positive gastric after trastuzumab; retest if feasible [2]. The re-biopsy part stays with the clinician |
| ALGO-GASTRIC-2L | 1 | ECOG ≤1 | `RF-FITNESS-ECOG-FIT` | same criterion as the box |
| ALGO-GBM-NEWLY-DIAGNOSED-1L | 2 | Age < 70 | `age < 70` | same criterion as the box |
| ALGO-GBM-NEWLY-DIAGNOSED-1L | 3 | MGMT promoter methylated | `mgmt_methylation_status: methylated` | same criterion as the box |
| ALGO-GBM-RECURRENT | 4 | MGMT promoter methylated | `mgmt_methylation_status: methylated` | same criterion as the box |
| ALGO-GCT-METASTATIC-1L | 4 | Baseline DLCO ≥80% predicted AND CrCl ≥50 mL/min | `dlco_percent >= 80` and `creatinine_clearance_ml_min >= 50` | same criterion as the box |
| ALGO-GCT-SALVAGE-2L | 4 | ECOG PS 0-1 | `RF-FITNESS-ECOG-FIT` | same criterion as the box |
| ALGO-GCT-SALVAGE-2L | 4 | LVEF ≥45% | `lvef_percent >= 45` | same criterion as the box |
| ALGO-GCT-SALVAGE-2L | 4 | CrCl ≥30 mL/min | `creatinine_clearance_ml_min >= 30` | same criterion as the box |
| ALGO-GIST-1L | 2 | KIT exon 9 mutation positive | `BIO-KIT: exon-9` | same criterion as the box |
| ALGO-GIST-1L | 3 | KIT/PDGFRA wild-type (SDH-deficient OR NF1-mutant OR uncharacterized) | `kit_pdgfra_wildtype: true` | same criterion as the box |
| ALGO-GIST-2L | 1 | PDGFRA D842V mutation positive | `RF-GIST-PDGFRA-D842V` | Ayvakit label: PDGFRA exon 18 including D842V, any line [1]. The avapritinib Indication also loses its line-1 lock, otherwise the plan fell back to sunitinib |
| ALGO-GLIOMA-LGG-1L | 2 | High-risk features: age ≥40 OR subtotal resection/biopsy-only OR symptomatic/large residual | `age_years >= 40` | same criterion as the box |
| ALGO-HCL-1L | 2 | No active uncontrolled infection | `active_uncontrolled_infection: false` | same criterion as the box |
| ALGO-HCV-MZL-1L | 4 | HCV RNA positive | `BIO-HCV-RNA: positive` | needs HCV RNA; antibody alone does not satisfy it |
| ALGO-HNSCC-RM-1L | 2 | PD-L1 CPS ≥1 | `pdl1_cps >= 1` | same criterion as the box |
| ALGO-MELANOMA-METASTATIC-2L | 41 | Patient fit for ipi+nivo Grade 3-4 irAE risk (ECOG 0-1, no significant baseline autoimmunity) | `RF-FITNESS-ECOG-FIT` and `active_autoimmune_disease: false` | narrower than the old clause: autoimmune disease must be recorded as absent |
| ALGO-MESOTHELIOMA-1L | 4 | No active autoimmune disease requiring systemic treatment | `active_autoimmune_disease: false` | narrower than the old clause: autoimmune disease must be recorded as absent |
| ALGO-MF-SEZARY-2L | 2 | Brentuximab vedotin not previously administered | `RF-PRIOR-BV-NAIVE` | same criterion as the box |
| ALGO-MM-2L | 2 | Triple-class refractory (refractory to last line of each class) | `triple_class_refractory: true` | same criterion as the box |
| ALGO-MM-3L | 1 | Refractory (progressed during or within 60 days of last line of each class) | `triple_class_refractory: true` | same criterion as the box |
| ALGO-NK-T-NASAL-1L | 1 | Age ≤ 70 | `age <= 70` | same criterion as the box |
| ALGO-NMZL-1L | 2 | HCV RNA positive (anti-HCV alone insufficient) | `hcv_rna_positive: true` | needs HCV RNA; antibody alone does not satisfy it |
| ALGO-NMZL-1L | 2 | Indolent / low-burden presentation (GELF-negative) | `RF-GELF-LOW-BURDEN` | needs HCV RNA; antibody alone does not satisfy it |
| ALGO-PMBCL-2L | 2 | Interim Deauville ≥4 (no metabolic response) — chemorefractory | `pet_deauville_score >= 4` | same criterion as the box |
| ALGO-PROSTATE-MCRPC-1L | 4 | ECOG PS 0-2 (docetaxel eligible) | `ecog <= 2` | same criterion as the box |
| ALGO-PROSTATE-MCRPC-2L | 5 | Visceral metastases present (liver, lung, brain, or peritoneal mets) | `visceral_metastases_present: true` | same criterion as the box |
| ALGO-PROSTATE-MCRPC-2L | 6 | ECOG PS 0-2 | `ecog <= 2` | same criterion as the box |
| ALGO-PTLD-1L | 2 | EBV-positive on tumor EBER-ISH OR detectable plasma EBV-DNA | `ebv_status_tumor: positive` or `ebv_pcr_blood_positive: true` | same criterion as the box |
| ALGO-PTLD-1L | 2 | CD20-positive histology | `BIO-CD20-IHC: positive` | same criterion as the box |
| ALGO-PTLD-1L | 3 | EBV-negative on tumor EBER-ISH AND undetectable plasma EBV-DNA | `ebv_status_tumor: negative` and `ebv_pcr_blood_positive: false` | same criterion as the box |
| ALGO-PTLD-1L | 3 | CD20-positive histology | `BIO-CD20-IHC: positive` | same criterion as the box |
| ALGO-STS-ADVANCED-1L | 4 | ECOG PS 0-1 | `ecog <= 1` | same criterion as the box |
| ALGO-STS-ADVANCED-1L | 4 | CrCl ≥50 mL/min | `creatinine_clearance_ml_min >= 50` | same criterion as the box |
| ALGO-STS-ADVANCED-2L | 5 | No severe peripheral neuropathy (Grade ≥2) | `peripheral_neuropathy_grade < 2` | same criterion as the box |
| ALGO-UROTHELIAL-METASTATIC-2L | 5 | CrCl ≥30 mL/min | `creatinine_clearance_ml_min >= 30` | same criterion as the box |
| ALGO-UROTHELIAL-METASTATIC-2L | 6 | ECOG PS 0-1 | `ecog <= 1` | same criterion as the box |

The gastric ECOG box was not among the 80 clauses. It gates the same step, so it got a value too.

## Left as a box: 23 clauses in 18 algorithms

| Algorithm | Step | Clauses | What the value would decide | Why it is not restored |
|---|---|---|---|---|
| ALGO-BREAST-HER2-POS-2L | 2 | 1 | Brain metastases → tucatinib | ASCO keeps trastuzumab deruxtecan as second line; tucatinib is a weaker "may be offered". A clinician has to choose. |
| ALGO-BURKITT-1L | 2 | 1 | ECOG ≤3 | The step was redesigned after 2026-08-03; the old clause no longer fits it. |
| ALGO-CHONDROSARCOMA-1L | 1 | 2 | ECOG and unresectable disease | No effect on the route. |
| ALGO-CRC-METASTATIC-2L | 3 | 1 | BRAF V600E excluded before the KRAS G12C branch | The branch leads to sotorasib + cetuximab. The FDA approval is sotorasib + panitumumab after fluoropyrimidine, oxaliplatin and irinotecan. The regimen needs review first. |
| ALGO-FL-2L | 1, 11 | 2 | EZH2 Y641 and ≥2 lines → tazemetostat | Removed on purpose: tazemetostat was withdrawn in all indications [4]. |
| ALGO-GLIOMA-LGG-1L | 3 | 1 | Age <40 | Covers only part of the low-risk box. |
| ALGO-HCC-SYSTEMIC-2L | 4 | 1 | Child-Pugh A | Covers only part of the box. |
| ALGO-HGBL-DH-2L | 3 | 3 | Late relapse, ASCT-eligible, CD20+ | No effect on the route in the profiles tried; late relapse versus axi-cel needs review. |
| ALGO-HNSCC-RM-1L | 1 | 1 | CPS ≥20 → pembrolizumab alone | The box also requires no visceral crisis and fitness. Both single-agent and chemo-combination use are on the label [3]. |
| ALGO-IFS-1L | 1 | 1 | NTRK fusion positive | The step had no branches, so the rule was never read. Handled in the separate change on unread rules. |
| ALGO-IMT-1L | 1 | 1 | ALK fusion positive | Same as ALGO-IFS-1L. |
| ALGO-NSCLC-METASTATIC-2L | 9 | 1 | Active brain metastases | The box says "untreated"; the value does not. PR #641 also edits this file. |
| ALGO-OVARIAN-2L | 4 | 1 | HRD-negative | Covers only part of the box. |
| ALGO-PMBCL-2L | 3 | 1 | CD20 positive | Covers only part of the box; no effect on the route. |
| ALGO-PROSTATE-MCRPC-1L | 3 | 1 | PSMA-PET positive → 177Lu-PSMA-617 | The box also requires no PSMA-negative lesions; VISION excluded such patients [5]. |
| ALGO-PROSTATE-MCRPC-2L | 3 | 1 | PSMA-PET positive → 177Lu-PSMA-617 | Same as ALGO-PROSTATE-MCRPC-1L. |
| ALGO-PTCL-2L | 1 | 2 | Romidepsin accessible, no cardiac contraindication | The US PTCL indication was withdrawn on 2021-07-30 [4]. The romidepsin gate in ALGO-AITL-2L has the same open question. |
| ALGO-RCC-METASTATIC-1L | 5 | 1 | Uncontrolled hypertension → nivolumab + cabozantinib | The Cabometyx label says not to start it in uncontrolled hypertension [6]. The branch itself looks wrong. |

## Sources read

1. Ayvakit (avapritinib) prescribing information, DailyMed set id `645c887c-8cd4-4623-8da9-ac223d71a8b9`.
2. Enhertu label, 05/2026: <https://www.accessdata.fda.gov/drugsatfda_docs/label/2026/761139s041s043lbl.pdf>
3. Keytruda label, 06/2026: <https://www.accessdata.fda.gov/drugsatfda_docs/label/2026/125514s192lbl.pdf>
4. FDA, withdrawn cancer accelerated approvals: <https://www.fda.gov/drugs/resources-information-approved-drugs/withdrawn-cancer-accelerated-approvals>
5. Pluvicto label, 2026: <https://www.accessdata.fda.gov/drugsatfda_docs/label/2026/215833s037lbl.pdf>
6. Cabometyx label, 03/2025, section 5.4: <https://www.accessdata.fda.gov/drugsatfda_docs/label/2025/208692s017lbl.pdf>

NCCN 2026 guidelines were not checked.
