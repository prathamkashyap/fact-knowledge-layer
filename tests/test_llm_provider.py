"""Offline tests for the OpenAI-compatible LLM provider and its pipeline gate.

No network access: every HTTP call goes through ``httpx.MockTransport``.
The API key is a dummy value; tests assert it never reaches logs.
"""

import json
import logging

import httpx
import pytest

from app.models import Evidence, Fact
from app.pdf_parser import PageObject, ScoreBreakdown
from app.pipeline import extract_facts_from_page
from app.providers import (
    OpenAICompatibleProvider,
    PROMPT_VERSION,
    ProviderConfigurationError,
    get_provider_from_env,
)

API_KEY = "sk-test-secret-do-not-log"


def _chat_body(content, prompt_tokens=10, completion_tokens=5):
    return {
        "choices": [{"message": {"content": content}}],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
        },
    }


def _extraction_json(**overrides):
    fact = {
        "subject": "India",
        "predicate": "real GDP growth",
        "value": 6.5,
        "unit": "per cent",
        "period": "2024-25",
        "scope": None,
        "qualifiers": [],
        "evidence_text": "GDP grew by 6.5 per cent",
        "page_number": None,
        "confidence": 0.9,
    }
    fact.update(overrides)
    return json.dumps({"facts": [fact]})


def _make_provider(handler, *, model="test-model", max_retries=1):
    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport)
    return OpenAICompatibleProvider(
        api_key=API_KEY,
        model=model,
        base_url="https://llm.example.test/v1",
        max_retries=max_retries,
        backoff_base=0.0,
        client=client,
    )


def _page(raw_text="GDP grew by 6.5 per cent", page_number=1):
    return PageObject(
        document_id="doc1",
        filename="report.pdf",
        page_number=page_number,
        raw_text=raw_text,
        text_length=len(raw_text),
        blocks_count=1,
        has_tables=False,
        score_breakdown=ScoreBreakdown(total_score=10.0, is_candidate=True),
    )


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


def test_factory_returns_none_when_unconfigured():
    assert get_provider_from_env({}) is None
    assert get_provider_from_env({"LLM_PROVIDER": "  "}) is None
    assert get_provider_from_env({"LLM_PROVIDER": "offline"}) is None
    assert get_provider_from_env({"LLM_PROVIDER": "heuristic"}) is None


def test_factory_builds_openai_provider():
    provider = get_provider_from_env({
        "LLM_PROVIDER": "openai",
        "LLM_API_KEY": API_KEY,
        "LLM_MODEL": "gpt-test",
        "LLM_BASE_URL": "https://compatible.example.test/v1/",
    })
    assert isinstance(provider, OpenAICompatibleProvider)
    assert provider.model == "gpt-test"
    assert provider.base_url == "https://compatible.example.test/v1"
    provider.close()


def test_factory_rejects_provider_without_credentials():
    with pytest.raises(ProviderConfigurationError):
        get_provider_from_env({"LLM_PROVIDER": "openai", "LLM_MODEL": "gpt-test"})
    with pytest.raises(ProviderConfigurationError):
        get_provider_from_env({"LLM_PROVIDER": "openai", "LLM_API_KEY": API_KEY})


def test_factory_rejects_unknown_provider():
    with pytest.raises(ProviderConfigurationError):
        get_provider_from_env({"LLM_PROVIDER": "mystery-llm"})


# ---------------------------------------------------------------------------
# Extraction + caching
# ---------------------------------------------------------------------------


def test_extract_facts_returns_grounded_fact_and_caches():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(200, json=_chat_body(_extraction_json()))

    provider = _make_provider(handler)
    page_text = "GDP grew by 6.5 per cent in 2024-25."

    facts = provider.extract_facts(text=page_text, page_context="report.pdf p.1")
    assert len(facts) == 1
    fact = facts[0]
    assert fact.subject == "India"
    assert fact.value == 6.5
    assert fact.evidence.text == "GDP grew by 6.5 per cent"
    assert fact.evidence.page_number == 0
    assert provider.stats.calls == 1
    assert provider.stats.prompt_tokens == 10
    assert provider.stats.completion_tokens == 5

    again = provider.extract_facts(text=page_text, page_context="report.pdf p.1")
    assert len(again) == 1
    assert calls["n"] == 1
    assert provider.stats.cache_hits == 1


def test_cache_key_includes_page_text_and_model():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(200, json=_chat_body(_extraction_json()))

    provider = _make_provider(handler)
    provider.extract_facts(text="page A", page_context="ctx")
    provider.extract_facts(text="page B", page_context="ctx")
    assert calls["n"] == 2
    assert provider.stats.cache_hits == 0
    assert PROMPT_VERSION


def test_extract_facts_skips_schema_invalid_items_but_keeps_valid():
    def handler(request):
        payload = json.loads(request.content)
        assert payload["response_format"] == {"type": "json_object"}
        return httpx.Response(200, json=_chat_body(json.dumps({"facts": [
            {"subject": "India", "predicate": "growth", "value": 6.5,
             "evidence_text": "GDP grew by 6.5 per cent"},
            {"subject": "", "predicate": "growth", "value": 1.0,
             "evidence_text": "bad"},
        ]})))

    provider = _make_provider(handler)
    facts = provider.extract_facts(text="GDP grew by 6.5 per cent", page_context="c")
    assert len(facts) == 1


def test_extract_facts_missing_facts_list_is_safe_skip():
    def handler(request):
        return httpx.Response(200, json=_chat_body(json.dumps({"result": "nope"})))

    provider = _make_provider(handler)
    assert provider.extract_facts(text="t", page_context="c") == []


