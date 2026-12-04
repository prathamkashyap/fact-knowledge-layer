# Changelog — Experiment History

This file preserves the week-by-week engineering and evaluation record for the
Fact Knowledge Layer: the historical baseline, per-cycle before/after metrics,
per-cluster rationale, and the test-count progression. The top-level
[`README.md`](../README.md) is the current usage and capability document; this
file is the historical archive.

Verified numbers, commit hashes, and gold-set counts below are preserved as
originally recorded. Nothing here changes the protected evaluation artifacts.

---

## Repository history conventions

- Historical branches are intentionally **kept**, not deleted. In particular,
  `improve/fkl-week3-recall-next` and `improve/fkl-week5-recall-next` hold the
  same changes as `main` under different commit hashes; they are preserved as
  historical records. The same convention applies to completed
  feature/integration branches (`codex/*`, `docs/*`, `fix/*`, `improve/*`).
- Published history is **not rewritten or amended**. For example, the malformed
  commit trailer in `2d5370a` is left intact.
- Merges use GitHub merge commits; branches are not force-pushed, squashed, or
  rebased.

---

## Historical test-count progression

Command (each run, Python version noted in the label):

```bash
python -m pytest tests/ -q
```

```
===================== 300 passed, 7 warnings in ~130s (historical Week 5 baseline at d9c68bd) =====================
===================== 444 passed, 7 warnings (earlier audit at 5f6d2ef) =====================
===================== 447 passed, 7 warnings in 147.90s (execution-readiness at e46f59d, Python 3.15.0) =====================
===================== 452 passed, 7 warnings in 152.19s (upload-hardening at da46edb, Python 3.15.0) =====================
===================== 454 passed, 7 warnings in 133.18s (upload-hardening merged onto main, Python 3.14) =====================
===================== 456 passed, 7 warnings in 133.70s (contradiction-search on main, Python 3.14) =====================
===================== 458 passed, 7 warnings in 135.72s (RBI-IMF corroboration, Python 3.14) =====================
===================== 480 passed, 7 warnings in 174.57s (OpenAI-compatible provider, Python 3.14) =====================
===================== 492 passed, 7 warnings in 144.59s (hybrid extraction, Python 3.14) =====================
```

The current README records the fresh full-suite run observed during the
documentation-cleanup session.

---

## Evaluation & baseline (Week 1 onward)

A formal baseline audit was established before polish work commenced. Full artifacts are archived in `docs/validation/`:
- [`docs/validation/BASELINE.md`](../docs/validation/BASELINE.md): Detailed audit log, module inventory, grep records, and defect analyses.
- [`docs/validation/baseline_facts.json`](../docs/validation/baseline_facts.json): The 13 grounded facts extracted from the 6 starter PDFs (Week 1 archive, pre-dedup).
- [`docs/validation/baseline_relationships.json`](../docs/validation/baseline_relationships.json): The 9 relationships produced by the offline reasoning engine (Week 1 archive, duplicate-inflated).
- [`docs/validation/baseline_metrics.json`](../docs/validation/baseline_metrics.json): Processing latencies and candidate page rates.

Week 2 added a quantitative harness with hand-verified gold sets:
- [`scripts/evaluate.py`](../scripts/evaluate.py): fresh-run evaluation over the 6-PDF corpus; writes a diffable snapshot to `docs/evaluation/results.json` (latest run + bounded history of labeled runs).
- [`docs/evaluation/extraction_gold.json`](../docs/evaluation/extraction_gold.json): 27 hand-verified gold claims (8 current-pipeline + 16 deliberate recall misses + 3 audit-induced truths from the Week 4 blast-radius scan; `gold_version: week4-phase2`).
- [`docs/evaluation/relationship_gold.json`](../docs/evaluation/relationship_gold.json): 30 source-verified pair expectations (24 label-expectation + 6 must-stay-absent; `gold_version: week4-phase2`).

**Baseline relationship composition (Week 1 archive, 9 rows):** of the 9 baseline relationship rows, all 3 `CONTRADICTS` were artifacts (Defect B, **0 genuine**); 4 `CORROBORATES` rows were same-document duplicate-extraction artifacts (Defect A); the GDP estimate-vintage `RECONCILABLE` was the genuine correct classification; and the revenue `UNCERTAIN` (missing scope context) became `RECONCILABLE` after Week 2 scope/context capture.

