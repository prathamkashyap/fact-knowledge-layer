"""Focused regression tests for the "GDP at constant prices" extraction.

The RBI Annual Report states the 2024-25 real GDP figure as
"GDP at constant prices ... is estimated to have grown by 6.5 per cent in
2024-25" rather than the "real GDP grew by ..." phrasing the extractor
already handled. These tests pin the generic, document-agnostic pattern and
its downstream corroboration, plus forecast-qualifier preservation.

Fixtures are clearly labelled synthetic demonstrations; no starter PDF is
modified and no relationship label is seeded.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.database import Database  # noqa: E402
from app.pdf_parser import PageObject, ScoreBreakdown  # noqa: E402
from app.pipeline import extract_heuristic_facts_from_page, process_document_pipeline  # noqa: E402

SYNTHETIC_HEADER = "[SYNTHETIC DEMONSTRATION FIXTURE - illustrative, not real-world data]"

CONSTANT_PRICES_DOC = (
    "constant_prices_source.pdf",
    [
        SYNTHETIC_HEADER,
        "Acme National Accounts - FY2024/25",
        "Aggregate demand measured by GDP at constant prices is estimated to have grown by 6.5 per cent in 2024-25.",
        "Private consumption growth at 7.2 percent in FY2024/25.",
        "Headline inflation at 4.6 percent in 2024-25.",
        "Gross fixed capital formation rose by 6.1 percent in 2024-25.",
    ],
)

REAL_GDP_DOC = (
    "real_gdp_source.pdf",
    [
        SYNTHETIC_HEADER,
        "Bureau National Accounts - FY2024/25",
        "Real GDP grew by 6.5 percent in FY2024/25.",
        "Private consumption growth at 7.2 percent in FY2024/25.",
        "Headline inflation at 4.6 percent in 2024-25.",
        "Gross fixed capital formation rose by 6.1 percent in 2024-25.",
    ],
)


def _write_fixture(directory: Path, filename: str, lines: list[str]) -> Path:
    import pymupdf as fitz

    directory.mkdir(parents=True, exist_ok=True)
    path = directory / filename
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 50), "\n".join(lines), fontsize=11)
    doc.save(str(path))
    doc.close()
    return path


def _page(raw_text: str) -> PageObject:
    return PageObject(
        document_id="test-doc",
        filename="test.pdf",
        page_number=1,
        raw_text=raw_text,
        text_length=len(raw_text),
        blocks_count=1,
        has_tables=False,
        score_breakdown=ScoreBreakdown(),
    )


def test_projected_gdp_at_constant_prices_keeps_forecast_qualifier():
    facts = extract_heuristic_facts_from_page(
        _page("GDP at constant prices is projected to grow by 7.0 per cent in 2025-26.")
    )
    assert len(facts) == 1
    fact = facts[0]
    assert fact.value == 7.0
    assert fact.period == "2025-26"
    assert "forecast" in fact.qualifiers
    assert fact.evidence.text == "GDP at constant prices is projected to grow by 7.0 per cent in 2025-26"


def test_gdp_at_constant_prices_corroborates_across_phrasings(tmp_path):
    db_path = tmp_path / "constant_prices.db"
    db = Database(str(db_path))
    try:
        for filename, lines in (CONSTANT_PRICES_DOC, REAL_GDP_DOC):
            pdf_path = _write_fixture(tmp_path, filename, lines)
            process_document_pipeline(
                pdf_path=str(pdf_path),
                provider=None,
                db=db,
                reasoning_mode="heuristic",
            )

        facts = db.get_facts(limit=100)
        constant_prices = [
            f for f in facts
            if f.evidence.document_name == CONSTANT_PRICES_DOC[0]
            and "GDP at constant prices" in f.evidence.text
        ]
        assert len(constant_prices) == 1
        fact = constant_prices[0]
        assert fact.value == 6.5
        assert fact.unit == "per cent"
        assert fact.normalized_period == "FY2024-25"
        assert fact.evidence.page_number == 1
        assert fact.evidence.text == (
            "GDP at constant prices is estimated to have grown by 6.5 per cent in 2024-25"
        )

        rels = db.get_relationships(limit=100)
        corroborates = [r for r in rels if r["relationship"] == "CORROBORATES"]
        gdp_pairs = [
            r for r in corroborates
            if {r["fa_doc"], r["fb_doc"]} == {CONSTANT_PRICES_DOC[0], REAL_GDP_DOC[0]}
            and r["fa_subject"] == "India real GDP growth"
            and r["fb_subject"] == "India real GDP growth"
        ]
        assert len(gdp_pairs) == 1
        pair = gdp_pairs[0]
        assert float(pair["fa_value"]) == 6.5
        assert float(pair["fb_value"]) == 6.5
        assert {pair["fa_page"], pair["fb_page"]} == {1}
        assert [r for r in rels if r["relationship"] == "CONTRADICTS"] == []
    finally:
        db.close()
