"""Unit tests for ATS keyword scoring, format selection, rendering, and 2-pass tailoring."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from docx import Document

from core.config import load_config
from core.discovery import detect_preferred_resume_format
from core.models import (
    FactLedger,
    JDKeywordAnalysis,
    JobPosting,
    TailoredDraftPayload,
    TailoredExperience,
)
from core.tailor import (
    compute_ats_keyword_score,
    generate_cover_letter,
    generate_resume_diff,
    load_tailored_resume_artifact,
    render_ats_docx,
    render_ats_html,
    render_ats_pdf,
    render_ats_plain_text,
    render_cover_letter_docx,
    render_cover_letter_html,
    render_cover_letter_pdf,
    summarize_tailoring_changes,
    tailor_resume,
)

EXAMPLE_LEDGER_PATH = (
    Path(__file__).resolve().parent.parent / "profiles" / "fact_ledger.example.json"
)


def _load_example_ledger() -> FactLedger:
    return FactLedger.model_validate(
        json.loads(EXAMPLE_LEDGER_PATH.read_text(encoding="utf-8"))
    )


def test_ats_keyword_score_weighted_calculation() -> None:
    resume_text = (
        "Staff Platform Operations Engineer skilled in Python, PostgreSQL, "
        "Distributed Systems, Terraform, API Architecture, and Incident Management."
    )
    must_have = ["Python", "PostgreSQL", "Distributed Systems", "Terraform", "API Architecture"]
    nice_to_have = ["Incident Management", "Kubernetes"]

    score, matched, missing = compute_ats_keyword_score(resume_text, must_have, nice_to_have)
    # 5*2 + 1*1 = 11 / 12 = 91.7%
    assert score >= 85.0
    assert "Kubernetes" in missing
    assert "Python" in matched


def test_detect_preferred_resume_format() -> None:
    assert detect_preferred_resume_format("Please upload your CV in Microsoft Word (.docx) format.") == "docx"
    assert detect_preferred_resume_format("Submit resume via Greenhouse portal.") == "pdf"


def test_render_ats_docx_and_diff(tmp_path: Path) -> None:
    ledger = _load_example_ledger()
    cfg = load_config(root_dir=tmp_path)
    job = JobPosting(
        job_id="abc123def456",
        title="Staff Platform Engineer",
        company="GlobalPay",
        portal="remotive",
        job_url="https://example.com/jobs/1",
        description="Seeking Python, PostgreSQL, Distributed Systems, Terraform, API Architecture.",
    )

    class _FakeModels:
        def __init__(self) -> None:
            self.calls = 0

        def generate_content(self, model, contents, config):
            self.calls += 1
            if config.get("response_schema") is JDKeywordAnalysis:
                return SimpleNamespace(
                    parsed=JDKeywordAnalysis(
                        must_have_keywords=[
                            "Python",
                            "PostgreSQL",
                            "Distributed Systems",
                            "Terraform",
                            "API Architecture",
                        ],
                        nice_to_have_keywords=["Incident Management"],
                        role_domain="FinTech",
                        preferred_format="docx",
                    ),
                    text="",
                )
            # First tailoring attempt intentionally hallucinates 99% to test auto-repair retry
            if self.calls == 2:
                return SimpleNamespace(
                    parsed=TailoredDraftPayload(
                        angle_label="Platform Scale",
                        headline="Staff Platform Engineer",
                        summary="Improved latency by 99% using Python and PostgreSQL.",
                        skills_ordered=["Python", "PostgreSQL", "Distributed Systems", "Terraform", "API Architecture"],
                        experiences=[
                            TailoredExperience(
                                company=e.company,
                                title=e.title,
                                start_date=e.start_date,
                                end_date=e.end_date,
                                location=e.location,
                                bullets=list(e.bullets),
                            )
                            for e in ledger.experiences
                        ],
                    ),
                    text="",
                )
            # Second attempt is strictly truth-grounded
            return SimpleNamespace(
                parsed=TailoredDraftPayload(
                    angle_label="Platform Scale",
                    headline="Staff Platform Engineer | Distributed Systems & FinTech",
                    summary=(
                        "Platform engineering leader using Python, PostgreSQL, Terraform, and "
                        "Distributed Systems API Architecture to cut settlement latency by 42% "
                        "and drive 118% net revenue retention."
                    ),
                    skills_ordered=[
                        "Python",
                        "PostgreSQL",
                        "Distributed Systems",
                        "Terraform",
                        "API Architecture",
                        "Incident Management",
                    ],
                    experiences=[
                        TailoredExperience(
                            company=e.company,
                            title=e.title,
                            start_date=e.start_date,
                            end_date=e.end_date,
                            location=e.location,
                            bullets=list(e.bullets),
                        )
                        for e in ledger.experiences
                    ],
                ),
                text="",
            )

    fake_client = SimpleNamespace(models=_FakeModels())
    tailored = tailor_resume(
        job=job,
        ledger=ledger,
        config=cfg,
        recommended_angle="Platform Scale",
        client=fake_client,
        render_files=False,
    )

    assert tailored.hallucination_check_passed is True
    assert tailored.ats_coverage_score >= 85.0
    assert tailored.selected_format == "docx"

    out_docx = tmp_path / "tailored.docx"
    render_ats_docx(tailored, ledger, out_docx)
    assert out_docx.exists()
    doc = Document(str(out_docx))
    doc_text = "\n".join(p.text for p in doc.paragraphs)
    assert ledger.full_name in doc_text
    assert "42%" in doc_text

    diff_text = generate_resume_diff(ledger, tailored)
    assert "--- base_resume.md" in diff_text
    assert "+++ tailored_globalpay.md" in diff_text


def test_multiformat_renderers_and_artifact_persistence(tmp_path: Path) -> None:
    ledger = _load_example_ledger()
    cfg = load_config(root_dir=tmp_path)
    job = JobPosting(
        job_id="multi123fmt",
        title="Staff Platform Engineer",
        company="StripeFlow",
        portal="ashby",
        job_url="https://example.com/jobs/2",
        description="Looking for Python, PostgreSQL, Terraform, Distributed Systems.",
    )

    class _OfflineModels:
        def generate_content(self, *args, **kwargs):
            raise RuntimeError("offline deterministic test")

    # Trigger deterministic fallback (no network/Gemini required) while rendering real files
    tailored = tailor_resume(
        job=job,
        ledger=ledger,
        config=cfg,
        recommended_angle="Platform Reliability",
        client=SimpleNamespace(models=_OfflineModels()),
        render_files=True,
    )

    assert Path(tailored.docx_path).exists()
    loaded = load_tailored_resume_artifact("multi123fmt", cfg)
    assert loaded is not None
    assert loaded.target_company == "StripeFlow"
    assert loaded.docx_path == tailored.docx_path

    html_doc = render_ats_html(loaded, ledger)
    assert "<!DOCTYPE html>" in html_doc
    assert ledger.full_name in html_doc

    txt_doc = render_ats_plain_text(loaded, ledger)
    assert ledger.full_name.upper() in txt_doc
    assert "SUMMARY" in txt_doc
    assert "EXPERIENCE" in txt_doc

    if cfg.chrome_paths.executable_path:
        pdf_out = tmp_path / "chrome_rendered.pdf"
        rendered_pdf = render_ats_pdf(
            loaded,
            ledger,
            pdf_out,
            chrome_executable=cfg.chrome_paths.executable_path,
        )
        assert rendered_pdf.exists()
        assert rendered_pdf.stat().st_size > 1000
        assert rendered_pdf.read_bytes().startswith(b"%PDF-")


def test_summarize_tailoring_changes_detects_headline_skills_and_bullets() -> None:
    ledger = _load_example_ledger()
    first_exp = ledger.experiences[0]
    reordered_bullets = list(reversed(first_exp.bullets))
    if reordered_bullets:
        reordered_bullets[0] = f"{reordered_bullets[0]} (with Kubernetes & Terraform alignment)"

    from core.models import TailoredResume

    tailored = TailoredResume(
        target_job_id="diff_test_1",
        target_company="Northstar Cloud",
        target_title="Principal Platform Engineer",
        headline=f"Principal Platform Engineer | {ledger.headline}",
        summary=f"{ledger.summary} Specialized in Distributed Systems and Terraform automation.",
        skills_ordered=list(reversed(ledger.core_skills)),
        experiences=[
            TailoredExperience(
                company=first_exp.company,
                title=first_exp.title,
                start_date=first_exp.start_date,
                end_date=first_exp.end_date,
                location=first_exp.location,
                bullets=reordered_bullets,
            )
        ],
    )

    changes = summarize_tailoring_changes(ledger, tailored)
    assert changes["headline_changed"] is True
    assert changes["summary_changed"] is True
    assert changes["skills_reordered"] is True
    assert changes["bullets_rewritten"] >= 1
    assert any("Headline tailored" in h or "Updated headline" in h for h in changes["highlights"])
    pair_key = (first_exp.company.strip().lower(), first_exp.title.strip().lower())
    assert changes["role_bullet_changes"][pair_key][0]["status"] == "edited"


def test_cover_letter_truth_grounding_and_multiformat_exports(tmp_path: Path) -> None:
    ledger = _load_example_ledger()
    cfg = load_config(root_dir=tmp_path)
    job = JobPosting(
        job_id="cl_test_99",
        title="Staff Platform Engineer",
        company="FinGrid",
        portal="greenhouse",
        job_url="https://example.com/jobs/cl",
        description="Looking for Python, PostgreSQL, Terraform, Distributed Systems.",
    )

    class _HallucinatingModels:
        def generate_content(self, model, contents, config):
            # Force unverified metric (999%) so truth-guard must fall back safely
            return SimpleNamespace(
                parsed=None,
                text=json.dumps(
                    {
                        "greeting": "Dear Hiring Team,",
                        "opening_paragraph": "Applying for Staff Platform Engineer at FinGrid.",
                        "impact_paragraph": "I boosted system throughput by 999% with synergy and rockstar delivery.",
                        "closing_paragraph": "Let us connect soon.",
                    }
                ),
            )

    tailored = tailor_resume(
        job=job,
        ledger=ledger,
        config=cfg,
        recommended_angle="Platform Reliability",
        client=SimpleNamespace(models=_HallucinatingModels()),
        render_files=False,
    )
    updated = generate_cover_letter(
        job=job,
        tailored=tailored,
        ledger=ledger,
        config=cfg,
        client=SimpleNamespace(models=_HallucinatingModels()),
        render_files=True,
    )

    assert updated.cover_letter_text
    assert "999%" not in updated.cover_letter_text
    assert ledger.full_name in updated.cover_letter_text
    assert Path(updated.cover_letter_docx_path).exists()
    reloaded = load_tailored_resume_artifact("cl_test_99", cfg)
    assert reloaded is not None
    assert reloaded.cover_letter_text == updated.cover_letter_text

    html_cl = render_cover_letter_html(updated, ledger)
    assert "FinGrid" in html_cl

    extra_docx = tmp_path / "extra_cl.docx"
    render_cover_letter_docx(updated, ledger, extra_docx)
    assert extra_docx.exists()

    if cfg.chrome_paths.executable_path:
        cl_pdf = tmp_path / "extra_cl.pdf"
        render_cover_letter_pdf(updated, ledger, cl_pdf, chrome_executable=cfg.chrome_paths.executable_path)
        assert cl_pdf.exists()
        assert cl_pdf.read_bytes().startswith(b"%PDF-")
