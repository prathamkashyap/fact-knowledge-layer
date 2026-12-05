"""Offline tests for scripts/compare_extraction_modes.py.

Every run is local: a self-contained PDF fixture is generated with PyMuPDF and
the deterministic ``offline-mock`` provider is seeded from the document itself.
No network calls, no API keys.
"""

import os
import subprocess
import sys
from pathlib import Path

import pymupdf

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import compare_extraction_modes as cem  # noqa: E402

FIXTURE_TEXT = """Annual Report 2024-25
Revenue for the fiscal year was Rs 4,500 crore.
GDP at constant prices is estimated to have grown by 6.5 per cent in 2024-25.
Headline inflation stood at 4.6 per cent in 2024-25.
The table below summarizes the financial results.
"""


def _write_fixture_pdf(path: Path, text: str = FIXTURE_TEXT) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text, fontsize=11)
    doc.save(str(path))
    doc.close()
    return path


def _clean_env() -> dict:
    env = dict(os.environ)
    for key in ("LLM_PROVIDER", "LLM_API_KEY", "LLM_MODEL", "LLM_BASE_URL"):
        env.pop(key, None)
    return env


def test_offline_mock_runs_all_modes_and_removes_temp_dir(tmp_path):
    pdf = _write_fixture_pdf(tmp_path / "fixture.pdf")

    report = cem.run_comparison(pdf, provider_mode="offline-mock", baseline_facts=2)

    assert report["ok"] is True
    assert report["baseline"] == 2
    assert report["baseline_ok"] is True

    summaries = report["summaries"]
    for mode in cem.MODES:
        summary = summaries[mode]
        assert summary.facts > 0, f"{mode} produced no facts"
        assert summary.evidence_valid_pct == 100.0
        assert summary.rejected == 0

    # Rules reproduce the deterministic baseline; the seeded mock agrees with
    # rules, so hybrid merges every fact into the both-agree provenance bucket.
    assert summaries["rules"].facts == 2
    assert summaries["rules"].provider_calls == 0
    assert summaries["llm"].facts == 2
    assert summaries["llm"].provider_calls == 1
    assert summaries["hybrid"].facts == 2
    assert summaries["hybrid"].provider_calls == 1
    assert summaries["hybrid"].both == 2
    assert summaries["hybrid"].rules_only == 0
    assert summaries["hybrid"].llm_only == 0

    # The temporary working directory is gone; nothing leaked into the repo.
    assert not Path(report["temp_dir"]).exists()
    assert not (REPO_ROOT / "mode_comparison.json").exists()


def test_cli_offline_mock_exits_zero(tmp_path):
    pdf = _write_fixture_pdf(tmp_path / "fixture.pdf")

    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "compare_extraction_modes.py"),
            "--pdf",
            str(pdf),
            "--baseline-facts",
            "2",
        ],
        cwd=str(REPO_ROOT),
        env=_clean_env(),
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert "rules" in result.stdout
    assert "llm" in result.stdout
    assert "hybrid" in result.stdout
    assert "100.0" in result.stdout
    assert "Result: OK" in result.stdout
    assert "Traceback" not in result.stderr


def test_env_mode_without_provider_fails_cleanly(tmp_path):
    pdf = _write_fixture_pdf(tmp_path / "fixture.pdf")

    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "compare_extraction_modes.py"),
            "--pdf",
            str(pdf),
            "--provider-mode",
            "env",
        ],
        cwd=str(REPO_ROOT),
        env=_clean_env(),
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 2
    assert "LLM_PROVIDER" in result.stderr
    assert "Traceback" not in result.stderr


def test_missing_pdf_fails_cleanly(tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "compare_extraction_modes.py"),
            "--pdf",
            str(tmp_path / "does-not-exist.pdf"),
        ],
        cwd=str(REPO_ROOT),
        env=_clean_env(),
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 2
    assert "not found" in result.stderr
    assert "Traceback" not in result.stderr


def test_baseline_mismatch_exits_nonzero(tmp_path):
    pdf = _write_fixture_pdf(tmp_path / "fixture.pdf")

    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "compare_extraction_modes.py"),
            "--pdf",
            str(pdf),
            "--baseline-facts",
            "999",
        ],
        cwd=str(REPO_ROOT),
        env=_clean_env(),
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 1
    assert "MISMATCH" in result.stdout
    assert "Result: FAIL" in result.stderr