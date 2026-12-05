#!/usr/bin/env python3
"""Single-command comparison of ``rules``, ``llm`` and ``hybrid`` extraction.

Runs the same PDF through the three extraction configurations and prints one
summary table: fact counts, evidence validity, rejected candidates, provenance
mix, provider call counts, and wall time per configuration.

Offline by default: ``--provider-mode offline-mock`` seeds a deterministic
``MockProvider`` with verbatim quotes taken from the target document itself, so
the command works without any API key or network access. ``--provider-mode env``
builds the provider from the environment via ``get_provider_from_env()`` and
fails cleanly when ``LLM_PROVIDER`` is unset.

Everything is processed from a copy inside a ``TemporaryDirectory`` that is
removed on exit, so nothing is written into the repository. ``rules`` is checked
against the deterministic baseline count for the bundled default PDF; any
mismatch, failed mode, or bad argument exits non-zero.

Usage:
    python scripts/compare_extraction_modes.py
    python scripts/compare_extraction_modes.py --pdf path/to/report.pdf
    python scripts/compare_extraction_modes.py --provider-mode env
    python scripts/compare_extraction_modes.py --baseline-facts 12
"""

from __future__ import annotations

import argparse
import copy
import json
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.normalizer import dedupe_facts, normalize_facts  # noqa: E402
from app.pdf_parser import parse_pdf_document  # noqa: E402
from app.pipeline import (  # noqa: E402
    PROVENANCE_LLM,
    PROVENANCE_RULE,
    extract_facts_from_pages,
    extract_heuristic_facts_from_page,
    validate_fact_evidence,
)
from app.providers import MockProvider, get_provider_from_env  # noqa: E402

DEFAULT_PDF = (
    REPO_ROOT
    / "starter-datasets"
    / "india-macroeconomy"
    / "02-rbi-annual-report-2024-25-excerpt.pdf"
)

# Deterministic rules fact count for DEFAULT_PDF. The default run reproduces
# this baseline; a custom PDF skips the check unless --baseline-facts is given.
DEFAULT_BASELINE_FACTS = 3

MODES = ("rules", "llm", "hybrid")


class ComparisonError(RuntimeError):
    """A comparison could not be run (bad argument, missing provider, PDF)."""


@dataclass
class ModeSummary:
    """Measured results for one extraction configuration."""

    mode: str
    facts: int = 0
    evidence_valid_pct: float = 0.0
    rejected: int = 0
    rules_only: int = 0
    llm_only: int = 0
    both: int = 0
    provider_calls: int = 0
    time_ms: float = 0.0

    @property
    def provenance_mix(self) -> str:
        return f"{self.rules_only}/{self.llm_only}/{self.both}"


class _PageSeededMockProvider(MockProvider):
    """``MockProvider`` seeded with verbatim quotes from each candidate page.

    The seeds are the document's own rule-extraction sentences, so every proposal
    is a verbatim slice of the cited page and survives the pipeline's evidence
    gate. Different pages receive only their own quotes; a page with no
    rule-extracted facts returns an empty list, exactly like a model that found
    nothing to assert there.
    """

    def __init__(self, facts_by_context: Dict[str, List]):
        super().__init__([])
        self._facts_by_context = facts_by_context

    def extract_facts(self, text: str, page_context: str):  # type: ignore[override]
        self._extract_calls.append({"text": text, "page_context": page_context})
        return copy.deepcopy(self._facts_by_context.get(page_context, []))


def _seed_by_context(pages) -> Dict[str, List]:
    """Map ``"<filename> p.<n>"`` to that page's verbatim rule quotes."""
    seeded: Dict[str, List] = {}
    for page in pages:
        if not page.raw_text.strip():
            continue
        facts = extract_heuristic_facts_from_page(page)
        if facts:
            seeded[f"{page.filename} p.{page.page_number}"] = facts
    return seeded


def _provider_calls(provider) -> int:
    """Number of extraction calls made, for any provider implementation."""
    if provider is None:
        return 0
    count = getattr(provider, "extract_call_count", None)
    if isinstance(count, int):
        return count
    stats = getattr(provider, "stats", None)
    if stats is not None and isinstance(getattr(stats, "calls", None), int):
        return int(stats.calls)
    return 0