**Gold-set scope note:** the relationship gold set contains 30 source-verifiable expectations for the current corpus; expanding it further requires additional cross-document source material rather than synthetic cases — padding with unverifiable entries would weaken the evaluation. Methodology rule (Weeks 3–4): pair labels are assigned only after source-verifying each pair against the PDFs; copying the reasoner's own output into the gold set is explicitly banned, and a numerical match across two different series (e.g. headline vs. core inflation) must never be lazily labeled CORROBORATES.

---

## Fixed in Week 2

- **Defect A — Duplicate Fact Extraction:** duplicate occurrences of the same claim (e.g. the same director cessation on pp. 40 and 43) are now grouped under one canonical fact by `dedupe_facts()`; suppressed occurrences are retained as `duplicate-evidence` page references. Covered by `tests/test_dedup.py`.
- **Defect B — Resigned vs. Ceased Classification:** same-date `resigned` → `ceased` board-status progressions now classify RECONCILABLE via a bounded status-progression rule instead of falling through to CONTRADICTS. Covered by `tests/test_status_reasoning.py`.
- **Limitation L1 — Standalone/Consolidated Scope:** the broad revenue pattern now recovers `on standalone/consolidated basis` and `FYxx` from the matched sentence, so the scope pair classifies RECONCILABLE instead of UNCERTAIN. Covered by `tests/test_scope_extraction.py`.
- **Evidence Validation:** every fact's evidence string is verified verbatim (whitespace-insensitive) against the raw text of its cited page before persistence; ungrounded facts are rejected and counted. Covered by `tests/test_evidence_validation.py`.

---

## Week 3 Cluster G (gold_version week3-phase0)

A corpus-wide audit of the **original 13** `recall_miss` claims found **0 candidate-page misses, 0 table-layout misses, and 13/13 sentence-pattern gaps**, clustered by cause (macro indicators, comparative periods, loss wording, textual as-of, associated status, appointments, GDP acronym, KPI units). The Week 3 gold-completeness revision then added 3 more source-verified claims, so the gold set now carries **16** `recall_miss` items — Cluster G closes 7 of them and 9 remain tracked. Phase 0/1 closed the macro-indicator cluster:

- **Gold completeness first:** a blast-radius scan of all candidate pages found 3 additional source-verified claims beyond the original four (RBI annual `4.6 per cent in 2024-25`, RBI March 2025 `3.3 per cent`, IMF FY2026/27 projection `4 per cent`), and corrected ex-020's inferred period to the source wording (`September`). The induced matcher pairs were enumerated and source-verified (rel-010..rel-019: 6 RECONCILABLE, 4 UNCERTAIN) *before* any code changed. The `week2-frozen` results snapshot was left untouched.
- **Closed extraction map:** a four-indicator, one-grammar family (`private consumption growth`, `headline inflation`, `core inflation`, `unemployment` with an `(at|to) <number> percent` anchor) extracts exactly those 7 claims and nothing else — guarded by named per-claim regressions, negative-grammar guards, and a corpus-wide blast-radius test asserting the exact claim set.
- **Reasoner rule 8b (period reconciliation):** numeric same-metric pairs whose *both-known* reporting periods differ classify RECONCILABLE with the period difference stated (e.g. September 2025 vs. the 2024-25 annual average). Same-period differences still reach the contradiction rule; forecast pairs still reconcile via the existing forecast rule.
- **Two latent bugs found by the new pairs and fixed:** `normalize_period` collapsed `September 2025` and `March 2025` to the same bare-year key `2025` (which made two different months read as the same period); and the evaluator's claim-key stringifier keyed DB-row `str(4.0)` differently from gold `"4"`. Both had named regression tests added.

---

## Week 4 / Recall Cycle 2 — Cluster A+B (gold_version week4-phase2)

> **Iteration naming:** the branch is `improve/fkl-week3-recall-next` (it began as the next step after Week 3), but the work itself is **Week 4 / Recall Cycle 2 — Comparative Financial Highlights**. Gold versions (`week4-phase2`) and evaluation labels (`week4-p22-highlights`) follow the Week 4 naming; treat "Week 4" and "Recall Cycle 2" as synonyms going forward.

