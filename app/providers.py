"""
LLM provider abstraction for fact extraction and comparison.
Production code should not be hard-coded around a single provider.

The default runtime is offline: ``get_provider_from_env()`` returns ``None``
when ``LLM_PROVIDER`` is unset or set to an offline value, and the pipeline
falls back to deterministic heuristic extraction/reasoning.

The only concrete networked provider here is an OpenAI-compatible chat
completions client. It asks for strict JSON, validates the response with
Pydantic, retries transient/parse failures within a bounded budget, and never
logs the API key. Proposed facts still pass the pipeline's evidence gate
(schema, cited page, verbatim quote, normalization, dedupe) before persistence
— the model proposes, the pipeline decides.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Union

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.models import Dimensions, Evidence, Fact, FactComparison

_LOGGER = logging.getLogger(__name__)

# Bump when the extraction prompt or response contract changes; part of the
# response cache key so stale cached output is never reused.
PROMPT_VERSION = "extract-facts-v1"

DEFAULT_BASE_URL = "https://api.openai.com/v1"

# Kept local to avoid importing the reasoner (which imports this module).
ALLOWED_RELATIONSHIPS = {
    "CORROBORATES",
    "CONTRADICTS",
    "RECONCILABLE",
    "UNCERTAIN",
    "UNRELATED",
}

_OFFLINE_PROVIDER_VALUES = {"", "none", "offline", "heuristic", "disabled"}
_OPENAI_PROVIDER_VALUES = {"openai", "openai-compatible", "openai_compatible", "compatible"}


class ProviderConfigurationError(ValueError):
    """Raised when LLM_PROVIDER is set but the provider cannot be configured."""


@dataclass
class ProviderStats:
    """Per-provider counters. Contains no secrets."""

    calls: int = 0
    cache_hits: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_latency_ms: float = 0.0


class LLMProvider(ABC):
    """Abstract base class for LLM providers."""

    @abstractmethod
    def extract_facts(self, text: str, page_context: str) -> List[Fact]:
        """
        Extract grounded facts from a page of text.

        Args:
            text: raw page text
            page_context: human-readable context (document name, page number)

        Returns:
            List of extracted Fact objects with evidence populated.
        """
        ...

    @abstractmethod
    def compare_facts(self, fact_a: Fact, fact_b: Fact) -> FactComparison:
        """
        Classify the relationship between two facts.

        Returns:
            FactComparison with relationship, confidence, reason, and dimensions.
        """
        ...


# ---------------------------------------------------------------------------
# OpenAI-compatible provider
# ---------------------------------------------------------------------------


class _LLMFactPayload(BaseModel):
    subject: str = Field(min_length=1)
    predicate: str = Field(min_length=1)
    value: Union[float, str]
    unit: Optional[str] = None
    period: Optional[str] = None
    scope: Optional[str] = None
    qualifiers: List[str] = Field(default_factory=list)
    evidence_text: str = Field(min_length=1)
    page_number: Optional[int] = None
    confidence: Optional[float] = None


class _LLMExtractionPayload(BaseModel):
    facts: List[_LLMFactPayload] = Field(default_factory=list)


class _LLMComparisonPayload(BaseModel):
    relationship: str
    confidence: float = 0.0
    reason: str = ""


_EXTRACTION_SYSTEM_PROMPT = (
    "You extract grounded factual assertions from a single document page. "
    "Return ONLY a JSON object of the form "
    '{"facts": [{"subject": string, "predicate": string, '
    '"value": number or string, "unit": string or null, '
    '"period": string or null, "scope": string or null, '
    '"qualifiers": [string], "evidence_text": string, '
    '"page_number": integer or null, "confidence": number or null}]}. '
    "evidence_text MUST be an exact verbatim substring of the supplied page "
    "text; do not paraphrase, correct, or complete it. If nothing is "
    "extractable, return {\"facts\": []}. Do not include markdown fences."
)

_COMPARISON_SYSTEM_PROMPT = (
    "You compare two factual assertions and classify their epistemic "
    "relationship. Return ONLY a JSON object of the form "
    '{"relationship": one of CORROBORATES, CONTRADICTS, RECONCILABLE, '
    'UNCERTAIN, UNRELATED, "confidence": number between 0 and 1, '
    '"reason": string}. Use CORROBORATES only when independent sources state '
    "the same value for the same metric, period, and scope; CONTRADICTS only "
    "for incompatible values under the same context; RECONCILABLE when period, "
    "scope, estimate vintage, or rounding explains the difference; UNCERTAIN "
    "when context is insufficient. Do not include markdown fences."
)


def _clean_env(value: Optional[str]) -> str:
    return (value or "").strip()


def get_provider_from_env(env: Optional[Dict[str, str]] = None) -> Optional[LLMProvider]:
    """Build a provider from environment variables, or ``None`` for offline mode.

    ``LLM_PROVIDER`` selects the provider. Empty, ``none``, ``offline``,
    ``heuristic`` and ``disabled`` all return ``None``. Otherwise
    ``LLM_API_KEY`` and ``LLM_MODEL`` are required and ``LLM_BASE_URL`` is
    optional. The API key is never logged.
    """
    source = os.environ if env is None else env
    name = _clean_env(source.get("LLM_PROVIDER")).lower()
    if name in _OFFLINE_PROVIDER_VALUES:
        return None
    if name not in _OPENAI_PROVIDER_VALUES:
        raise ProviderConfigurationError(
            f"Unsupported LLM_PROVIDER {name!r}; use 'openai' or leave unset for offline mode."
        )

    api_key = _clean_env(source.get("LLM_API_KEY"))
    model = _clean_env(source.get("LLM_MODEL"))
    if not api_key or not model:
        raise ProviderConfigurationError(
            "LLM_PROVIDER is set but LLM_API_KEY and LLM_MODEL are required."
        )

    base_url = _clean_env(source.get("LLM_BASE_URL")) or DEFAULT_BASE_URL
    return OpenAICompatibleProvider(api_key=api_key, model=model, base_url=base_url)


class OpenAICompatibleProvider(LLMProvider):
    """OpenAI-compatible chat completions provider (offline-testable via transport)."""

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 30.0,
        max_retries: int = 2,
        backoff_base: float = 0.5,
        max_backoff: float = 8.0,
        client: Optional[httpx.Client] = None,
    ):
        if not api_key:
            raise ProviderConfigurationError("api_key must not be empty")
        if not model:
            raise ProviderConfigurationError("model must not be empty")
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.max_retries = max(0, int(max_retries))
        self.backoff_base = max(0.0, float(backoff_base))
        self.max_backoff = max(0.0, float(max_backoff))
        self._client = client or httpx.Client(timeout=timeout)
        self._owns_client = client is None
        self.stats = ProviderStats()
        self._cache: Dict[tuple, List[dict]] = {}

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    # -- public LLMProvider API -------------------------------------------

    def extract_facts(self, text: str, page_context: str) -> List[Fact]:
        page_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        cache_key = (page_hash, PROMPT_VERSION, self.model)
        cached = self._cache.get(cache_key)
        if cached is not None:
            self.stats.cache_hits += 1
            return [fact for payload in cached if (fact := self._fact_from_payload(payload))]

        payload = self._build_extraction_request(text, page_context)
        data = self._request_json(payload)
        if data is None:
            return []

        facts_payload = self._parse_extraction(data)
        if facts_payload is None:
            return []

        self._cache[cache_key] = [p.model_dump() for p in facts_payload]
        return [fact for p in facts_payload if (fact := self._fact_from_payload(p))]

    def compare_facts(self, fact_a: Fact, fact_b: Fact) -> FactComparison:
        payload = self._build_comparison_request(fact_a, fact_b)
        data = self._request_json(payload)
        dimensions = self._dimensions(fact_a, fact_b)
        if data is None:
            return self._fallback_comparison(fact_a, fact_b, dimensions, "LLM comparison unavailable.")

        try:
            parsed = _LLMComparisonPayload.model_validate(data)
        except ValidationError:
            return self._fallback_comparison(
                fact_a, fact_b, dimensions, "LLM comparison response failed schema validation."
            )

        relationship = parsed.relationship.strip().upper()
        if relationship not in ALLOWED_RELATIONSHIPS:
            relationship = "UNCERTAIN"
        confidence = max(0.0, min(1.0, float(parsed.confidence)))
        reason = parsed.reason.strip() or "LLM comparison returned no reason."
        return FactComparison(
            fact_a_id=fact_a.id,
            fact_b_id=fact_b.id,
            relationship=relationship,
            confidence=confidence,
            reason=reason,
            dimensions=dimensions,
        )

    # -- request building --------------------------------------------------

    def _build_extraction_request(self, text: str, page_context: str) -> Dict[str, Any]:
        return self._base_payload(
            system=_EXTRACTION_SYSTEM_PROMPT,
            user=f"Page context: {page_context}\n\nPage text:\n{text}",
        )

    def _build_comparison_request(self, fact_a: Fact, fact_b: Fact) -> Dict[str, Any]:
        user = (
            "Fact A: "
            + json.dumps(self._fact_brief(fact_a), ensure_ascii=False)
            + "\nFact B: "
            + json.dumps(self._fact_brief(fact_b), ensure_ascii=False)
        )
        return self._base_payload(system=_COMPARISON_SYSTEM_PROMPT, user=user)

    def _base_payload(self, system: str, user: str) -> Dict[str, Any]:
        return {
            "model": self.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }

    @staticmethod
    def _fact_brief(fact: Fact) -> Dict[str, Any]:
        return {
            "subject": fact.subject,
            "predicate": fact.predicate,
            "value": fact.value,
            "unit": fact.unit,
            "period": fact.period,
            "scope": fact.scope,
            "qualifiers": fact.qualifiers,
            "evidence": fact.evidence.text,
            "document": fact.evidence.document_name,
            "page": fact.evidence.page_number,
        }

    # -- HTTP / retries ----------------------------------------------------

    def _request_json(self, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """POST with bounded retries; return a parsed JSON object or ``None``.

        Retries transport errors, 429, 5xx, and malformed/missing JSON content
        (including schema-agnostic JSON decode failures). Non-retryable 4xx
        responses are logged and skipped. A 400 caused by ``response_format``
        is retried once without that field for compatibility servers.
        """
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        current = dict(payload)
        response_format_dropped = False
        last_error = "unknown"

        for attempt in range(1, self.max_retries + 2):
            start = time.perf_counter()
            try:
                response = self._client.post(url, headers=headers, json=current)
            except httpx.HTTPError as exc:
                last_error = f"transport:{type(exc).__name__}"
                if attempt <= self.max_retries:
                    self._backoff(attempt, None)
                    continue
                break

            self.stats.calls += 1
            self.stats.total_latency_ms += (time.perf_counter() - start) * 1000.0

            if response.status_code == 429:
                last_error = "http:429"
                if attempt <= self.max_retries:
                    self._backoff(attempt, response.headers.get("Retry-After"))
                    continue
                break

            if response.status_code == 400 and "response_format" in current and not response_format_dropped:
                response_format_dropped = True
                current = {k: v for k, v in current.items() if k != "response_format"}
                last_error = "http:400-response_format"
                continue

            if 500 <= response.status_code < 600:
                last_error = f"http:{response.status_code}"
                if attempt <= self.max_retries:
                    self._backoff(attempt, None)
                    continue
                break

            if response.status_code >= 400:
                _LOGGER.warning("LLM request rejected with HTTP %s", response.status_code)
                return None

            try:
                body = response.json()
            except ValueError:
                last_error = "invalid-response-json"
                if attempt <= self.max_retries:
                    self._backoff(attempt, None)
                    continue
                break

            self._record_usage(body)
            content = self._extract_content(body)
            if content is None:
                last_error = "missing-content"
                if attempt <= self.max_retries:
                    self._backoff(attempt, None)
                    continue
                break

            try:
                return _parse_json_object(content)
            except ValueError:
                last_error = "invalid-model-json"
                if attempt <= self.max_retries:
                    self._backoff(attempt, None)
                    continue
                break

        _LOGGER.warning("LLM request skipped after retries (%s)", last_error)
        return None

    def _backoff(self, attempt: int, retry_after: Optional[str]) -> None:
        delay = min(self.backoff_base * (2 ** (attempt - 1)), self.max_backoff)
        if retry_after:
            try:
                delay = min(max(0.0, float(retry_after)), self.max_backoff)
            except ValueError:
                pass
        if delay > 0:
            time.sleep(delay)

    @staticmethod
    def _extract_content(body: Any) -> Optional[str]:
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            return None
        return content if isinstance(content, str) and content.strip() else None

    def _record_usage(self, body: Any) -> None:
        if not isinstance(body, dict):
            return
        usage = body.get("usage")
        if not isinstance(usage, dict):
            return
        prompt_tokens = usage.get("prompt_tokens")
        completion_tokens = usage.get("completion_tokens")
        if isinstance(prompt_tokens, int):
            self.stats.prompt_tokens += prompt_tokens
        if isinstance(completion_tokens, int):
            self.stats.completion_tokens += completion_tokens

    # -- parsing / conversion ---------------------------------------------

    @staticmethod
    def _parse_extraction(data: Dict[str, Any]) -> Optional[List[_LLMFactPayload]]:
        raw_facts: Any = data.get("facts") if isinstance(data, dict) else None
        if not isinstance(raw_facts, list):
            _LOGGER.warning("LLM extraction response missing a 'facts' list; skipping page.")
            return None
        parsed: List[_LLMFactPayload] = []
        for item in raw_facts:
            try:
                parsed.append(_LLMFactPayload.model_validate(item))
            except ValidationError:
                _LOGGER.warning("Skipping LLM fact that failed schema validation.")
        return parsed

    @staticmethod
    def _fact_from_payload(payload: Union[_LLMFactPayload, dict]) -> Optional[Fact]:
        if isinstance(payload, dict):
            try:
                payload = _LLMFactPayload.model_validate(payload)
            except ValidationError:
                return None
        confidence = 1.0
        if payload.confidence is not None:
            confidence = max(0.0, min(1.0, float(payload.confidence)))
        try:
            return Fact(
                subject=payload.subject.strip(),
                predicate=payload.predicate.strip(),
                value=payload.value,
                unit=payload.unit,
                period=payload.period,
                scope=payload.scope,
                qualifiers=list(payload.qualifiers),
                confidence=confidence,
                evidence=Evidence(
                    document_id="pending",
                    page_number=int(payload.page_number or 0),
                    text=payload.evidence_text,
                ),
            )
        except (ValidationError, ValueError, TypeError):
            return None

    def _dimensions(self, fact_a: Fact, fact_b: Fact) -> Dimensions:
        from app.matcher import diff_dimensions_normalized
        from app.normalizer import compare_numbers, compare_periods, normalize_fact

        a = fact_a if fact_a.canonical_subject is not None else normalize_fact(fact_a)
        b = fact_b if fact_b.canonical_subject is not None else normalize_fact(fact_b)
        num_comp = compare_numbers(
            a.normalized_value if a.normalized_value is not None else a.value,
            a.normalized_unit if a.normalized_unit is not None else a.unit,
            b.normalized_value if b.normalized_value is not None else b.value,
            b.normalized_unit if b.normalized_unit is not None else b.unit,
        )
        period_comp = compare_periods(
            a.normalized_period, a.period_type, b.normalized_period, b.period_type
        )
        return diff_dimensions_normalized(a, b, num_comp, period_comp)

    @staticmethod
    def _fallback_comparison(
        fact_a: Fact, fact_b: Fact, dimensions: Dimensions, reason: str
    ) -> FactComparison:
        return FactComparison(
            fact_a_id=fact_a.id,
            fact_b_id=fact_b.id,
            relationship="UNCERTAIN",
            confidence=0.0,
            reason=reason,
            dimensions=dimensions,
        )


def _parse_json_object(content: str) -> Dict[str, Any]:
    """Parse a JSON object from model output, tolerating code fences."""
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("LLM response was not a JSON object")
    return parsed


class MockProvider(LLMProvider):
    """
    Deterministic mock provider for testing.
    Returns fixture-based facts without calling any external API.
    """

    def __init__(
        self,
        facts: Optional[List[Fact]] = None,
        comparisons: Optional[List[FactComparison]] = None,
        comparisons_map: Optional[dict] = None,
    ):
        self._facts = facts or []
        self._comparisons = comparisons or []
        self._comparisons_map = comparisons_map or {}
        self._extract_calls: list = []
        self._compare_calls: list = []

    def extract_facts(self, text: str, page_context: str) -> List[Fact]:
        self._extract_calls.append({"text": text, "page_context": page_context})
        return copy.deepcopy(self._facts)

    def compare_facts(self, fact_a: Fact, fact_b: Fact) -> FactComparison:
        self._compare_calls.append({"fact_a": fact_a, "fact_b": fact_b})
        key = (fact_a.id, fact_b.id)
        rev_key = (fact_b.id, fact_a.id)
        if key in self._comparisons_map:
            return self._comparisons_map[key]
        if rev_key in self._comparisons_map:
            return self._comparisons_map[rev_key]
        if self._comparisons:
            return self._comparisons[0]
        return FactComparison(
            fact_a_id=fact_a.id,
            fact_b_id=fact_b.id,
            relationship="UNCERTAIN",
            confidence=0.0,
            reason="Mock provider — no comparison logic",
            dimensions=Dimensions(
                subject="unknown", predicate="unknown", value="unknown",
                unit="unknown", period="unknown", scope="unknown", qualifiers="unknown"
            ),
        )

    @property
    def extract_call_count(self) -> int:
        return len(self._extract_calls)

    @property
    def compare_call_count(self) -> int:
        return len(self._compare_calls)
