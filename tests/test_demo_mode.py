"""Tests for isolated Interactive Demo Mode and truth-grounded demo fixtures."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.config import ROOT_DIR
from core.demo import seed_demo_workspace
from core.models import TailoredDraftPayload
from core.storage import (
    compute_funnel_metrics,
    load_discovered_jobs,
    load_fact_ledger,
    load_outreach_queue,
    load_qa_memory,
)
from core.tailor import load_tailored_resume_artifact, verify_truth_grounding


def test_seed_demo_workspace_isolated_and_truth_grounded(tmp_path: Path) -> None:
    cfg = seed_demo_workspace(tmp_path)

    ledger = load_fact_ledger(cfg)
    assert ledger is not None
    assert ledger.full_name == "Aarav Sharma"

    qa = load_qa_memory(cfg)
    assert len(qa.entries) >= 3

    jobs = load_discovered_jobs(cfg)
    assert "demo_finflow_001" in jobs

    outreach = load_outreach_queue(cfg)
    assert len(outreach) >= 2
    assert all(len(d.connection_note) <= 280 for d in outreach)

    metrics = compute_funnel_metrics(cfg)
    assert metrics["funnel"]["Discovered"] >= 4
    assert metrics["funnel"]["Interview"] >= 1
    assert len(metrics["ab_angles"]) >= 1

    artifact = load_tailored_resume_artifact("demo_finflow_001", cfg)
    assert artifact is not None
    report = verify_truth_grounding(
        TailoredDraftPayload(
            angle_label=artifact.angle_label,
            headline=artifact.headline,
            summary=artifact.summary,
            skills_ordered=artifact.skills_ordered,
            experiences=artifact.experiences,
        ),
        ledger,
    )
    assert report.passed, f"Demo tailored resume failed hallucination guard: {report.violations}"


def test_seed_demo_workspace_blocks_live_root() -> None:
    with pytest.raises(ValueError, match="never point at the live project root"):
        seed_demo_workspace(ROOT_DIR)