A source-verification audit of the **9 remaining `recall_miss` claims** (ex-009/010/011/012/013/014/015/016/021) confirmed all 9 are true claims against their PDFs, and a corpus-wide blast-radius scan clustered their causes. The selected, best-bounded cluster — **Cluster A+B, the p.22 comparative financial-highlights sentence family** — closed 3 of them:

- **Gold completeness first:** ex-011's scope was corrected from `null` to `consolidated` (source-proven by bullet pairing and the audited p.22 table column), and the blast-radius scan surfaced 3 additional source-verified truth claims induced by the same comparative anchors (ex-025: loss 1,679.68 FY24 standalone; ex-026: loss 8,123.02 FY23 standalone; ex-027: loss 10,077.79 FY23 consolidated) — added as `source: audit_addition` **before** any code changed so the fix would score true claims as TP, not FP.
- **New relationship expectations locked before implementation:** the expanded revenue group and the new loss group generate **11 new pairs (rel-020..rel-030), broken down as 7 RECONCILABLE by scope difference (rule 6) and 4 RECONCILABLE by reporting-period difference (rule 8b)** — each label derived by rule path, then independently source-verified against the single audited p.22 table/bullets; none copied from reasoner output.
- **Implementation without architectural change:** two comparative anchors in pipeline section 2d emit the FY23 revenue tails and the FY24/FY23 loss claims (loss scope inherited from the nearest preceding standalone/consolidated basis clause). No matcher, reasoner, or normalizer changes were required — rules 6 and 8b already existed.
- **Bounded blast radius:** a corpus-wide test asserts the family adds *exactly* the 6 intended annual-report facts; negative grammar guards prove the p.36 "from ₹…" phrasing, "per cent" macro wording, the prospectus, and the Q4 presentation must not fire.
- **Deferred matcher hazard (textual effective-date extraction, ex-012):** blast-radius analysis showed a naive textual `as_of` extractor would produce a degenerate relationship key colliding with an existing must-stay-absent expectation (`rel-003`) — a matcher-level semantics problem, not an extraction problem. The cluster is deliberately deferred until the matcher skips same-document identical relationship keys; this is the gold-first process catching a hazard *before* code, not after.

The five remaining deferred clusters are tracked by descriptive name rather than letter: **textual effective-date extraction** (ex-012, deferred on the matcher hazard above), **associated-status extraction** (ex-013), **director-appointment extraction** (ex-014/015, blast radius also induces 3 further source-verified gold claims), **GDP full-form/footnote extraction** (ex-016, blast radius dedupe-safe with 2 induced pairs), and **EBITDA abbreviated-currency extraction** (ex-021, blast radius exactly 1 hit).

> **Historical vs. current state:** the paragraph above is the Week 4 record and is preserved as it was true at that point. Week 5 closed the director-appointment cluster, so the *current* state is **four remaining misses** — see the Week 5 section below and the current-state sections (Known Limitations, Future Work).

---

## Week 5 / Recall Cycle 3 — Director Appointment Extraction (gold unchanged: week4-phase2)

> **Iteration naming:** the branch is `improve/fkl-week5-recall-next`; the work itself is **Week 5 / Recall Cycle 3 — Director Appointment Extraction**. The evaluation label is `week5-director-appointments`. Gold sets were not touched (`extraction_gold.json` stays at 27, `relationship_gold.json` stays at 30, `gold_version: week4-phase2`) because the selected cluster's entire blast radius was already golded.

An audit of the **6 remaining `recall_miss` claims** (ex-012/013/014/015/016/021) re-verified each against its source PDF and confirmed all gold metadata was already correct, then ran corpus-wide blast-radius scans across all five candidate causes. The selected cluster — **director-appointment extraction (ex-014/ex-015)** — is a bounded two-claim sentence family with exactly 4 corpus hits (annual report p.33 ×2, p.40 ×2) folding to 2 canonical facts, no induced relationship pairs, and no gold expansion:

