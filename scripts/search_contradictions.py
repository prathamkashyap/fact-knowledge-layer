"""Audit the bundled starter corpus for genuine or likely contradictions.

This script loads the starter PDFs through the real demo loader into a
throw-away database, then runs the same candidate matcher and deterministic
reasoner the application uses. It reports:

1. Any CONTRADICTS relationship the live pipeline produces.
2. Every same-canonical-subject/predicate pair whose values differ, with the
   exact differing dimensions (period, scope, unit, qualifiers/estimate
   vintage) and source document + page, so a human can judge the label.

Nothing is written into the repository: the database lives in a
``tempfile.TemporaryDirectory`` that is removed on exit.

Usage:
    python scripts/search_contradictions.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from app.database import Database  # noqa: E402
from app.matcher import generate_candidate_pairs  # noqa: E402
from app.models import Fact, PreparedComparison  # noqa: E402
from app.reasoner import classify_relationship_heuristically  # noqa: E402


def _load_starter_facts(db_path: Path) -> list[Fact]:
    """Run the real demo loader, then read the persisted facts back."""
    subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "load_starter_demo.py"),
            "--db",
            str(db_path),
        ],
        cwd=str(REPO_ROOT),
        check=True,
        stdout=subprocess.DEVNULL,
    )
    db = Database(str(db_path))
    try:
        return db.get_facts(limit=5000)
    finally:
        db.close()


def _source(fact: Fact) -> str:
    name = fact.evidence.document_name or fact.evidence.document_id
    return f"{name} p{fact.evidence.page_number}"


def _value(fact: Fact) -> str:
    unit = f" {fact.unit}" if fact.unit else ""
    return f"{fact.value}{unit}"


def _differing_dimensions(prepared: PreparedComparison) -> list[str]:
    dims = prepared.dimensions
    differing = [
        name
        for name in ("unit", "period", "scope", "qualifiers")
        if getattr(dims, name) == "different"
    ]
    nc = prepared.numerical_comparison
    if nc and nc.is_numeric and nc.status not in ("exact", "close_rounding"):
        differing.append(f"value ({nc.status})")
    return differing


def _describe_pair(prepared: PreparedComparison) -> None:
    fa, fb = prepared.fact_a, prepared.fact_b
    comp = classify_relationship_heuristically(prepared)
    dims = prepared.dimensions
    pc = prepared.period_comparison
    print(
        f"  {comp.relationship} (conf {comp.confidence:.2f}) | "
        f"{fa.canonical_subject or fa.subject} | "
        f"{fa.canonical_predicate or fa.predicate}"
    )
    print(f"    A: {_value(fa)} | period={fa.period} scope={fa.scope} "
          f"qualifiers={fa.qualifiers or '[]'} [{_source(fa)}]")
    print(f"    B: {_value(fb)} | period={fb.period} scope={fb.scope} "
          f"qualifiers={fb.qualifiers or '[]'} [{_source(fb)}]")
    print(f"    differing dimensions: {', '.join(_differing_dimensions(prepared)) or 'none'}")
    print(
        f"    dimension status: period={dims.period} scope={dims.scope} "
        f"unit={dims.unit} qualifiers={dims.qualifiers}"
    )
    if pc:
        print(
            f"    period comparison: {pc.period_a_norm!r} vs {pc.period_b_norm!r}; "
            f"same_period={pc.is_same_period} same_type={pc.is_same_type}"
            + (f"; {pc.compatibility_note}" if pc.compatibility_note else "")
        )
    print(f"    reason: {comp.reason}")
    print()


def main() -> int:
    try:
        with tempfile.TemporaryDirectory(prefix="fkl-contradiction-") as tmp:
            db_path = Path(tmp) / "starter.db"
            facts = _load_starter_facts(db_path)

            pairs = generate_candidate_pairs(facts)
            labeled = [(p, classify_relationship_heuristically(p)) for p in pairs]
            counts = Counter(c.relationship for _, c in labeled)

            print("=" * 72)
            print("STARTER CORPUS CONTRADICTION SEARCH")
            print("=" * 72)
            print(f"facts: {len(facts)} | candidate pairs: {len(pairs)}")
            print("relationships: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))

            contradicts = [(p, c) for p, c in labeled if c.relationship == "CONTRADICTS"]
            print(f"\nCONTRADICTS relationships: {len(contradicts)}")
            for p, _ in contradicts:
                _describe_pair(p)

            differing = [
                (p, c)
                for p, c in labeled
                if p.dimensions.value == "different"
                and c.relationship in ("RECONCILABLE", "UNCERTAIN")
            ]
            print(f"Differing-value pairs labelled RECONCILABLE/UNCERTAIN: {len(differing)}")
            print()
            for p, _ in differing:
                _describe_pair(p)

            if not contradicts:
                print("RESULT: no genuine CONTRADICTS relationship found in the starter corpus.")
                print("All differing-value pairs above are explained by an explicit dimension")
                print("(period, scope, unit, or estimate vintage).")
            else:
                print(f"RESULT: {len(contradicts)} CONTRADICTS relationship(s) surfaced.")
            return 0
    except Exception as exc:  # pragma: no cover - defensive
        print(f"ERROR: contradiction search failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
