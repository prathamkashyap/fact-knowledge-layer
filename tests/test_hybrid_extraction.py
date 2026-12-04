"""Offline tests for rules / llm / hybrid extraction modes.

All provider interaction is fixture-based (``MockProvider`` or
``httpx.MockTransport``). No network calls, no API keys.
"""

import json
from pathlib import Path

import httpx

from app.database import Database
from app.models import Evidence, Fact
from app.normalizer import dedupe_facts, fact_fingerprint
from app.pdf_parser import PageObject, ScoreBreakdown, parse_pdf_document
from app.pipeline import (
    AGREEMENT_CONFIDENCE,
    LLM_ONLY_CONFIDENCE,
    PROVENANCE_LLM,
    PROVENANCE_RULE,
    extract_facts_from_page,
    extract_heuristic_facts_from_page,
    merge_extraction_sources,
    process_document_pipeline,
    resolve_extraction_mode,
)
from app.providers import MockProvider, OpenAICompatibleProvider

REPO_ROOT = Path(__file__).resolve().parent.parent
STARTER_AR = REPO_ROOT / "starter-datasets" / "delhivery" / "02-delhivery-annual-report-fy24-excerpt.pdf"

GDP_TEXT = "GDP at constant prices is estimated to have grown by 6.5 per cent in 2024-25."
GDP_EVIDENCE = "GDP at constant prices is estimated to have grown by 6.5 per cent in 2024-25"
INDUSTRIAL_TEXT = "Industrial output expanded 7.2 percent in 2024-25."


def _page(text=GDP_TEXT, page_number=1, filename="report.pdf"):
    return PageObject(
        document_id="doc1",
        filename=filename,
        page_number=page_number,
        raw_text=text,
        text_length=len(text),
        blocks_count=1,
        has_tables=False,
        score_breakdown=ScoreBreakdown(total_score=10.0, is_candidate=True),
    )


def _llm_fact_from(rule_fact, *, subject=None, predicate=None, value=None, evidence_text=None):
    return Fact(
        subject=subject or rule_fact.subject,
        predicate=predicate or rule_fact.predicate,
        value=rule_fact.value if value is None else value,
        unit=rule_fact.unit,
        period=rule_fact.period,
        scope=rule_fact.scope,
        qualifiers=list(rule_fact.qualifiers),
        evidence=Evidence(
            document_id=rule_fact.evidence.document_id,
            page_number=0,
            text=evidence_text or rule_fact.evidence.text,
            document_name=rule_fact.evidence.document_name,
        ),
    )


def _rule_fact(text=GDP_TEXT):
    facts = extract_heuristic_facts_from_page(_page(text))
    assert facts, "fixture text must be extractable by the deterministic rules"
    return facts[0]


# ---------------------------------------------------------------------------
# Mode resolution
# ---------------------------------------------------------------------------


def test_rules_is_default_without_provider(monkeypatch):
    monkeypatch.delenv("LLM_EXTRACTION_MODE", raising=False)
    assert resolve_extraction_mode(None, None) == "rules"


def test_legacy_default_uses_provider_when_supplied(monkeypatch):
    monkeypatch.delenv("LLM_EXTRACTION_MODE", raising=False)
    provider = MockProvider(facts=[])
    assert resolve_extraction_mode(None, provider) == "llm"


def test_env_mode_is_honored_and_falls_back_safely(monkeypatch):
    provider = MockProvider(facts=[])
    monkeypatch.setenv("LLM_EXTRACTION_MODE", "hybrid")
    assert resolve_extraction_mode(None, provider) == "hybrid"
    assert resolve_extraction_mode(None, None) == "rules"
    monkeypatch.setenv("LLM_EXTRACTION_MODE", "bogus-mode")
    assert resolve_extraction_mode(None, provider) == "rules"


# ---------------------------------------------------------------------------
# rules mode — unchanged deterministic behavior
# ---------------------------------------------------------------------------


def test_rules_mode_ignores_provider_and_matches_heuristic():
    page = _page()
    expected = extract_heuristic_facts_from_page(page)
    provider = MockProvider(facts=[
        Fact(subject="India", predicate="industrial output", value=7.2,
             unit="percent", period="2024-25",
             evidence=Evidence(document_id="", page_number=0, text=INDUSTRIAL_TEXT))
    ])

    facts = extract_facts_from_page(provider, page, extraction_mode="rules")
    assert [f.model_dump(exclude={"id"}) for f in facts] == [
        f.model_dump(exclude={"id"}) for f in expected
    ]
    assert provider.extract_call_count == 0


# ---------------------------------------------------------------------------
# hybrid mode — agreement / disagreement / gate
# ---------------------------------------------------------------------------


def test_hybrid_merges_agreeing_facts_with_combined_provenance():
    page = _page()
    rule = _rule_fact()
    provider = MockProvider(facts=[_llm_fact_from(rule)])

    facts = extract_facts_from_page(provider, page, extraction_mode="hybrid")
    assert len(facts) == 1
    merged = facts[0]
    assert PROVENANCE_RULE in merged.qualifiers
    assert PROVENANCE_LLM in merged.qualifiers
    assert merged.confidence == AGREEMENT_CONFIDENCE
    assert merged.normalized_value == 6.5
    assert merged.evidence.document_name == page.filename
    # The merge itself must not leave duplicate persistence candidates.
    assert len(dedupe_facts(facts)) == 1