- **Implementation without architectural change:** a self-contained section 4b in the heuristic pipeline extracts `was appointed as Non-Executive Independent Director [for a period of N years] with effect from <Month DD, YYYY>` sentences as `board status` facts with `as_of` dates and optional term qualifiers. The emitted value conforms to the existing gold definition (`appointed as Non-Executive Independent Director`) — when the first eval run exposed a value-prefix mismatch, the extractor was changed to match gold, not the reverse.
- **Bounded blast radius:** the role slot plus date slot anchors exclude officer appointments, committee memberships (including one for the same director on p.44), Monitoring-Agency engagements, remuneration revisions, and plain Non-Executive Director appointments. A corpus-wide test asserts exactly the 4 source sentences; 9 negative grammar guards cover each rejected shape.
- **Dedup fold:** the p.40 "5 year term" repeats fold into the p.33 canonical fact (fingerprint excludes qualifiers); the canonical claim carries no term qualifier and records `duplicate-evidence: p.40`.
- **No relationship movement:** the two claims are singleton subjects under the matcher's subject-scoped grouping, so the pair set is untouched — relationship gold stays at 30 (24 label + 6 absent) and relationship rows stay at 24.
- **Deferred matcher hazard unchanged (ex-012):** the same-document degenerate-key issue identified in Week 4 is deliberately not addressed in this cycle; it belongs to a future matcher-focused cluster that must be independently audited first.

---

## Before / After (Week 5 / Recall Cycle 3 — Director Appointments)

| Metric | Post-Week 4 (`week4-p22-highlights`) | Post-Week 5 (`week5-director-appointments`) |
|---|---|---|
| Extraction precision | 1.0000 | **1.0000** |
| Extraction recall | 0.7778 | **0.8519** |
| Extraction F1 | 0.8750 | **0.9200** |
| Period capture | 1.00 | **1.00** |
| Scope capture | 1.00 | **1.00** |
| Relationship accuracy | 1.0000 (30/30) | **1.0000 (30/30)** |
| Absent-expectation compliance | 1.0000 | **1.0000** |
| Extraction gold | 27 (16 recall_miss + 3 audit_addition + 8 current_pipeline) | **27** (unchanged — gold not modified this cycle) |
| Relationship gold | 30 (24 label + 6 absent) | **30** (unchanged) |
| Facts (clean run) | 21 | **23** |
| Relationships (clean run) | 24 (20 RECONCILABLE + 4 UNCERTAIN, 0 CONTRADICTS, 0 CORROBORATES) | **24** (unchanged) |
| Tests | 282 | **300** (historical Week 5 baseline); 444 (audit at 5f6d2ef); 447 (execution-readiness at e46f59d); 452 (upload-hardening at da46edb); 454 (upload-hardening merged onto main); 456 (contradiction-search); **458 current** (RBI-IMF corroboration, Python 3.14) |
| Remaining recall misses | 6 | **4** (ex-012, ex-013, ex-016, ex-021) |

## Before / After (Week 2)

| Metric | Pre-fix baseline | Post-Week-2 |
|---|---|---|
| Extraction precision | 0.6154 | **1.0000** |
| Extraction recall | 0.3810 | 0.3810 |
| Extraction F1 | 0.4706 | **0.5517** |
| Period capture | 0.50 | **1.00** |
| Scope capture | 0.00 | **1.00** |
| Relationship accuracy | 0.5556 | **1.0000** |
| Absent-expectation compliance | 0.6667 | **1.0000** |
| Facts (clean run) | 13 (5 duplicate) | **8** |
| Relationships (clean run) | 9 (duplicate-inflated) | **3** (all RECONCILABLE) |

## Before / After (Week 3 Cluster G)

| Metric | Post-Week-2 (`week2-frozen`) | Post-Cluster-G (`week3-cluster-g`) |
|---|---|---|
| Extraction precision | 1.0000 | **1.0000** |
| Extraction recall | 0.3810 | **0.6250** |
| Extraction F1 | 0.5517 | **0.7692** |
| Period capture | 1.00 | **1.00** |
| Scope capture | 1.00 | **1.00** |
| Relationship accuracy | 1.0000 (9/9) | **1.0000 (19/19)** |
| Absent-expectation compliance | 1.0000 | **1.0000** |
| Facts (clean run) | 8 | **15** |
| Relationships (clean run) | 3 (all RECONCILABLE) | **13** (9 RECONCILABLE + 4 UNCERTAIN, 0 CONTRADICTS, 0 CORROBORATES) |

