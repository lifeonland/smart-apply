"""Unit tests for the deterministic Hallucination Guard in core/tailor.py."""

from __future__ import annotations

import json
from pathlib import Path

from core.models import FactLedger, TailoredDraftPayload, TailoredExperience
from core.tailor import verify_truth_grounding

EXAMPLE_LEDGER_PATH = (
    Path(__file__).resolve().parent.parent / "profiles" / "fact_ledger.example.json"
)


def _load_example_ledger() -> FactLedger:
    return FactLedger.model_validate(
        json.loads(EXAMPLE_LEDGER_PATH.read_text(encoding="utf-8"))
    )


def _valid_draft(ledger: FactLedger) -> TailoredDraftPayload:
    return TailoredDraftPayload(
        angle_label="Platform Scale & Reliability",
        headline="Staff Platform Operations Engineer | Distributed Systems & FinTech",
        summary=(
            "Platform operations leader scaling B2B FinTech pipelines across global remote teams, "
            "cutting settlement latency by 42% and contributing to 118% net revenue retention."
        ),
        skills_ordered=["Python", "PostgreSQL", "Distributed Systems", "Terraform"],
        experiences=[
            TailoredExperience(
                company=exp.company,
                title=exp.title,
                start_date=exp.start_date,
                end_date=exp.end_date,
                location=exp.location,
                bullets=list(exp.bullets),
            )
            for exp in ledger.experiences
        ],
    )


def test_hallucination_guard_passes_for_truth_grounded_draft() -> None:
    ledger = _load_example_ledger()
    draft = _valid_draft(ledger)
    report = verify_truth_grounding(draft, ledger)
    assert report.passed is True
    assert report.violations == []
    assert "42%" in report.checked_metrics
    assert "$240K" in report.checked_metrics


def test_hallucination_guard_blocks_fabricated_company() -> None:
    ledger = _load_example_ledger()
    draft = _valid_draft(ledger)
    draft.experiences.append(
        TailoredExperience(
            company="Stripe",
            title="Principal Engineer",
            start_date="2020-01",
            end_date="2021-01",
            bullets=["Built payment systems."],
        )
    )
    report = verify_truth_grounding(draft, ledger)
    assert report.passed is False
    assert "Stripe" in report.unverified_companies


def test_hallucination_guard_blocks_altered_dates() -> None:
    ledger = _load_example_ledger()
    draft = _valid_draft(ledger)
    draft.experiences[0].start_date = "2020-01"
    report = verify_truth_grounding(draft, ledger)
    assert report.passed is False
    assert len(report.unverified_dates) == 1


def test_hallucination_guard_blocks_title_inflation() -> None:
    ledger = _load_example_ledger()
    draft = _valid_draft(ledger)
    draft.experiences[0].title = "VP of Platform Engineering"
    report = verify_truth_grounding(draft, ledger)
    assert report.passed is False
    assert len(report.unverified_titles) == 1


def test_hallucination_guard_blocks_invented_or_inflated_metrics() -> None:
    ledger = _load_example_ledger()
    draft = _valid_draft(ledger)
    draft.experiences[0].bullets[0] = (
        "Redesigned reconciliation pipelines in Python, cutting settlement latency by 75% "
        "and saving $1.5M annually."
    )
    report = verify_truth_grounding(draft, ledger)
    assert report.passed is False
    assert "75%" in report.unverified_metrics
    assert "$1.5M" in report.unverified_metrics


def test_hallucination_guard_blocks_ai_slop_cliches() -> None:
    ledger = _load_example_ledger()
    draft = _valid_draft(ledger)
    draft.summary = (
        "A dynamic self-starter who will delve into synergy and drive a 42% latency reduction."
    )
    report = verify_truth_grounding(draft, ledger)
    assert report.passed is False
    assert "delve" in report.slop_phrases_found
    assert "synergy" in report.slop_phrases_found
    assert "dynamic self-starter" in report.slop_phrases_found