def test_hybrid_keeps_distinct_grounded_facts_with_source_provenance():
    text = f"{GDP_TEXT} {INDUSTRIAL_TEXT}"
    page = _page(text)
    rule = _rule_fact(text)
    llm = Fact(
        subject="India",
        predicate="industrial output",
        value=7.2,
        unit="percent",
        period="2024-25",
        evidence=Evidence(document_id="", page_number=0, text=INDUSTRIAL_TEXT),
    )
    provider = MockProvider(facts=[llm])

    facts = extract_facts_from_page(provider, page, extraction_mode="hybrid")
    assert len(facts) == 2
    by_subject = {f.subject: f for f in facts}
    rules_fact = by_subject["India real GDP growth"]
    llm_fact = by_subject["India"]
    assert PROVENANCE_RULE in rules_fact.qualifiers
    assert PROVENANCE_LLM not in rules_fact.qualifiers
    assert PROVENANCE_LLM in llm_fact.qualifiers
    assert PROVENANCE_RULE not in llm_fact.qualifiers
    assert llm_fact.confidence == LLM_ONLY_CONFIDENCE
    assert fact_fingerprint(rules_fact) != fact_fingerprint(llm_fact)


def test_hybrid_gate_rejects_ungrounded_llm_proposal():
    page = _page()
    ungrounded = Fact(
        subject="India",
        predicate="unemployment rate",
        value=3.1,
        unit="per cent",
        period="2024-25",
        evidence=Evidence(document_id="", page_number=0,
                          text="Unemployment collapsed to 3.1 percent."),
    )
    provider = MockProvider(facts=[ungrounded])

    facts = extract_facts_from_page(provider, page, extraction_mode="hybrid")
    assert len(facts) == 1
    assert facts[0].subject == "India real GDP growth"
    assert PROVENANCE_RULE in facts[0].qualifiers
    assert PROVENANCE_LLM not in facts[0].qualifiers


def test_merge_extraction_sources_folds_duplicate_rule_hits():
    page = _page()
    rule = _rule_fact()
    # Same deterministic hit twice (repeated sentence) + one agreeing LLM fact.
    canonical = rule.model_copy(update={"id": "r1"})
    duplicate = rule.model_copy(update={"id": "r2"})
    llm = _llm_fact_from(rule).model_copy(update={"id": "l1"})
    merged = merge_extraction_sources([canonical, duplicate], [llm])
    assert len(merged) == 2  # canonical + duplicate rule hit, LLM folded in
    assert len(dedupe_facts(merged)) == 1


# ---------------------------------------------------------------------------
# llm mode — provider only, gate, safe skip
# ---------------------------------------------------------------------------


def test_llm_mode_returns_provider_only_facts():
    page = _page(INDUSTRIAL_TEXT)
    llm = Fact(
        subject="India",
        predicate="industrial output",
        value=7.2,
        unit="percent",
        period="2024-25",
        evidence=Evidence(document_id="", page_number=0, text=INDUSTRIAL_TEXT),
    )
    provider = MockProvider(facts=[llm])

    facts = extract_facts_from_page(provider, page, extraction_mode="llm")
    assert len(facts) == 1
    assert facts[0].predicate == "industrial output"
    assert all(f.subject != "India real GDP growth" for f in facts)


def test_llm_mode_empty_response_does_not_fall_back_to_rules():
    provider = MockProvider(facts=[])
    assert extract_facts_from_page(provider, _page(), extraction_mode="llm") == []


def test_llm_mode_malformed_response_skips_safely():
    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": "not json"}}]})

    provider = OpenAICompatibleProvider(
        api_key="test-key",
        model="test-model",
        base_url="https://llm.example.test/v1",
        max_retries=0,
        backoff_base=0.0,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert extract_facts_from_page(provider, _page(), extraction_mode="llm") == []


# ---------------------------------------------------------------------------
# End-to-end hybrid persistence
# ---------------------------------------------------------------------------


def test_hybrid_pipeline_persists_one_merged_fact():
    doc = parse_pdf_document(str(STARTER_AR))
    rule = None
    for page in doc.pages:
        if not page.score_breakdown.is_candidate:
            continue
        facts = extract_heuristic_facts_from_page(page)
        if facts:
            rule = facts[0]
            break
    assert rule is not None, "starter PDF must yield at least one deterministic fact"

    provider = MockProvider(facts=[_llm_fact_from(rule)])
    db = Database(":memory:")
    try:
        result = process_document_pipeline(
            pdf_path=str(STARTER_AR),
            provider=provider,
            db=db,
            reasoning_mode="heuristic",
            extraction_mode="hybrid",
        )
        assert result["extraction_mode"] == "hybrid"
        assert result["evidence_rejected_count"] == 0

        persisted = db.get_facts(limit=500)
        merged = [
            f for f in persisted
            if f.evidence.text == rule.evidence.text
            and PROVENANCE_RULE in f.qualifiers
            and PROVENANCE_LLM in f.qualifiers
        ]
        assert merged, "the agreeing fact must be persisted with combined provenance"
        assert len(merged) == 1
        same_fingerprint = [
            f for f in persisted if fact_fingerprint(f) == fact_fingerprint(merged[0])
        ]
        assert len(same_fingerprint) == 1, "agreement must not persist duplicate rows"
        assert merged[0].confidence == AGREEMENT_CONFIDENCE
        assert merged[0].evidence.document_name == doc.filename
    finally:
        db.conn.close()