## Before / After (Week 4 / Recall Cycle 2 — Cluster A+B)

| Metric | Post-Cluster-G (`week3-cluster-g`) | Post-Cluster-A+B (`week4-p22-highlights`) |
|---|---|---|
| Extraction precision | 1.0000 | **1.0000** |
| Extraction recall | 0.6250 | **0.7778** |
| Extraction F1 | 0.7692 | **0.8750** |
| Period capture | 1.00 | **1.00** |
| Scope capture | 1.00 | **1.00** |
| Relationship accuracy | 1.0000 (19/19) | **1.0000 (30/30)** |
| Absent-expectation compliance | 1.0000 | **1.0000** |
| Extraction gold | 24 | **27** (16 recall_miss + 3 audit_addition + 8 current_pipeline) |
| Relationship gold | 19 | **30** (24 label + 6 absent) |
| Facts (clean run) | 15 | **21** |
| Relationships (clean run) | 13 (9 RECONCILABLE + 4 UNCERTAIN) | **24** (20 RECONCILABLE + 4 UNCERTAIN, 0 CONTRADICTS, 0 CORROBORATES) |
| Tests | 266 | **282** |

Reproduce with:

```bash
python scripts/evaluate.py --label <name>   # fresh run; appends to history in docs/evaluation/results.json
```

---

## Clean ingest summary (Weeks 1–5)

| Metric | Week 1 Baseline | Post-Week 2 | Post-Week 3 (Cluster G) | Post-Week 4 (Cluster A+B) | Post-Week 5 (Director Appointments) |
|---|---|---|---|---|---|
| Ingested Documents | **6** | **6** | **6** | **6** | **6** |
| Pages Parsed | **511** | **511** | **511** | **511** | **511** |
| Extracted Facts | 13 (incl. 5 duplicates) | **8** (deduplicated) | **15** (deduplicated) | **21** (deduplicated) | **23** (deduplicated) |
| Relationships | 9 (duplicate-inflated) | **3** (all RECONCILABLE, 0 CONTRADICTS, 0 UNCERTAIN) | **13** (9 RECONCILABLE + 4 UNCERTAIN, 0 CONTRADICTS) | **24** (20 RECONCILABLE + 4 UNCERTAIN, 0 CONTRADICTS) | **24** (20 RECONCILABLE + 4 UNCERTAIN, 0 CONTRADICTS) |
| Total Ingestion Time | ~29 s | ~29 s (eval wall time ~36–55 s includes gold matching) | ~29 s (eval wall time ~36–55 s includes gold matching) | ~29 s (eval wall time ~29–55 s includes gold matching) | ~29 s (eval wall time ~29 s includes gold matching) |

*(Note: Earlier runbook documentation reflected an earlier spike using permissive, ungrounded heuristics. The current precision-focused offline pipeline yields 23 verified facts and 24 grounded relationships at precision 1.0000; the Week 1 archive of 13/9 remains in `docs/validation/` for provenance.)*

---

## Held-out baseline (Phase 1)

The first held-out deterministic baseline is recorded separately:
[`docs/evaluation/heldout_baseline_report.md`](../docs/evaluation/heldout_baseline_report.md)
and [`docs/evaluation/HELDOUT_BASELINE_PROTOCOL.md`](../docs/evaluation/HELDOUT_BASELINE_PROTOCOL.md).
Frozen Week 5 baseline `d9c68bd424883a09107b7507e348107e9f4fbc41`; gold commit
`979563f9af7bb054fd24c856010998a9be989bdd`; protocol commit
`914eb8ca36f6e95ab331170b1d9e78c80cfbeba4`. Sampled-gold recall was **0/50**
(Rolls-Royce 0/27, IMF UK Article IV 0/23); one IMF candidate was retained and
left unadjudicated. Precision/F1 are not claimed because the annotation is not
exhaustive. No sealed PDF was processed and no gold annotation was changed.