def _provenance_counts(facts, mode: str) -> tuple:
    """Count rules-only / llm-only / both-agree facts for a mode's output."""
    rules_only = llm_only = both = 0
    for fact in facts:
        qualifiers = {str(q).strip().casefold() for q in (fact.qualifiers or [])}
        has_rules = PROVENANCE_RULE.casefold() in qualifiers
        has_llm = PROVENANCE_LLM.casefold() in qualifiers
        if has_rules and has_llm:
            both += 1
        elif has_llm:
            llm_only += 1
        elif has_rules:
            rules_only += 1
        else:
            # Pure single-mode paths carry no provenance qualifier; attribute by
            # the configuration that produced them.
            if mode == "rules":
                rules_only += 1
            elif mode == "llm":
                llm_only += 1
            else:
                both += 1
    return rules_only, llm_only, both


def _run_mode(pages, page_texts, filename: str, mode: str, provider_factory) -> ModeSummary:
    """Run one configuration and return its measured summary."""
    provider = provider_factory() if mode in ("llm", "hybrid") else None
    start = time.perf_counter()
    try:
        facts = extract_facts_from_pages(
            provider,
            pages,
            candidate_only=True,
            extraction_mode=mode,
        )
        normalized = dedupe_facts(normalize_facts(facts, context=filename))
        verified, rejected = validate_fact_evidence(normalized, page_texts)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
    finally:
        if provider is not None and hasattr(provider, "close"):
            provider.close()

    total = len(verified) + len(rejected)
    evidence_valid_pct = (len(verified) / total * 100.0) if total else 100.0
    rules_only, llm_only, both = _provenance_counts(verified, mode)
    return ModeSummary(
        mode=mode,
        facts=len(verified),
        evidence_valid_pct=evidence_valid_pct,
        rejected=len(rejected),
        rules_only=rules_only,
        llm_only=llm_only,
        both=both,
        provider_calls=_provider_calls(provider),
        time_ms=elapsed_ms,
    )


def _build_provider(provider_mode: str, facts_by_context: Dict[str, List], label: str):
    """Return a zero-arg factory for one run, or raise ``ComparisonError``."""
    if provider_mode == "offline-mock":
        return lambda: _PageSeededMockProvider(facts_by_context)

    provider = get_provider_from_env()
    if provider is None:
        raise ComparisonError(
            "--provider-mode env requires LLM_PROVIDER to be configured "
            "(and LLM_API_KEY / LLM_MODEL); none was set."
        )

    # Build a fresh configured provider per call site so each configuration gets
    # independent call counters without sharing mutable client state.
    return get_provider_from_env


def _format_table(summaries: Dict[str, ModeSummary]) -> str:
    header = (
        f"{'Config':<8} {'Facts':>5} {'Evidence-Valid %':>16} {'Rejected':>8} "
        f"{'Provenance Mix':>16} {'Provider Calls':>14} {'Time (ms)':>11}"
    )
    divider = "-" * len(header)
    rows = [header, divider]
    for mode in MODES:
        s = summaries[mode]
        rows.append(
            f"{s.mode:<8} {s.facts:>5} {s.evidence_valid_pct:>16.1f} {s.rejected:>8} "
            f"{s.provenance_mix:>16} {s.provider_calls:>14} {s.time_ms:>11.1f}"
        )
    rows.append("")
    rows.append("Provenance Mix = rules-only / llm-only / both-agree")
    return "\n".join(rows)


