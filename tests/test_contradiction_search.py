"""Unit tests for scripts/search_contradictions.py.

These tests do not load the starter corpus (that audit path is exercised by
``tests/test_demo_loader.py`` against the live pipeline). They verify the
audit helper's dimension reporting and confirm the reasoner labels that the
script relies on:

- a differing period is reported as RECONCILABLE (not CONTRADICTS)
- a genuinely incompatible same-period/same-scope value is CONTRADICTS
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import search_contradictions as sc  # noqa: E402
from app.matcher import generate_candidate_pairs  # noqa: E402
from app.models import Evidence, Fact  # noqa: E402
from app.reasoner import classify_relationship_heuristically  # noqa: E402


def _fact(value, period, unit="per cent", scope=None, qualifiers=None):
    return Fact(
        subject="India real GDP growth",
        predicate="growth rate",
        value=value,
        unit=unit,
        period=period,
        scope=scope,
        qualifiers=qualifiers or [],
        evidence=Evidence(
            document_id="doc-a",
            page_number=10,
            text=f"real GDP grew by {value} percent in {period}",
            document_name="sample.pdf",
        ),
    )


def _only_pair(fact_a, fact_b):
    pairs = generate_candidate_pairs([fact_a, fact_b])
    assert len(pairs) == 1
    return pairs[0]


def test_differing_period_is_reconcilable_not_contradiction():
    prepared = _only_pair(_fact(6.5, "FY2024/25"), _fact(6.4, "FY2025/26"))
    comp = classify_relationship_heuristically(prepared)

    assert comp.relationship == "RECONCILABLE"
    assert "period" in sc._differing_dimensions(prepared)


def test_incompatible_same_period_value_is_contradiction():
    prepared = _only_pair(_fact(6.5, "FY2024/25"), _fact(7.2, "FY2024/25"))
    comp = classify_relationship_heuristically(prepared)

    assert comp.relationship == "CONTRADICTS"
    assert "value (different)" in sc._differing_dimensions(prepared)
