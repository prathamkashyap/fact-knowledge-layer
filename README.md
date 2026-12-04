# Fact Knowledge Layer

> Grounded cross-document fact extraction and epistemic reasoning engine.

Originally developed for the VIT 2026 Engineering Intern assignment, this repository provides a complete, deterministic, and auditable pipeline that parses multi-page PDFs, extracts structured factual assertions with verbatim source evidence, normalizes metrics across sources, and determines whether cross-document fact pairs **corroborate**, **contradict**, **reconcile**, or remain **uncertain**.

---

## At a Glance

- **Evidence-grounded:** Every extracted fact links directly to a document ID, page number, and verbatim source sentence. No hallucinations or ungrounded assertions.
- **Epistemic reasoning:** A numerical difference is not automatically a contradiction. Context—such as reporting scope, estimate vintages, effective dates, and forecast vs. actual status—governs how facts relate.
- **Fully offline by default:** Runs out of the box with zero external API dependencies or costs using deterministic rule-based extraction and dimension diff reasoning.
- **Provider-ready abstraction:** Clean `LLMProvider` abstract interface ready for external model providers without rewriting pipeline logic.
- **Zero-build UI:** Instant single-page Fact Explorer served directly by FastAPI using vanilla HTML, CSS, and modern JavaScript.