def run_comparison(
    pdf_path,
    provider_mode: str = "offline-mock",
    baseline_facts: Optional[int] = None,
    keep_temp: bool = False,
) -> dict:
    """Run all three modes on ``pdf_path`` and return a structured report.

    The report includes each mode's :class:`ModeSummary` data, the resolved
    baseline count, the temporary directory used (removed unless ``keep_temp``),
    and an ``ok`` flag plus ``error`` message when the run cannot complete.
    """
    pdf_path = Path(pdf_path)
    if not pdf_path.is_file():
        raise ComparisonError(f"PDF not found: {pdf_path}")

    expected = baseline_facts
    if expected is None and pdf_path.resolve() == DEFAULT_PDF.resolve():
        expected = DEFAULT_BASELINE_FACTS

    workdir = Path(tempfile.mkdtemp(prefix="fkl-mode-compare-"))
    try:
        copied_pdf = workdir / pdf_path.name
        shutil.copy2(pdf_path, copied_pdf)

        doc = parse_pdf_document(str(copied_pdf))
        pages = doc.pages
        page_texts = {p.page_number: p.raw_text for p in pages}
        facts_by_context = _seed_by_context(pages)

        summaries: Dict[str, ModeSummary] = {}
        for mode in MODES:
            factory = _build_provider(provider_mode, facts_by_context, mode)
            summaries[mode] = _run_mode(
                pages, page_texts, doc.filename, mode, factory
            )

        rules_facts = summaries["rules"].facts
        baseline_ok = True if expected is None else rules_facts == expected
        ok = baseline_ok and all(
            summaries[m].evidence_valid_pct >= 99.999 for m in MODES
        )

        report_path = workdir / "mode_comparison.json"
        report_path.write_text(
            json.dumps(
                {
                    "pdf": str(pdf_path),
                    "provider_mode": provider_mode,
                    "candidate_pages": doc.candidate_pages_count,
                    "total_pages": doc.total_pages,
                    "expected_rules_facts": expected,
                    "summaries": {
                        m: {
                            "facts": summaries[m].facts,
                            "evidence_valid_pct": summaries[m].evidence_valid_pct,
                            "rejected": summaries[m].rejected,
                            "rules_only": summaries[m].rules_only,
                            "llm_only": summaries[m].llm_only,
                            "both": summaries[m].both,
                            "provider_calls": summaries[m].provider_calls,
                            "time_ms": summaries[m].time_ms,
                        }
                        for m in MODES
                    },
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        return {
            "pdf": str(pdf_path),
            "provider_mode": provider_mode,
            "total_pages": doc.total_pages,
            "candidate_pages": doc.candidate_pages_count,
            "summaries": summaries,
            "baseline": expected,
            "baseline_ok": baseline_ok,
            "ok": ok,
            "temp_dir": str(workdir),
            "keep_temp": keep_temp,
            "report_path": str(report_path),
        }
    except ComparisonError:
        if not keep_temp:
            shutil.rmtree(workdir, ignore_errors=True)
        raise
    except Exception:
        if not keep_temp:
            shutil.rmtree(workdir, ignore_errors=True)
        raise
    finally:
        if not keep_temp:
            shutil.rmtree(workdir, ignore_errors=True)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compare rules / llm / hybrid extraction on one PDF."
    )
    parser.add_argument(
        "--pdf",
        type=Path,
        default=DEFAULT_PDF,
        help=f"PDF to process (default: {DEFAULT_PDF})",
    )
    parser.add_argument(
        "--provider-mode",
        choices=("offline-mock", "env"),
        default="offline-mock",
        help="offline-mock (deterministic, no network) or env (get_provider_from_env)",
    )
    parser.add_argument(
        "--baseline-facts",
        type=int,
        default=None,
        help="Expected deterministic rules fact count (default: bundled-PDF baseline)",
    )
    parser.add_argument(
        "--keep-temp",
        action="store_true",
        help="Keep the temporary working directory for inspection",
    )
    args = parser.parse_args(argv)

    try:
        report = run_comparison(
            args.pdf,
            provider_mode=args.provider_mode,
            baseline_facts=args.baseline_facts,
            keep_temp=args.keep_temp,
        )
    except ComparisonError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print("Extraction mode comparison")
    print(f"PDF: {report['pdf']}")
    print(f"Pages: {report['total_pages']} (candidate: {report['candidate_pages']})")
    print(f"Provider: {report['provider_mode']}")
    print()
    print(_format_table(report["summaries"]))
    print()

    baseline = report["baseline"]
    if baseline is None:
        print("Baseline check: skipped (custom PDF, no --baseline-facts)")
    else:
        status = "OK" if report["baseline_ok"] else "MISMATCH"
        print(
            f"Baseline check: rules facts = {report['summaries']['rules'].facts} "
            f"(expected {baseline}) — {status}"
        )

    if report["keep_temp"]:
        print(f"Temporary directory kept: {report['temp_dir']}")
    else:
        print(f"Temporary directory removed: {report['temp_dir']}")

    if not report["ok"]:
        print("Result: FAIL", file=sys.stderr)
        return 1
    print("Result: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())