# ---------------------------------------------------------------------------
# Retry / resilient failure paths
# ---------------------------------------------------------------------------


def test_malformed_model_json_retries_then_skips():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(200, json=_chat_body("this is not json"))

    provider = _make_provider(handler, max_retries=1)
    assert provider.extract_facts(text="t", page_context="c") == []
    assert calls["n"] == 2
    assert provider.stats.calls == 2


def test_http_429_retries_then_succeeds():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={})
        return httpx.Response(200, json=_chat_body(_extraction_json()))

    provider = _make_provider(handler, max_retries=2)
    facts = provider.extract_facts(text="GDP grew by 6.5 per cent", page_context="c")
    assert len(facts) == 1
    assert calls["n"] == 2


def test_http_500_exhausts_retries_and_skips_without_raising():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(500, json={"error": "boom"})

    provider = _make_provider(handler, max_retries=1)
    assert provider.extract_facts(text="t", page_context="c") == []
    assert calls["n"] == 2


def test_http_400_retries_once_without_response_format():
    seen = []

    def handler(request):
        payload = json.loads(request.content)
        seen.append("response_format" in payload)
        if "response_format" in payload:
            return httpx.Response(400, json={"error": "unsupported"})
        return httpx.Response(200, json=_chat_body(_extraction_json()))

    provider = _make_provider(handler, max_retries=2)
    facts = provider.extract_facts(text="GDP grew by 6.5 per cent", page_context="c")
    assert len(facts) == 1
    assert seen == [True, False]


def test_api_key_never_appears_in_logs(caplog):
    caplog.set_level(logging.DEBUG)

    def handler(request):
        assert request.headers["Authorization"] == f"Bearer {API_KEY}"
        return httpx.Response(200, json=_chat_body(_extraction_json()))

    provider = _make_provider(handler)
    provider.extract_facts(text="GDP grew by 6.5 per cent", page_context="c")
    assert API_KEY not in caplog.text


# ---------------------------------------------------------------------------
# Pipeline evidence gate
# ---------------------------------------------------------------------------


def _fact(evidence_text, page_number=0):
    return Fact(
        subject="India",
        predicate="real GDP growth",
        value=6.5,
        unit="per cent",
        evidence=Evidence(document_id="", page_number=page_number, text=evidence_text),
    )


class _StaticProvider:
    def __init__(self, facts):
        self._facts = facts

    def extract_facts(self, text, page_context):
        return list(self._facts)

    def compare_facts(self, fact_a, fact_b):  # pragma: no cover - interface only
        raise NotImplementedError


def test_gate_accepts_verbatim_evidence_and_attaches_metadata():
    provider = _StaticProvider([_fact("GDP grew by 6.5 per cent")])
    facts = extract_facts_from_page(provider, _page())
    assert len(facts) == 1
    assert facts[0].evidence.document_id == "doc1"
    assert facts[0].evidence.page_number == 1
    assert facts[0].evidence.document_name == "report.pdf"


def test_gate_accepts_whitespace_variant():
    provider = _StaticProvider([_fact("GDP grew\nby 6.5   per cent")])
    facts = extract_facts_from_page(provider, _page())
    assert len(facts) == 1


def test_gate_rejects_hallucinated_evidence():
    provider = _StaticProvider([_fact("Unemployment fell to 3.1 per cent")])
    assert extract_facts_from_page(provider, _page()) == []


def test_gate_rejects_wrong_cited_page():
    provider = _StaticProvider([_fact("GDP grew by 6.5 per cent", page_number=5)])
    assert extract_facts_from_page(provider, _page(page_number=1)) == []


def test_gate_rejects_empty_evidence():
    provider = _StaticProvider([_fact("   ")])
    assert extract_facts_from_page(provider, _page()) == []


def test_gate_ignores_non_fact_objects():
    provider = _StaticProvider([{"subject": "India"}])
    assert extract_facts_from_page(provider, _page()) == []


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------


def _comparison_facts():
    a = Fact(subject="India", predicate="GDP growth", value=6.5, unit="per cent",
             period="2024-25", evidence=Evidence(document_id="a", page_number=1, text="a"))
    b = Fact(subject="India", predicate="GDP growth", value=6.4, unit="per cent",
             period="2024-25", evidence=Evidence(document_id="b", page_number=2, text="b"))
    return a, b


def test_compare_facts_parses_relationship():
    def handler(request):
        body = json.loads(request.content)
        assert "Fact A:" in body["messages"][1]["content"]
        return httpx.Response(200, json=_chat_body(json.dumps({
            "relationship": "RECONCILABLE",
            "confidence": 0.8,
            "reason": "Different estimate vintages.",
        })))

    provider = _make_provider(handler)
    a, b = _comparison_facts()
    comp = provider.compare_facts(a, b)
    assert comp.relationship == "RECONCILABLE"
    assert comp.confidence == 0.8
    assert comp.dimensions.value == "different"


def test_compare_facts_clamps_confidence_and_rejects_unknown_label():
    def handler(request):
        return httpx.Response(200, json=_chat_body(json.dumps({
            "relationship": "BANANA", "confidence": 7.5, "reason": "x",
        })))

    provider = _make_provider(handler)
    a, b = _comparison_facts()
    comp = provider.compare_facts(a, b)
    assert comp.relationship == "UNCERTAIN"
    assert comp.confidence == 1.0


def test_compare_facts_failure_returns_uncertain():
    def handler(request):
        return httpx.Response(500, json={})

    provider = _make_provider(handler, max_retries=0)
    a, b = _comparison_facts()
    comp = provider.compare_facts(a, b)
    assert comp.relationship == "UNCERTAIN"
    assert comp.confidence == 0.0