[Watch the ≤3-minute video demo](https://drive.google.com/file/d/1YXpP6BZX0QCNputBu7vanfl3royLB2t3/view?usp=sharing)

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

# 3. Verify regression test suite (historical Week 5 baseline: 300 passing; 447 at e46f59d; current verified: 492 passing, Python 3.14)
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

### Optional OpenAI-compatible LLM provider

The default runtime is offline and deterministic. To route `/upload` extraction and fact comparison through an OpenAI-compatible chat-completions endpoint, export:

```bash
export LLM_PROVIDER=openai
export LLM_API_KEY=...                    # never committed or logged
export LLM_MODEL=gpt-4o-mini              # any compatible model id
export LLM_BASE_URL=https://api.openai.com/v1   # optional; defaults to OpenAI
```

Leave `LLM_PROVIDER` unset (or set it to `offline`, `none`, `heuristic`, or `disabled`) to keep the offline heuristic engine. The client requests strict JSON, validates responses with Pydantic, retries transport errors, `429`, `5xx`, and malformed JSON within a bounded backoff budget, and caches successful page extractions by `(page text hash, prompt version, model)` for the process lifetime. The API key is never logged, and a misconfigured provider logs a warning and falls back to offline mode rather than blocking server startup.

The model only *proposes* facts. Before persistence, `extract_facts_from_page` enforces the same evidence gate as the offline path: each fact must be a valid `Fact`, cite the current page (or leave the page unknown), and quote a verbatim substring of that page's raw text; otherwise it is rejected and counted. Normalization, dedupe, and relationship reasoning are unchanged, so enabling a provider cannot bypass grounding. Default tests stay 100% offline via `httpx.MockTransport`; no live API test is required.

#### Extraction modes

`process_document_pipeline` and the extraction helpers accept `extraction_mode`:

| Mode | Behavior |
|---|---|
| `rules` | Deterministic heuristics only; any provider is ignored. Default when no provider is configured. |
| `llm` | Provider extraction only; every proposal passes the schema/cited-page/verbatim-evidence gate. |
| `hybrid` | Runs rules and the provider on each candidate page, normalizes both, and merges by `fact_fingerprint`. Agreement emits one fact with `provenance: rules` + `provenance: llm`; disagreement keeps both grounded facts with distinct provenance so neither is silently dropped. `dedupe_facts` runs after the merge. |

Select a mode with `extraction_mode=` or `LLM_EXTRACTION_MODE=rules|llm|hybrid`. Unset preserves legacy behavior: a provider selects `llm`, otherwise `rules`. Unknown modes, or `llm`/`hybrid` without a provider, fall back to `rules` with a warning. `rules` mode is unchanged from the deterministic baseline. For hybrid confidence, agreement uses the stated `0.99`, LLM-only uses `0.80`, and rules-only keeps the extractor's own confidence; model-reported numbers are clamped but never treated as calibrated.

### Verify execution end to end

Run the smoke check after installing dependencies to verify the documented workflow on your machine:

```bash
python scripts/smoke_check.py
```

It loads the six starter PDFs into a temporary database outside the repository, starts the real FastAPI app on a free local port, checks `/health`, `/`, `/ui`, `/documents`, `/facts`, `/facts/{id}`, `/relationships`, and `/stats`, then uploads one bundled starter PDF through `POST /upload` into a temporary upload directory and confirms it appears in `/documents`. It terminates the server and removes the temporary database and uploads. It requires no API keys, exits non-zero on any failed stage, and leaves evaluation artifacts untouched.

### Reasoning demonstrations (live pipeline)

The starter dataset now produces **CORROBORATES**, **RECONCILABLE** (GDP vintage / scope distinctions), and **UNCERTAIN** (ambiguous reporting period) live from real source material. **CONTRADICTS** is the only outcome not present in the starter run, and it is demonstrated through clearly-labelled synthetic fixtures routed through the full pipeline, not seeded.

Quick verification commands (each uses temporary DB and uploads):

```bash
# All four required cases + live starter results in one suite
python -m pytest tests/test_demo_loader.py tests/test_synthetic_reasoning_cases.py tests/test_unseen_pdf.py -q --tb=short

# Repeatable standalone demonstration (synthetic correlation + contradiction)
python scripts/validate_demonstrations.py

# Repeatable audit: search the real starter corpus for contradictions
python scripts/search_contradictions.py
```

Results observed on the current branch (`492 passed, 7 warnings, Python 3.14`):

- **CORROBORATES** — live starter pair: RBI Annual Report *"GDP at constant prices ... is estimated to have grown by 6.5 per cent in 2024-25"* (p.23) and IMF Article IV *"real GDP grew by 6.5 percent in FY2024/25"* (p.10), `conf=0.96`. Also covered synthetically (2 independent fixtures, 6.5 % FY2024/25).
- **CONTRADICTS** — synthetic pair (same metric/period, 6.5 % vs 7.2 %, `conf=0.85`).
- **RECONCILABLE** — starter-data GDP vintage (RBI/IMF 6.5 % vs Economic Survey 6.4 % First Advance Estimate) and scope/standalone-vs-consolidated pairs.
- **UNCERTAIN** — starter-data ambiguous headline-inflation periods.
- **Unseen-PDF** — `tests/test_unseen_pdf.py` runs a synthetic non-starter PDF through parse → extract → normalize → match → reason → persist → `/documents`, `/facts`, `/facts/{id}`; docs and facts have full evidence.

Every fixture carries `[SYNTHETIC DEMONSTRATION FIXTURE - illustrative, not real-world data]`; it is not presented as real-world financial information, and all current runs exercise the offline deterministic heuristic engine rather than a live external LLM provider.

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
5. **Wrap (30s):** Summarize the four verified deterministic reasoning outcomes, note that the RBI↔IMF corroboration is now live from real source material while the contradiction remains illustrative, and identify general table-to-fact extraction as the next engineering milestone.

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
1. **India Macroeconomy:** Official economic publications covering national accounts and GDP growth:
   - `01-india-economic-survey-2024-25-excerpt.pdf` (Government of India)
   - `02-rbi-annual-report-2024-25-excerpt.pdf` (Reserve Bank of India)
   - `03-imf-india-2025-article-iv-excerpt.pdf` (International Monetary Fund)
2. **Delhivery Corporate Disclosures:** Multi-format disclosures from an Indian logistics company:
   - `01-delhivery-prospectus-2022-excerpt.pdf` (IPO Prospectus)
   - `02-delhivery-annual-report-fy24-excerpt.pdf` (Annual Report FY24)
   - `03-delhivery-q4-fy24-earnings-presentation.pdf` (Quarterly Earnings)

### The Demo Loader (`scripts/load_starter_demo.py`)

To ensure a seamless evaluation experience, `load_starter_demo.py` automates ingestion:
- Locates both dataset directories and discovers all 6 PDFs.
- Resets a dedicated SQLite database at `data/demo.db` by default, or at an explicit `--db PATH` / `FACT_LAYER_DB_PATH` location (leaving the default `data/fact_layer.db` clean).
- Calls the identical `process_document_pipeline` used by the production `/upload` endpoint (no mocked ingestion or hand-seeded facts).
- Outputs live summary counts and exits non-zero if any error occurs.

---

## Example Reasoning Cases

The Fact Explorer UI includes an **Example Reasoning Cases** tab displaying worked cross-document scenarios with transparent status labeling:

```
┌────────────────────────────────────────────────────────────────────────┐
│ Status: VERIFIED LIVE                                                  │
│ Case 3a: Estimate Vintage Reconciliation (Economic Survey vs IMF)      │
├────────────────────────────────────────────────────────────────────────┤
│ Fact A: India real GDP growth | 6.5 per cent | FY2024/25               │
│         Source: 03-imf-india-2025-article-iv-excerpt.pdf (p.10)        │
│         Evidence: "s real GDP grew by 6.5 percent in FY2024/25"        │
│                                                                        │
│ Fact B: India real GDP growth | 6.4 per cent | FY25                    │
│         Source: 01-india-economic-survey-2024-25-excerpt.pdf (p.4)     │
│         Evidence: "real GDP is estimated to grow by 6.4 per cent..."   │
│                                                                        │
│ Result: RECONCILABLE (Confidence: 95%)                                 │
│ Reason: Both figures refer to the same period, but represent different │
│         estimate vintages: standard (6.5%) versus First Advance        │
│         Estimate, estimated (6.4%).                                    │
└────────────────────────────────────────────────────────────────────────┘
```

### Case Status Breakdown

| Case | Scenario | Current Runtime Status | Notes |
|---|---|---|---|
| **Case 3a** | GDP Vintage Reconciliation | `VERIFIED LIVE` | Economic Survey 6.4% (First Advance Estimate) vs. IMF 6.5% reconciled by vintage qualifier. Pulled directly from database. |
| **Case 1** | GDP Growth Corroboration | `REGRESSION SCENARIO` | Covered by unit tests in `test_gate3.py` & `test_gate4.py`. In this clean run, GDP figures differ by vintage (reconciled in Case 3a). |
| **Case 2** | CPI Inflation Investigation | `REGRESSION SCENARIO` | Covered by `test_case_2_cpi_inflation_candidate_investigation` in `test_gate4.py`. The heuristic regex set does not extract CPI tables from the current excerpts. |
| **Case 3b** | Director Temporal Reconciliation | `VERIFIED LIVE` | Resigned p.33 vs. ceased p.40/43 with the same effective date reconcile as RECONCILABLE (temporal progression), not CONTRADICTS — Week 2 Defect B fix. Covered by `tests/test_status_reasoning.py`. |
| **Case 4** | Scope Distinction (Standalone vs Consolidated) | `VERIFIED LIVE` | Reporting basis and fiscal year are captured from the matched sentence; standalone vs. consolidated pair classifies RECONCILABLE by scope — Week 2 Limitation L1 fix. Covered by `tests/test_scope_extraction.py`. |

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

## Testing & Quality Gates

The test suite enforces five progressive quality gates plus end-to-end integration:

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

| Test File | Count | Coverage Focus |
|---|---|---|
| `tests/test_gate1.py` | 20 | PDF text parsing, table detection heuristics, candidate page prioritization scoring. |
| `tests/test_gate2.py` | 46 | Structured fact schema validation, evidence grounding, regex pattern edge cases. |
| `tests/test_gate3.py` | 55 | Entity/predicate canonicalization, unit conversion (crore/million/lakh), period alignment. |
| `tests/test_gate4.py` | 37 | Epistemic relationship classification, confidence scoring, heuristic rule validation. |
| `tests/test_gate5.py` | 12 | FastAPI endpoints, health checks, persistence operations, UI serving. |
| `tests/test_pipeline_integration.py` | 28 | End-to-end multi-document pipeline runs, database round-trips, serialization. |
| `tests/test_demo_loader.py` | 6 | Demo path resolution, starter dataset discovery, clean error handling, e2e smoke load. |
| `tests/test_macro_indicators.py` | 22 | Named Cluster G gold regressions (ex-017..ex-024), negative grammar guards, corpus-wide blast-radius test, period-reconciliation reasoning. |
| `tests/test_comparative_highlights.py` | 16 | Named Cluster A+B gold regressions (ex-009/010/011/025/026/027), negative grammar guards, corpus-wide blast-radius test, relationship pair-label guard. |
| `tests/test_director_appointments.py` | 18 | Named ex-014/ex-015 gold regressions against real source text, dedup fold guards, negative grammar guards, corpus-wide blast-radius test, no-pairs matcher guards. |
| `tests/test_evaluate.py` | 11 | Gold-set integrity (counts, ids, verdicts) and scoring-key semantics. |
| `tests/test_dedup.py` | 7 | Duplicate fact folding and provenance qualifiers (Week 2 Defect A). |
| `tests/test_evidence_validation.py` | 7 | Verbatim evidence grounding against the cited page before persistence. |
| `tests/test_scope_extraction.py` | 7 | Standalone/consolidated scope and fiscal-year capture (Week 2 L1). |
| `tests/test_status_reasoning.py` | 8 | Resigned→ceased temporal progression rule (Week 2 Defect B). |
| `tests/test_llm_provider.py` | 22 | Offline OpenAI-compatible provider (factory, JSON validation, retries/backoff, caching, secret-free logs, comparison) and the pipeline evidence gate. |
| `tests/test_hybrid_extraction.py` | 12 | Rules/llm/hybrid mode resolution, fingerprint-based provenance merging, disagreement retention, gate rejection, safe skips, and end-to-end SQLite persistence. |
| `tests/test_table_regression.py` | — | Multi-column table layout regression fixtures. |

---

## Design Decisions and Trade-offs

- **SQLite over Graph/Vector DBs:** The problem domain requires relational joins between facts, evidence, and comparisons. SQLite provides zero-configuration, thread-safe, ACID-compliant persistence without requiring background daemon processes or external infrastructure.
- **Deterministic Candidate Prioritization:** Running complete PDF text through language models is computationally expensive and slow. The pipeline scores pages by financial keyword density, table occurrences, and numerical frequency, focusing extraction on the top candidate pages.
- **Verbatim Evidence Linking:** Every fact retains an exact sentence slice from the source text. This provides human auditability and prevents ungrounded hallucinations.
- **Provider Abstraction with Offline Fallback:** An abstract `LLMProvider` interface decouples the core logic from specific model providers. The application defaults to deterministic offline heuristics so it can be evaluated reliably without API keys.
- **Single-File Zero-Build UI:** Keeping the frontend in vanilla HTML/CSS/JavaScript within the repository avoids Node.js dependencies, build steps, or bundle tooling.

---

## Known Limitations and Defects

In the spirit of complete engineering honesty, the following known gaps are documented:

1. **Table Layout Detachment:**
   Complex financial tables with multi-tier column headers can detach from numerical cells during raw PyMuPDF text extraction. (Note: a Week 3 audit confirmed 0 of the 13 tracked recall misses were caused by page selection or table layout — all 13 were sentence-pattern gaps — so table work is recall-neutral for the current harness, but the UI/extraction limitation itself remains.)
2. **Extraction Recall:**
   The offline extractor is precision-first: of 27 hand-verified gold claims in `docs/evaluation/extraction_gold.json`, the clean run matches 23 — the remaining 4 are deliberate recall misses tracked by the evaluation harness rather than pattern-guessed: textual effective-date extraction (ex-012), associated-status extraction (ex-013), GDP full-form/footnote extraction (ex-016), and EBITDA abbreviated-currency extraction (ex-021). (Director-appointment extraction ex-014/015 was closed in Week 5 / Recall Cycle 3.)

### Fixed in Week 2 (for the record)

- **Defect A — Duplicate Fact Extraction:** duplicate occurrences of the same claim (e.g. the same director cessation on pp. 40 and 43) are now grouped under one canonical fact by `dedupe_facts()`; suppressed occurrences are retained as `duplicate-evidence` page references. Covered by `tests/test_dedup.py`.
- **Defect B — Resigned vs. Ceased Classification:** same-date `resigned` → `ceased` board-status progressions now classify RECONCILABLE via a bounded status-progression rule instead of falling through to CONTRADICTS. Covered by `tests/test_status_reasoning.py`.
- **Limitation L1 — Standalone/Consolidated Scope:** the broad revenue pattern now recovers `on standalone/consolidated basis` and `FYxx` from the matched sentence, so the scope pair classifies RECONCILABLE instead of UNCERTAIN. Covered by `tests/test_scope_extraction.py`.
- **Evidence Validation:** every fact's evidence string is verified verbatim (whitespace-insensitive) against the raw text of its cited page before persistence; ungrounded facts are rejected and counted. Covered by `tests/test_evidence_validation.py`.

---

## Evaluation & Baseline

A formal baseline audit was established before polish work commenced. Full artifacts are archived in `docs/validation/`:
- [`docs/validation/BASELINE.md`](docs/validation/BASELINE.md): Detailed audit log, module inventory, grep records, and defect analyses.
- [`docs/validation/baseline_facts.json`](docs/validation/baseline_facts.json): The 13 grounded facts extracted from the 6 starter PDFs (Week 1 archive, pre-dedup).
- [`docs/validation/baseline_relationships.json`](docs/validation/baseline_relationships.json): The 9 relationships produced by the offline reasoning engine (Week 1 archive, duplicate-inflated).
- [`docs/validation/baseline_metrics.json`](docs/validation/baseline_metrics.json): Processing latencies and candidate page rates.

Week 2 added a quantitative harness with hand-verified gold sets:
- [`scripts/evaluate.py`](scripts/evaluate.py): fresh-run evaluation over the 6-PDF corpus; writes a diffable snapshot to `docs/evaluation/results.json` (latest run + bounded history of labeled runs).
- [`docs/evaluation/extraction_gold.json`](docs/evaluation/extraction_gold.json): 27 hand-verified gold claims (8 current-pipeline + 16 deliberate recall misses + 3 audit-induced truths from the Week 4 blast-radius scan; `gold_version: week4-phase2`).
- [`docs/evaluation/relationship_gold.json`](docs/evaluation/relationship_gold.json): 30 source-verified pair expectations (24 label-expectation + 6 must-stay-absent; `gold_version: week4-phase2`).

**Baseline relationship composition (Week 1 archive, 9 rows):** of the 9 baseline relationship rows, all 3 `CONTRADICTS` were artifacts (Defect B, **0 genuine**); 4 `CORROBORATES` rows were same-document duplicate-extraction artifacts (Defect A); the GDP estimate-vintage `RECONCILABLE` was the genuine correct classification; and the revenue `UNCERTAIN` (missing scope context) became `RECONCILABLE` after Week 2 scope/context capture.

**Gold-set scope note:** the relationship gold set contains 30 source-verifiable expectations for the current corpus; expanding it further requires additional cross-document source material rather than synthetic cases — padding with unverifiable entries would weaken the evaluation. Methodology rule (Weeks 3–4): pair labels are assigned only after source-verifying each pair against the PDFs; copying the reasoner's own output into the gold set is explicitly banned, and a numerical match across two different series (e.g. headline vs. core inflation) must never be lazily labeled CORROBORATES.

### Week 3 Cluster G (gold_version week3-phase0)

A corpus-wide audit of the **original 13** `recall_miss` claims found **0 candidate-page misses, 0 table-layout misses, and 13/13 sentence-pattern gaps**, clustered by cause (macro indicators, comparative periods, loss wording, textual as-of, associated status, appointments, GDP acronym, KPI units). The Week 3 gold-completeness revision then added 3 more source-verified claims, so the gold set now carries **16** `recall_miss` items — Cluster G closes 7 of them and 9 remain tracked. Phase 0/1 closed the macro-indicator cluster:

- **Gold completeness first:** a blast-radius scan of all candidate pages found 3 additional source-verified claims beyond the original four (RBI annual `4.6 per cent in 2024-25`, RBI March 2025 `3.3 per cent`, IMF FY2026/27 projection `4 per cent`), and corrected ex-020's inferred period to the source wording (`September`). The induced matcher pairs were enumerated and source-verified (rel-010..rel-019: 6 RECONCILABLE, 4 UNCERTAIN) *before* any code changed. The `week2-frozen` results snapshot was left untouched.
- **Closed extraction map:** a four-indicator, one-grammar family (`private consumption growth`, `headline inflation`, `core inflation`, `unemployment` with an `(at|to) <number> percent` anchor) extracts exactly those 7 claims and nothing else — guarded by named per-claim regressions, negative-grammar guards, and a corpus-wide blast-radius test asserting the exact claim set.
- **Reasoner rule 8b (period reconciliation):** numeric same-metric pairs whose *both-known* reporting periods differ classify RECONCILABLE with the period difference stated (e.g. September 2025 vs. the 2024-25 annual average). Same-period differences still reach the contradiction rule; forecast pairs still reconcile via the existing forecast rule.
- **Two latent bugs found by the new pairs and fixed:** `normalize_period` collapsed `September 2025` and `March 2025` to the same bare-year key `2025` (which made two different months read as the same period); and the evaluator's claim-key stringifier keyed DB-row `str(4.0)` differently from gold `"4"`. Both had named regression tests added.

### Week 4 / Recall Cycle 2 — Cluster A+B (gold_version week4-phase2)

> **Iteration naming:** the branch is `improve/fkl-week3-recall-next` (it began as the next step after Week 3), but the work itself is **Week 4 / Recall Cycle 2 — Comparative Financial Highlights**. Gold versions (`week4-phase2`) and evaluation labels (`week4-p22-highlights`) follow the Week 4 naming; treat "Week 4" and "Recall Cycle 2" as synonyms going forward.

A source-verification audit of the **9 remaining `recall_miss` claims** (ex-009/010/011/012/013/014/015/016/021) confirmed all 9 are true claims against their PDFs, and a corpus-wide blast-radius scan clustered their causes. The selected, best-bounded cluster — **Cluster A+B, the p.22 comparative financial-highlights sentence family** — closed 3 of them:

- **Gold completeness first:** ex-011's scope was corrected from `null` to `consolidated` (source-proven by bullet pairing and the audited p.22 table column), and the blast-radius scan surfaced 3 additional source-verified truth claims induced by the same comparative anchors (ex-025: loss 1,679.68 FY24 standalone; ex-026: loss 8,123.02 FY23 standalone; ex-027: loss 10,077.79 FY23 consolidated) — added as `source: audit_addition` **before** any code changed so the fix would score true claims as TP, not FP.
- **New relationship expectations locked before implementation:** the expanded revenue group and the new loss group generate **11 new pairs (rel-020..rel-030), broken down as 7 RECONCILABLE by scope difference (rule 6) and 4 RECONCILABLE by reporting-period difference (rule 8b)** — each label derived by rule path, then independently source-verified against the single audited p.22 table/bullets; none copied from reasoner output.
- **Implementation without architectural change:** two comparative anchors in pipeline section 2d emit the FY23 revenue tails and the FY24/FY23 loss claims (loss scope inherited from the nearest preceding standalone/consolidated basis clause). No matcher, reasoner, or normalizer changes were required — rules 6 and 8b already existed.
- **Bounded blast radius:** a corpus-wide test asserts the family adds *exactly* the 6 intended annual-report facts; negative grammar guards prove the p.36 "from ₹…" phrasing, "per cent" macro wording, the prospectus, and the Q4 presentation must not fire.
- **Deferred matcher hazard (textual effective-date extraction, ex-012):** blast-radius analysis showed a naive textual `as_of` extractor would produce a degenerate relationship key colliding with an existing must-stay-absent expectation (`rel-003`) — a matcher-level semantics problem, not an extraction problem. The cluster is deliberately deferred until the matcher skips same-document identical relationship keys; this is the gold-first process catching a hazard *before* code, not after.

The five remaining deferred clusters are tracked by descriptive name rather than letter: **textual effective-date extraction** (ex-012, deferred on the matcher hazard above), **associated-status extraction** (ex-013), **director-appointment extraction** (ex-014/015, blast radius also induces 3 further source-verified gold claims), **GDP full-form/footnote extraction** (ex-016, blast radius dedupe-safe with 2 induced pairs), and **EBITDA abbreviated-currency extraction** (ex-021, blast radius exactly 1 hit).

> **Historical vs. current state:** the paragraph above is the Week 4 record and is preserved as it was true at that point. Week 5 closed the director-appointment cluster, so the *current* state is **four remaining misses** — see the Week 5 section below and the current-state sections (Known Limitations, Future Work).

### Week 5 / Recall Cycle 3 — Director Appointment Extraction (gold unchanged: week4-phase2)

> **Iteration naming:** the branch is `improve/fkl-week5-recall-next`; the work itself is **Week 5 / Recall Cycle 3 — Director Appointment Extraction**. The evaluation label is `week5-director-appointments`. Gold sets were not touched (`extraction_gold.json` stays at 27, `relationship_gold.json` stays at 30, `gold_version: week4-phase2`) because the selected cluster's entire blast radius was already golded.

An audit of the **6 remaining `recall_miss` claims** (ex-012/013/014/015/016/021) re-verified each against its source PDF and confirmed all gold metadata was already correct, then ran corpus-wide blast-radius scans across all five candidate causes. The selected cluster — **director-appointment extraction (ex-014/ex-015)** — is a bounded two-claim sentence family with exactly 4 corpus hits (annual report p.33 ×2, p.40 ×2) folding to 2 canonical facts, no induced relationship pairs, and no gold expansion:

- **Implementation without architectural change:** a self-contained section 4b in the heuristic pipeline extracts `was appointed as Non-Executive Independent Director [for a period of N years] with effect from <Month DD, YYYY>` sentences as `board status` facts with `as_of` dates and optional term qualifiers. The emitted value conforms to the existing gold definition (`appointed as Non-Executive Independent Director`) — when the first eval run exposed a value-prefix mismatch, the extractor was changed to match gold, not the reverse.
- **Bounded blast radius:** the role slot plus date slot anchors exclude officer appointments, committee memberships (including one for the same director on p.44), Monitoring-Agency engagements, remuneration revisions, and plain Non-Executive Director appointments. A corpus-wide test asserts exactly the 4 source sentences; 9 negative grammar guards cover each rejected shape.
- **Dedup fold:** the p.40 "5 year term" repeats fold into the p.33 canonical fact (fingerprint excludes qualifiers); the canonical claim carries no term qualifier and records `duplicate-evidence: p.40`.
- **No relationship movement:** the two claims are singleton subjects under the matcher's subject-scoped grouping, so the pair set is untouched — relationship gold stays at 30 (24 label + 6 absent) and relationship rows stay at 24.
- **Deferred matcher hazard unchanged (ex-012):** the same-document degenerate-key issue identified in Week 4 is deliberately not addressed in this cycle; it belongs to a future matcher-focused cluster that must be independently audited first.

### Before / After (Week 5 / Recall Cycle 3 — Director Appointments)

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
| Tests | 282 | **300** (historical Week 5 baseline); 444 (audit at 5f6d2ef); 447 (execution-readiness at e46f59d); 452 (upload-hardening at da46edb); 454 (upload-hardening merged onto main); 456 (contradiction-search); **458 current** (RBI-IMF corroboration, Python 3.14)
| Remaining recall misses | 6 | **4** (ex-012, ex-013, ex-016, ex-021) |

### Before / After (Week 2)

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

### Before / After (Week 3 Cluster G)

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

### Before / After (Week 4 / Recall Cycle 2 — Cluster A+B)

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

### Clean Ingest Summary

| Metric | Week 1 Baseline | Post-Week 2 | Post-Week 3 (Cluster G) | Post-Week 4 (Cluster A+B) | Post-Week 5 (Director Appointments) |
|---|---|---|---|---|---|
| Ingested Documents | **6** | **6** | **6** | **6** | **6** |
| Pages Parsed | **511** | **511** | **511** | **511** | **511** |
| Extracted Facts | 13 (incl. 5 duplicates) | **8** (deduplicated) | **15** (deduplicated) | **21** (deduplicated) | **23** (deduplicated) |
| Relationships | 9 (duplicate-inflated) | **3** (all RECONCILABLE, 0 CONTRADICTS, 0 UNCERTAIN) | **13** (9 RECONCILABLE + 4 UNCERTAIN, 0 CONTRADICTS) | **24** (20 RECONCILABLE + 4 UNCERTAIN, 0 CONTRADICTS) | **24** (20 RECONCILABLE + 4 UNCERTAIN, 0 CONTRADICTS) |
| Total Ingestion Time | ~29 s | ~29 s (eval wall time ~36–55 s includes gold matching) | ~29 s (eval wall time ~36–55 s includes gold matching) | ~29 s (eval wall time ~29–55 s includes gold matching) | ~29 s (eval wall time ~29 s includes gold matching) |

*(Note: Earlier runbook documentation reflected an earlier spike using permissive, ungrounded heuristics. The current precision-focused offline pipeline yields 23 verified facts and 24 grounded relationships at precision 1.0000; the Week 1 archive of 13/9 remains in `docs/validation/` for provenance.)*

---

## Future Work

- **Extraction Recall:** 4 hand-verified gold claims in `docs/evaluation/extraction_gold.json` (`recall_miss`) remain unextracted after Week 5 / Recall Cycle 3, each with a fully enumerated blast radius from the corpus-wide audits: textual effective-date extraction (ex-012 — **deferred**: its induced relationship key collides with a must-stay-absent expectation, so the matcher's same-document degenerate-key semantics must be fixed first — this belongs to a future matcher-focused cluster that must be independently audited before implementation), associated-status extraction (ex-013), GDP full-form/footnote extraction (ex-016 — blast radius dedupe-safe, induces 2 source-verified pairs), and EBITDA abbreviated-currency extraction (ex-021 — blast radius exactly 1 hit). (Director-appointment extraction ex-014/015 was closed in Week 5 with 2 claims extracted at precision 1.0000.) Raise recall against the harness without regressing precision from 1.0000 — each cluster ships with source-verified gold first, a named regression, and a complete passing eval, per the Cluster G / Cluster A+B / Director Appointments methodology.
- **Table Layout Detachment:** improve structured extraction for multi-tier financial tables (remaining known limitation above).
- **Provider-enabled table extraction:** The OpenAI-compatible provider and `rules`/`llm`/`hybrid` extraction modes are implemented behind `LLMProvider`, with a schema/verbatim-evidence gate, bounded retries, response caching, and fingerprint-based provenance merging (see *Optional OpenAI-compatible LLM provider*). Remaining work is provider-prompt evaluation for multi-tier financial tables and a live-model evaluation record, not the plumbing.

---

## AI Tools Used

In accordance with transparent engineering disclosure, development of this project was assisted by:

- **MiMo (`mimo-v2.5-free`):** Primary agent for initial Gates 0–2 scaffolding, PyMuPDF candidate scoring routines, and core unit test suites.
- **GitHub Copilot:** Code completion and docstring typing assistance throughout development.
- **Gemini 3.8 Flash High:** Architecture review, implementation of Gate 3–5 normalization, candidate matching, epistemic relationship reasoning heuristics, SQLite persistence, FastAPI routes, zero-build UI, baseline audit verification, and repository polish.
- **MiMo (`mimo-v2.6-flash-free`):** Week 3 (Cluster G) — recall-miss audit, gold-completeness revision, macro-indicator extraction family, period-reconciliation reasoning, normalizer/evaluator bug fixes, and all accompanying tests and documentation sync. Week 4 / Recall Cycle 2 (Cluster A+B) — nine-claim source audit, blast-radius clustering, p.22 comparative financial-highlights extraction family, source-verified relationship gold expansion (19→30), and all accompanying tests and documentation sync. Week 5 / Recall Cycle 3 (Director Appointments) — six-claim source audit, five-cause blast-radius clustering, bounded director-appointment extraction family (gold unchanged at 27/30), 18 new regression tests, eval record, and documentation sync. (Week 2 phase attribution not yet recorded here.)

All architectural decisions, epistemic rules, test validations, and factual claims were verified and tested directly in local execution.
