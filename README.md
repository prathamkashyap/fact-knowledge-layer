# Fact Knowledge Layer

> Grounded cross-document fact extraction and epistemic reasoning engine.

Originally developed for the VIT 2026 Engineering Intern assignment, this repository provides a deterministic, auditable pipeline that parses multi-page PDFs, extracts structured factual assertions with verbatim source evidence, normalizes metrics across sources, and determines whether cross-document fact pairs **corroborate**, **contradict**, **reconcile**, or remain **uncertain**.

[Watch the ≤3-minute video demo](https://drive.google.com/file/d/1YXpP6BZX0QCNputBu7vanfl3royLB2t3/view?usp=sharing)

---

## What it can and cannot do

**It can:**
- Run **fully offline and deterministically**: parse PDFs, prioritize candidate pages, extract facts with verbatim evidence, normalize entities/units/periods, match cross-document claims, and classify relationships with no API keys or network calls.
- Reproduce a **live starter result** of 6 documents / 511 pages → **24 facts, 26 relationships = 1 CORROBORATES + 21 RECONCILABLE + 4 UNCERTAIN, 0 CONTRADICTS**. The live `CORROBORATES` is RBI↔IMF real GDP growth 6.5% for FY2024/25 (RBI Annual Report p.23 vs IMF Article IV p.10); the Case 2 audit finds **0 genuine contradictions** in the starter corpus and explains every differing-value pair by period, scope, vintage, or unresolved context.
- Demonstrate `CONTRADICTS` through **clearly labelled synthetic fixtures** (same metric/period, 6.5% vs 7.2%) routed through the full pipeline — the label is not seeded into the starter data.
- Optionally use an **OpenAI-compatible `LLMProvider`** via `rules` / `llm` / `hybrid` extraction modes. LLM proposals pass a schema + cited-page + verbatim-evidence gate; retries and caching are bounded, and the API key is never logged.

**It cannot (current limits):**
- Reliably turn **multi-tier financial tables** into facts. Table II.2.1 (p.24) and Appendix Table 1 (p.91) in the RBI excerpt still yield no facts; table-to-fact extraction is future work.
- Exceed its current precision-first recall: the offline extractor matches **23 of 27** in-sample gold claims. Four are deliberate, tracked misses (textual effective-date, associated-status, GDP full-form/footnote, EBITDA abbreviated-currency).
- Claim **live-LLM held-out scores**: the provider and hybrid modes are implemented and offline-tested, but a live-model held-out evaluation has not been measured. The deterministic held-out baseline is **0/50 sampled-gold recall**, with no precision/F1 claimed because the annotation is not exhaustive.
- Exercise a live external model in the default test suite: every default test is 100% offline (`MockProvider` / `httpx.MockTransport`).

---

## Quickstart

Run a fresh clone from terminal to interactive UI in under two minutes:

```bash
# 1. Clone the repository
git clone https://github.com/prathamkashyap/fact-knowledge-layer.git
cd fact-knowledge-layer

# 2. Set up virtual environment and install dependencies
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 3. Verify the regression suite
python -m pytest tests/ -q

# 4. Load the bundled starter demo database
python scripts/load_starter_demo.py

# 5. Launch the application against the demo database
FACT_LAYER_DB_PATH=data/demo.db uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open **[http://127.0.0.1:8000/ui](http://127.0.0.1:8000/ui)** in your browser. Real facts, cross-document comparisons, and evidence trails are visible immediately.

> **Temporary or external database:** `load_starter_demo.py` accepts `--db PATH` (and otherwise honors `FACT_LAYER_DB_PATH`) so the demo can live outside the checkout:
> ```bash
> python scripts/load_starter_demo.py --db /tmp/fkl-demo.db
> FACT_LAYER_DB_PATH=/tmp/fkl-demo.db uvicorn app.main:app --host 127.0.0.1 --port 8000
> ```
> Set `FACT_LAYER_UPLOAD_DIR` to keep files from `POST /upload` outside the checkout as well. The upload directory is created only when the first upload arrives.

> **Clean Knowledge Base Mode:** Running the server without `FACT_LAYER_DB_PATH` starts a clean, empty knowledge base at `data/fact_layer.db`:
> ```bash
> uvicorn app.main:app --host 127.0.0.1 --port 8000
> ```

### Verification commands

Run these after installing dependencies; all require no API keys and use temporary databases/uploads:

```bash
# Regression suite (100% offline)
python -m pytest tests/ -q

# End-to-end smoke: load starter docs, start the real app, exercise UI + API + upload
python scripts/smoke_check.py

# Combined demonstration: synthetic CORROBORATES/CONTRADICTS + live starter outcomes
python scripts/validate_demonstrations.py

# Case 2 audit: search the real starter corpus for genuine contradictions
python scripts/search_contradictions.py
```

`smoke_check.py` loads the six starter PDFs into a temporary database outside the repository, starts FastAPI on a free port, checks `/health`, `/`, `/ui`, `/documents`, `/facts`, `/facts/{id}`, `/relationships`, and `/stats`, uploads one bundled starter PDF, then removes its temporary database/uploads. It exits non-zero on any failed stage and leaves evaluation artifacts untouched.

---

## Optional OpenAI-compatible LLM provider

The default runtime is offline and deterministic. To route `/upload` extraction and fact comparison through an OpenAI-compatible chat-completions endpoint, export:

```bash
export LLM_PROVIDER=openai
export LLM_API_KEY=...                    # never committed or logged
export LLM_MODEL=gpt-4o-mini              # any compatible model id
export LLM_BASE_URL=https://api.openai.com/v1   # optional; defaults to OpenAI
```

Leave `LLM_PROVIDER` unset (or set it to `offline`, `none`, `heuristic`, or `disabled`) to keep the offline heuristic engine. The client requests strict JSON, validates responses with Pydantic, retries transport errors, `429`, `5xx`, and malformed JSON within a bounded backoff budget, and caches successful page extractions by `(page text hash, prompt version, model)` for the process lifetime. The API key is never logged, and a misconfigured provider logs a warning and falls back to offline mode rather than blocking server startup.

The model only *proposes* facts. Before persistence, `extract_facts_from_page` enforces the same evidence gate as the offline path: each fact must be a valid `Fact`, cite the current page (or leave the page unknown), and quote a verbatim substring of that page's raw text; otherwise it is rejected and counted. Normalization, dedupe, and relationship reasoning are unchanged, so enabling a provider cannot bypass grounding. Default tests stay 100% offline via `httpx.MockTransport`; no live API test is required.

### Extraction modes

`process_document_pipeline` and the extraction helpers accept `extraction_mode`:

| Mode | Behavior |
|---|---|
| `rules` | Deterministic heuristics only; any provider is ignored. Default when no provider is configured. |
| `llm` | Provider extraction only; every proposal passes the schema/cited-page/verbatim-evidence gate. |
| `hybrid` | Runs rules and the provider on each candidate page, normalizes both, and merges by `fact_fingerprint`. Agreement emits one fact with `provenance: rules` + `provenance: llm`; disagreement keeps both grounded facts with distinct provenance so neither is silently dropped. `dedupe_facts` runs after the merge. |

Select a mode with `extraction_mode=` or `LLM_EXTRACTION_MODE=rules|llm|hybrid`. Unset preserves legacy behavior: a provider selects `llm`, otherwise `rules`. Unknown modes, or `llm`/`hybrid` without a provider, fall back to `rules` with a warning. `rules` mode is unchanged from the deterministic baseline. For hybrid confidence, agreement uses the stated `0.99`, LLM-only uses `0.80`, and rules-only keeps the extractor's own confidence; model-reported numbers are clamped but never treated as calibrated.

### Compare all three modes in one command

`scripts/compare_extraction_modes.py` runs `rules`, `llm`, and `hybrid` over one PDF and prints a single summary table (facts, evidence-valid %, rejected candidates, provenance mix, provider calls, time). It works fully offline by default: `--provider-mode offline-mock` seeds a deterministic `MockProvider` with verbatim quotes from the target document, so no API key is needed. Use `--provider-mode env` to exercise a configured provider via `get_provider_from_env()` (it fails cleanly when `LLM_PROVIDER` is unset).

```bash
# Default bundled RBI excerpt, offline mock provider
python scripts/compare_extraction_modes.py

# Any PDF, with an explicit deterministic baseline count
python scripts/compare_extraction_modes.py --pdf path/to/report.pdf --baseline-facts 12

# Real provider from the environment (requires LLM_PROVIDER/LLM_API_KEY/LLM_MODEL)
python scripts/compare_extraction_modes.py --provider-mode env
```

Example output (default PDF, offline mock):

```
Config   Facts Evidence-Valid % Rejected   Provenance Mix Provider Calls   Time (ms)
------------------------------------------------------------------------------------
rules        3            100.0        0            3/0/0              0      1382.7
llm          3            100.0        0            0/3/0             88         1.6
hybrid       3            100.0        0            0/0/3             88      1540.6

Provenance Mix = rules-only / llm-only / both-agree
Baseline check: rules facts = 3 (expected 3) — OK
```

The command copies the PDF into a `TemporaryDirectory`, removes it on exit (unless `--keep-temp`), and exits `0` only when all three modes run with 100% evidence validity and `rules` reproduces the deterministic baseline count (`3` for the bundled default PDF, or `--baseline-facts`). Missing PDFs and unconfigured `env` mode exit `2`; a baseline mismatch exits `1`.

---

## Architecture

The system follows a linear, deterministic pipeline where each stage has a single responsibility and clean boundaries:

```
PDF Document
    │
    ▼
[ 1. PyMuPDF Parser ] ─── Extract text blocks, detect tables, score candidate pages
    │
    ▼
[ 2. Fact Extraction ] ── Pull structured assertions (Subject, Predicate, Value, Unit, Period, Evidence)
    │
    ▼
[ 3. Normalization ] ──── Canonicalize entities & metrics, standardize units & fiscal periods
    │
    ▼
[ 4. Candidate Matching ] Group by canonical subject+predicate, compute deterministic dimension diffs
    │
    ▼
[ 5. Epistemic Reasoner ] Classify relationship (CORROBORATES, CONTRADICTS, RECONCILABLE, etc.)
    │
    ▼
[ 6. SQLite Persistence ] Thread-safe storage with search indices & foreign key cascades
    │
    ▼
[ 7. FastAPI & UI ] ───── REST API + embedded zero-build Fact Explorer UI
```

### Pipeline Modules

| Stage | Module | Responsibility |
|---|---|---|
| **Parse & Prioritize** | `app/pdf_parser.py` | Extracts text and tables; prioritizes high-density candidate pages via keyword and numeric scoring. |
| **Extraction** | `app/pipeline.py`, `app/extraction.py` | Pulls grounded facts with verbatim source evidence sentences from candidate pages. |
| **Normalization** | `app/normalizer.py` | Canonicalizes company names and metrics; converts units (e.g. crore to million); normalizes fiscal periods. |
| **Matching** | `app/matcher.py` | Pairs facts sharing canonical subjects/predicates; evaluates per-dimension sameness (period, unit, scope, qualifiers). |
| **Reasoning** | `app/reasoner.py` | Applies strict epistemic rules to dimension diffs to classify relationship type, confidence, and rationale. |
| **Storage** | `app/database.py` | Thread-safe SQLite persistence for documents, pages, grounded facts, comparisons, and full audit traces. |
| **Interface** | `app/main.py` | FastAPI application exposing REST endpoints and the responsive, single-page Fact Explorer UI. |
| **Provider** | `app/providers.py` | `LLMProvider` ABC, deterministic `MockProvider`, and an offline-testable OpenAI-compatible client behind `get_provider_from_env()`. |

---

## Fact and Evidence Model

Facts are structured, verifiable units of knowledge rather than unstructured text chunks:

```python
class Fact(BaseModel):
    id: str                         # Unique identifier
    subject: str                    # Entity or topic (e.g. "India real GDP growth")
    predicate: str                  # Metric asserted (e.g. "growth rate", "revenue", "board status")
    value: Union[float, str]        # Quantitative (6.5) or categorical ("resigned from the Board")
    unit: Optional[str]             # Standardized unit (%, INR million, ₹ crore)
    period: Optional[str]           # Fiscal year or quarter (FY2024, 2024-25, Q4 FY24)
    as_of: Optional[str]            # Effective date for events (e.g. "August 24, 2023")
    scope: Optional[str]            # Reporting basis ("standalone", "consolidated")
    qualifiers: List[str]           # Context modifiers ("First Advance Estimate", "forecast")
    evidence: Evidence              # Source grounding: document_id, page_number, verbatim source sentence
    canonical_subject: str          # Normalized entity name
    canonical_predicate: str        # Normalized metric category
    normalized_value: float         # Converted value in baseline units
    normalized_unit: str            # Baseline unit
    normalized_period: str          # Standardized period string
```

### Relationship Categories & Epistemic Rules

Cross-document fact pairs are evaluated across all dimensions and assigned one of five relationships:

| Relationship | Definition | Example |
|---|---|---|
| **CORROBORATES** | Independent sources assert identical metrics for the same entity, period, and scope. | Two independent reports confirming the same executive resignation date. |
| **RECONCILABLE** | Apparent numeric or textual difference explained by contextual variance (vintage, scope, date). | 6.4% First Advance Estimate vs. 6.5% updated actual for same FY. |
| **CONTRADICTS** | Same entity, metric, period, and scope with mutually incompatible claims about a realized outcome. | Contradicting reported historical figures without reconciling context. |
| **UNCERTAIN** | Related topics, but missing context, ambiguous period, or detached table layout prevents safe judgment. | Standalone vs. consolidated revenues when reporting scope cannot be verified. |
| **UNRELATED** | Different entities or non-comparable metrics sharing superficial terminology. | Revenue of Company A vs. GDP of Country B. |

**Guiding Epistemic Principles:**
1. *A numerical difference is not automatically a contradiction.* Vintage, reporting scope, or accounting standards often reconcile differences.
2. *A numerical match is not automatically corroboration.* Matching numbers across different sub-periods or scopes are coincidental, not confirmatory.
3. *Forecasts are not facts.* Divergent projections from different institutions reflect model variance, not real-world contradictions.
4. *Grounding is non-negotiable.* An assertion without document, page, and exact source text is discarded.

---

## Starter Datasets & Demo Loader

The repository ships with two multi-source document packages in `starter-datasets/`:
1. **India Macroeconomy:** `01-india-economic-survey-2024-25-excerpt.pdf` (Government of India), `02-rbi-annual-report-2024-25-excerpt.pdf` (Reserve Bank of India), `03-imf-india-2025-article-iv-excerpt.pdf` (International Monetary Fund).
2. **Delhivery Corporate Disclosures:** `01-delhivery-prospectus-2022-excerpt.pdf` (IPO Prospectus), `02-delhivery-annual-report-fy24-excerpt.pdf` (Annual Report FY24), `03-delhivery-q4-fy24-earnings-presentation.pdf` (Quarterly Earnings).

`scripts/load_starter_demo.py` discovers all 6 PDFs, resets a dedicated SQLite database (`data/demo.db` by default, or `--db PATH` / `FACT_LAYER_DB_PATH`), calls the identical `process_document_pipeline` used by `/upload` (no mocked ingestion or hand-seeded facts), prints live counts, and exits non-zero on error.

---

## Live reasoning demonstrations

The starter dataset produces **CORROBORATES**, **RECONCILABLE** (GDP vintage / scope distinctions), and **UNCERTAIN** (ambiguous reporting period) live from real source material. **CONTRADICTS** is the only outcome not present in the starter run; it is demonstrated through clearly labelled synthetic fixtures routed through the full pipeline, not seeded.

```bash
# All four required cases + live starter results in one suite
python -m pytest tests/test_demo_loader.py tests/test_synthetic_reasoning_cases.py tests/test_unseen_pdf.py -q --tb=short

# Repeatable standalone demonstration (synthetic correlation + contradiction)
python scripts/validate_demonstrations.py

# Repeatable audit: search the real starter corpus for contradictions
python scripts/search_contradictions.py
```

Observed outcomes:

- **CORROBORATES** — live starter pair: RBI Annual Report *"GDP at constant prices ... is estimated to have grown by 6.5 per cent in 2024-25"* (p.23) and IMF Article IV *"real GDP grew by 6.5 percent in FY2024/25"* (p.10), `conf=0.96`. Also covered synthetically (2 independent fixtures, 6.5 % FY2024/25).
- **CONTRADICTS** — synthetic pair (same metric/period, 6.5 % vs 7.2 %, `conf=0.85`).
- **RECONCILABLE** — starter-data GDP vintage (RBI/IMF 6.5 % vs Economic Survey 6.4 % First Advance Estimate) and scope/standalone-vs-consolidated pairs.
- **UNCERTAIN** — starter-data ambiguous headline-inflation periods.
- **Unseen-PDF** — `tests/test_unseen_pdf.py` runs a synthetic non-starter PDF through parse → extract → normalize → match → reason → persist → `/documents`, `/facts`, `/facts/{id}`; docs and facts have full evidence.

Every fixture carries `[SYNTHETIC DEMONSTRATION FIXTURE - illustrative, not real-world data]`; it is not presented as real-world financial information, and the default runs exercise the offline deterministic heuristic engine rather than a live external LLM provider.

### Live RBI↔IMF corroboration (resolved: 6.5% real GDP growth, FY2024/25)

The bundled IMF India 2025 Article IV excerpt states *"real GDP grew by 6.5 percent in FY2024/25"* (p.10). The bundled RBI Annual Report 2024-25 excerpt states the same figure in section II.2.3 as *"GDP at constant prices – is estimated to have grown by 6.5 per cent in 2024-25"* (p.23). The offline extractor originally handled only the `real GDP ... grew by` phrasing, so the RBI claim produced no fact and no pairing was possible.

`extract_heuristic_facts_from_page` now has a generic, document-agnostic pattern for `GDP at constant prices ... (grew|grown|grow|increased) by X per cent in <period>`, with the verbatim sentence as evidence. The RBI fact normalizes to the same subject/predicate/period as the IMF fact (canonical `India` / `gdp_growth`, `FY2024-25`) and the reasoner emits a live `CORROBORATES` (`conf=0.96`) grounded on both pages. Forward-looking wording (`projected`, `forecast`, `expected`, `outlook`) is preserved as a `forecast` qualifier, so a projection is never mistaken for a realized corroboration.

Table rows (Table II.2.1 p.24 and Appendix Table 1 p.91) still yield no facts; general table-to-fact extraction remains future work and is not needed for this corroboration.

### Contradiction search over the starter corpus (Case 2)

`scripts/search_contradictions.py` loads the six starter PDFs through the real demo loader into a temporary database, then runs the same candidate matcher and deterministic reasoner the application uses. It groups facts by `canonical_subject`/`canonical_predicate` and inspects `period`, `scope`, `unit`, `qualifiers`, and estimate vintage. It reports any `CONTRADICTS` output plus every same-metric pair whose values differ, along with the exact dimension that explains the difference and the source document + page.

Observed on the current branch (24 facts, 26 candidate pairs): **0 CONTRADICTS**, 1 CORROBORATES, 21 RECONCILABLE, 4 UNCERTAIN. All 24 differing-value pairs are explained by an explicit dimension, so none is a genuine contradiction:

- **Estimate vintage** — India real GDP growth 6.5% for FY2024/25 (IMF Article IV p.10) vs 6.4% FY25 First Advance Estimate (Economic Survey p.4).
- **Reporting scope** — Delhivery revenue and loss standalone vs consolidated figures (Annual Report FY24 p.22).
- **Reporting period** — Delhivery FY24 vs FY23 figures; India headline inflation across September 2025, March 2025, 2024-25, and FY2026/27.
- **Ambiguous period / core vs headline series** — India inflation pairs (1.5%, 4.6%, 4.0%, 3.3%) where at least one period is unspecified, leaving them UNCERTAIN.
- **Role-transition timeline** — Suvir Suren Sujan "resigned from the Board" (p.33) vs "ceased to be a Director" (p.40), both effective 24 August 2023.

The starter corpus therefore contains no genuine contradiction: every differing-value pair is reconciled by period, scope, estimate vintage, or unresolved context, and the reasoner does not misclassify any of them as `CONTRADICTS`. `tests/test_synthetic_reasoning_cases.py` covers `CONTRADICTS` through illustrative synthetic fixtures, and `tests/test_contradiction_search.py` guards this audit helper (period difference → RECONCILABLE; same-period value conflict → CONTRADICTS).

### Demo video script (≤3 minutes)

1. **Setup (30s):** Clone repo, `pip install -r requirements.txt`, `python scripts/load_starter_demo.py --db /tmp/demo.db`, launch `FACT_LAYER_DB_PATH=/tmp/demo.db uvicorn app.main:app`.
2. **Live starter run (45s):** Open `/ui`, show `/health` stats (6 docs, 511 pages, 24 facts, 26 relationships: 1 CORROBORATES + 21 RECONCILABLE + 4 UNCERTAIN). Click the RBI↔IMF corroboration (RBI p.23 vs IMF p.10, both 6.5% FY2024-25) and a RECONCILABLE case (Economic Survey 6.4% vs RBI/IMF 6.5%), showing evidence, dimensions, and reason.
3. **Synthetic reasoning (45s):** Run `python -m pytest tests/test_synthetic_reasoning_cases.py -q`. Show `CORROBORATES` (`conf=0.96`) and `CONTRADICTS` (`conf=0.85`) from the illustrative synthetic fixtures (noting `python scripts/validate_demonstrations.py` as the combined single-command runner).
4. **Unseen-PDF (30s):** Run `python -m pytest tests/test_unseen_pdf.py -q`. Show the pipeline processing a synthetic non-starter PDF, facts with grounded evidence, and `/facts/{id}` retrieval.
5. **Wrap (30s):** Summarize the four verified deterministic reasoning outcomes, note that the RBI↔IMF corroboration is live from real source material while the contradiction remains illustrative, and identify general table-to-fact extraction as the next engineering milestone.

---

## API Reference

The FastAPI service exposes 10 REST endpoints:

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | System status, reasoning mode, and aggregate database counts. |
| `POST` | `/upload` | Multipart upload for one or more PDF files for immediate pipeline execution. |
| `GET` | `/documents` | List all ingested documents with page counts and candidate ratios. |
| `GET` | `/documents/{id}` | Detailed page-by-page metadata and scoring breakdown for a document. |
| `GET` | `/facts` | Query extracted facts with filters (`search`, `document_id`, `limit`, `offset`). |
| `GET` | `/facts/{id}` | Single fact detail including verbatim evidence and all linked relationships. |
| `GET` | `/relationships` | Query comparisons with filters (`relationship`, `fact_id`, `document_id`). |
| `GET` | `/stats` | System summary statistics and relationship distribution breakdown. |
| `GET` | `/` | Responsive Fact Explorer single-page UI. |
| `GET` | `/ui` | Alias redirect to Fact Explorer UI. |

### Upload Example (cURL)

```bash
curl -X POST http://127.0.0.1:8000/upload \
  -F "files=@starter-datasets/delhivery/01-delhivery-prospectus-2022-excerpt.pdf"
```

---

## Fact Explorer UI

The embedded UI is implemented without frontend frameworks or external CDNs:
- **Fact Explorer Tab:** Real-time search across entities, metrics, and evidence snippets. Modal view reveals normalized values, fiscal periods, and cross-document links.
- **Cross-Document Relationships Tab:** Filter relationships by category (`CORROBORATES`, `RECONCILABLE`, `CONTRADICTS`, `UNCERTAIN`). Inspect side-by-side fact cards with dimension chips (`same` vs `different`) and reasoning rationale.
- **Example Reasoning Cases Tab:** Live demonstration cases with verified status indicators.
- **Upload & Ingest Tab:** Drag-and-drop PDF ingestion with immediate client feedback.
- **Documents Tab:** Ingested document catalog with candidate page ratios and processing latencies.

---

## Testing summary

Fresh full-suite run during the documentation-cleanup session (Python 3.14.6):

```bash
python -m pytest -q
# 497 passed, 7 warnings in 209.31s (0:03:29)
```

Also verified in that session:

- `python scripts/search_contradictions.py` — no genuine `CONTRADICTS` in the starter corpus.
- `python scripts/validate_demonstrations.py` — all demonstration stages passed (synthetic + live starter + unseen PDF).
- `python scripts/smoke_check.py` — passed (load, startup, UI, read-only API, upload).

Selected suites (coverage focus):

| Test File | Coverage Focus |
|---|---|
| `tests/test_gate1.py` | PDF text parsing, table detection heuristics, candidate page prioritization scoring. |
| `tests/test_gate2.py` | Structured fact schema validation, evidence grounding, regex pattern edge cases. |
| `tests/test_gate3.py` | Entity/predicate canonicalization, unit conversion (crore/million/lakh), period alignment. |
| `tests/test_gate4.py` | Epistemic relationship classification, confidence scoring, heuristic rule validation. |
| `tests/test_gate5.py` | FastAPI endpoints, health checks, persistence operations, UI serving. |
| `tests/test_pipeline_integration.py` | End-to-end multi-document pipeline runs, database round-trips, serialization. |
| `tests/test_demo_loader.py` | Demo path resolution, starter discovery, clean errors, e2e smoke load. |
| `tests/test_macro_indicators.py` | Cluster G gold regressions (ex-017..ex-024), negative grammar guards, blast-radius and period-reconciliation tests. |
| `tests/test_comparative_highlights.py` | Cluster A+B gold regressions (ex-009/010/011/025/026/027), negative grammar guards, blast-radius and pair-label guards. |
| `tests/test_director_appointments.py` | ex-014/ex-015 gold regressions, dedup fold guards, negative grammar guards, no-pairs matcher guards. |
| `tests/test_evaluate.py` | Gold-set integrity (counts, ids, verdicts) and scoring-key semantics. |
| `tests/test_dedup.py` | Duplicate fact folding and provenance qualifiers. |
| `tests/test_evidence_validation.py` | Verbatim evidence grounding against the cited page before persistence. |
| `tests/test_scope_extraction.py` | Standalone/consolidated scope and fiscal-year capture. |
| `tests/test_status_reasoning.py` | Resigned→ceased temporal progression rule. |
| `tests/test_llm_provider.py` | Offline provider factory, JSON validation, retries/backoff, caching, secret-free logs, comparison, evidence gate. |
| `tests/test_hybrid_extraction.py` | Mode resolution, fingerprint provenance merging, disagreement retention, gate rejection, safe skips, SQLite persistence. |
| `tests/test_compare_extraction_modes.py` | Single-command rules/llm/hybrid comparison runner: offline-mock seeding, 100% evidence validity, hybrid provenance merge, temp-dir cleanup, clean failures. |
| `tests/test_table_regression.py` | Multi-column table layout regression fixtures. |

For the historical test-count progression (300 → 444 → 447 → 452 → 454 → 456 → 458 → 480 → 492) and per-cycle records, see [`docs/CHANGELOG.md`](docs/CHANGELOG.md).

---

## Evaluation snapshot

**In-sample (deterministic rules, Week 5 / Recall Cycle 3):** extraction precision **1.0000**, recall **0.8519**, F1 **0.9200**; period capture **1.00**; scope capture **1.00**; relationship accuracy **1.0000 (30/30)**; absent-expectation compliance **1.0000**; clean run **23 facts, 24 relationships**. Per-cycle before/after tables and cluster rationale are archived in [`docs/CHANGELOG.md`](docs/CHANGELOG.md).

**Held-out (deterministic baseline):** **0/50** sampled-gold recall (Rolls-Royce 0/27, IMF UK Article IV 0/23), with one retained IMF candidate left unadjudicated. Precision/F1 are intentionally **not** claimed because the annotation is not exhaustive. Details: [`docs/evaluation/heldout_baseline_report.md`](docs/evaluation/heldout_baseline_report.md) and [`docs/evaluation/HELDOUT_BASELINE_PROTOCOL.md`](docs/evaluation/HELDOUT_BASELINE_PROTOCOL.md).

**Live-LLM held-out:** not yet measured.

---

## Known limitations (current)

1. **Table layout detachment:** complex financial tables with multi-tier column headers can detach from numerical cells during raw PyMuPDF text extraction. A Week 3 audit found 0 of the 13 tracked recall misses were caused by page selection or table layout (all were sentence-pattern gaps), so table work is recall-neutral for the current harness — but multi-tier table-to-fact extraction remains unsupported.
2. **Extraction recall:** the offline extractor is precision-first and matches 23 of 27 in-sample gold claims. The 4 tracked misses are textual effective-date extraction (ex-012), associated-status extraction (ex-013), GDP full-form/footnote extraction (ex-016), and EBITDA abbreviated-currency extraction (ex-021).
3. **Optional LLM path evaluation:** the provider and hybrid modes are implemented and fully offline-tested, but no live-model held-out score has been measured.

Historical defect fixes (Week 2 duplicate extraction, resigned→ceased progression, scope capture, evidence validation) are recorded in [`docs/CHANGELOG.md`](docs/CHANGELOG.md).

---

## Design Decisions and Trade-offs

- **SQLite over Graph/Vector DBs:** The problem domain requires relational joins between facts, evidence, and comparisons. SQLite provides zero-configuration, thread-safe, ACID-compliant persistence without requiring background daemon processes or external infrastructure.
- **Deterministic Candidate Prioritization:** Running complete PDF text through language models is computationally expensive and slow. The pipeline scores pages by financial keyword density, table occurrences, and numerical frequency, focusing extraction on the top candidate pages.
- **Verbatim Evidence Linking:** Every fact retains an exact sentence slice from the source text. This provides human auditability and prevents ungrounded hallucinations.
- **Provider Abstraction with Offline Fallback:** An abstract `LLMProvider` interface decouples the core logic from specific model providers. The application defaults to deterministic offline heuristics so it can be evaluated reliably without API keys.
- **Single-File Zero-Build UI:** Keeping the frontend in vanilla HTML/CSS/JavaScript within the repository avoids Node.js dependencies, build steps, or bundle tooling.

---

## Future Work

- **Extraction recall:** 4 hand-verified gold claims remain unextracted (ex-012, ex-013, ex-016, ex-021), each with an enumerated blast radius from corpus-wide audits. ex-012 is deferred on a matcher-level same-document degenerate-key hazard that must be fixed and independently audited first.
- **Table layout:** improve structured extraction for multi-tier financial tables (the remaining known limitation above).
- **Provider evaluation:** the OpenAI-compatible provider and `rules`/`llm`/`hybrid` modes are implemented behind `LLMProvider` with a schema/verbatim-evidence gate, bounded retries, response caching, and fingerprint provenance merging. Remaining work is provider-prompt evaluation for multi-tier tables and a live-model held-out evaluation record.

---

## AI Tools Used

In accordance with transparent engineering disclosure, development of this project was assisted by:

- **MiMo (`mimo-v2.5-free`):** Primary agent for initial Gates 0–2 scaffolding, PyMuPDF candidate scoring routines, and core unit test suites.
- **GitHub Copilot:** Code completion and docstring typing assistance throughout development.
- **Gemini 3.8 Flash High:** Architecture review, implementation of Gate 3–5 normalization, candidate matching, epistemic relationship reasoning heuristics, SQLite persistence, FastAPI routes, zero-build UI, baseline audit verification, and repository polish.
- **MiMo (`mimo-v2.6-flash-free`):** Week 3 (Cluster G) — recall-miss audit, gold-completeness revision, macro-indicator extraction family, period-reconciliation reasoning, normalizer/evaluator bug fixes, and all accompanying tests and documentation sync. Week 4 / Recall Cycle 2 (Cluster A+B) — nine-claim source audit, blast-radius clustering, p.22 comparative financial-highlights extraction family, source-verified relationship gold expansion (19→30), and all accompanying tests and documentation sync. Week 5 / Recall Cycle 3 (Director Appointments) — six-claim source audit, five-cause blast-radius clustering, bounded director-appointment extraction family (gold unchanged at 27/30), 18 new regression tests, eval record, and documentation sync. (Week 2 phase attribution not yet recorded here.)

All architectural decisions, epistemic rules, test validations, and factual claims were verified and tested directly in local execution.

---

## Changelog

See [`docs/CHANGELOG.md`](docs/CHANGELOG.md) for the week-by-week experiment history, per-cycle before/after tables, per-cluster details, and preserved historical branches.
