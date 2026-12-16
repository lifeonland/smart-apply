"""Unit tests for cross-platform Chrome paths, QA Memory, deduplication, outreach limits, and telemetry."""

from __future__ import annotations

from pathlib import Path

from core.config import detect_chrome_paths, load_config
from core.discovery import deduplicate_jobs
from core.evaluator import check_hard_exclusions
from core.models import (
    ApplicationRecord,
    ApplicationStatus,
    FactLedger,
    JobPosting,
    OutreachStatus,
)
from core.onboarding import QAMemoryManager, extract_text_from_resume
from core.outreach import MAX_LINKEDIN_NOTE_CHARS, enforce_note_limit
from core.storage import compute_funnel_metrics, upsert_application_record
from core.tailor import render_ats_docx
from core.models import TailoredResume, TailoredExperience


def test_cross_platform_chrome_path_detection() -> None:
    fake_home = Path("/Users/tester")

    mac = detect_chrome_paths(system_name="Darwin", home_dir=fake_home, env={}, check_exists=False)
    assert "Google Chrome.app" in (mac.executable_path or "")
    assert "Library/Application Support/Google/Chrome" in (mac.user_data_dir or "")

    linux = detect_chrome_paths(system_name="Linux", home_dir=Path("/home/tester"), env={}, check_exists=False)
    assert linux.executable_path == "/usr/bin/google-chrome"
    assert linux.user_data_dir == "/home/tester/.config/google-chrome"

    win = detect_chrome_paths(
        system_name="Windows",
        home_dir=Path("C:/Users/tester"),
        env={"LOCALAPPDATA": r"C:\Users\tester\AppData\Local", "PROGRAMFILES": r"C:\Program Files"},
        check_exists=False,
    )
    assert "chrome.exe" in (win.executable_path or "").lower()
    assert "User Data" in (win.user_data_dir or "")


def test_qa_memory_learn_and_lookup(tmp_path: Path) -> None:
    cfg = load_config(root_dir=tmp_path)
    mgr = QAMemoryManager(cfg)
    mgr.learn_answer(
        "What is your current notice period in days?",
        "30 days",
        category="availability",
        auto_learned=True,
    )

    mgr_reloaded = QAMemoryManager(cfg)
    hit = mgr_reloaded.lookup("Please share your notice period in days")
    assert hit is not None
    assert hit.answer == "30 days"
    assert hit.usage_count >= 2


def test_strict_deduplication_against_applications_log(tmp_path: Path) -> None:
    cfg = load_config(root_dir=tmp_path)
    upsert_application_record(
        ApplicationRecord(
            job_id="id_existing_1",
            company="Acme Corp",
            title="Platform Engineer",
            portal="linkedin",
            job_url="https://linkedin.com/jobs/view/12345/",
            status=ApplicationStatus.APPLIED.value,
        ),
        cfg,
    )

    batch = [
        JobPosting(
            job_id="id_existing_1",
            title="Platform Engineer",
            company="Acme Corp",
            portal="linkedin",
            job_url="https://linkedin.com/jobs/view/12345",
        ),
        JobPosting(
            job_id="id_other_portal",
            title="Platform Engineer",
            company="Acme Corp",
            portal="indeed",
            job_url="https://indeed.com/viewjob?jk=999",
        ),
        JobPosting(
            job_id="id_fresh_1",
            title="Staff Operations Lead",
            company="Nova Health",
            portal="remotive",
            job_url="https://remotive.com/remote-jobs/nova-1",
        ),
    ]

    unique = deduplicate_jobs(batch, cfg)
    assert len(unique) == 1
    assert unique[0].job_id == "id_fresh_1"


def test_outreach_note_strictly_under_280_chars() -> None:
    long_note = (
        "Hi Sarah, I just applied for the Staff Platform Engineer role at FinScale. "
        "At my previous company I cut settlement latency by 42% across 1.8M daily transactions "
        "and supported 118% net revenue retention while leading distributed infrastructure across three time zones. "
        "Would love to connect and share how I can help your team scale!"
    )
    trimmed = enforce_note_limit(long_note)
    assert len(trimmed) <= MAX_LINKEDIN_NOTE_CHARS
    assert trimmed.endswith("...")


def test_telemetry_funnel_and_ab_angles(tmp_path: Path) -> None:
    cfg = load_config(root_dir=tmp_path)
    upsert_application_record(
        ApplicationRecord(
            job_id="j1",
            company="Alpha",
            title="Engineer",
            portal="remotive",
            job_url="https://example.com/1",
            fit_score=85,
            ats_score=91.0,
            resume_angle="Platform Scale",
            status=ApplicationStatus.RECRUITER_REPLIED.value,
            outreach_status=OutreachStatus.REPLIED.value,
        ),
        cfg,
    )
    upsert_application_record(
        ApplicationRecord(
            job_id="j2",
            company="Beta",
            title="Engineer",
            portal="linkedin",
            job_url="https://example.com/2",
            fit_score=80,
            ats_score=88.0,
            resume_angle="Revenue Impact",
            status=ApplicationStatus.APPLIED.value,
            outreach_status=OutreachStatus.SENT.value,
        ),
        cfg,
    )
    upsert_application_record(
        ApplicationRecord(
            job_id="j3",
            company="Gamma",
            title="SRE",
            portal="indeed",
            job_url="https://example.com/3",
            fit_score=40,
            status=ApplicationStatus.FIT_REJECTED.value,
        ),
        cfg,
    )

    metrics = compute_funnel_metrics(cfg)
    assert metrics["funnel"]["Discovered"] == 3
    assert metrics["funnel"]["Fit Passed"] == 2
    assert metrics["funnel"]["Applied"] == 2
    assert metrics["funnel"]["Recruiter Replied"] == 1
    angles = {row["resume_angle"]: row for row in metrics["ab_angles"]}
    assert angles["Platform Scale"]["reply_rate_pct"] == 100.0
    assert angles["Revenue Impact"]["reply_rate_pct"] == 0.0


def test_docx_onboarding_roundtrip_and_hard_exclusions(tmp_path: Path) -> None:
    import json

    example_path = Path(__file__).resolve().parent.parent / "profiles" / "fact_ledger.example.json"
    ledger = FactLedger.model_validate(json.loads(example_path.read_text(encoding="utf-8")))

    tailored = TailoredResume(
        target_job_id="demo1",
        target_company="Demo",
        target_title="Platform Lead",
        headline=ledger.headline,
        summary=ledger.summary,
        skills_ordered=ledger.core_skills,
        experiences=[
            TailoredExperience(
                company=e.company,
                title=e.title,
                start_date=e.start_date,
                end_date=e.end_date,
                location=e.location,
                bullets=e.bullets,
            )
            for e in ledger.experiences
        ],
    )
    docx_file = tmp_path / "sample.docx"
    render_ats_docx(tailored, ledger, docx_file)

    extracted = extract_text_from_resume(docx_file)
    assert "Aarav Sharma" in extracted
    assert "42%" in extracted

    blocked_job = JobPosting(
        job_id="bad1",
        title="SRE Lead",
        company="HustleCo",
        portal="indeed",
        job_url="https://example.com/bad",
        description="Requires 24/7 rotational shift and weekend paging.",
    )
    triggers = check_hard_exclusions(blocked_job, ledger)
    assert any("24/7 rotational shift" in t for t in triggers)


def test_gemini_fallback_on_503_unavailable() -> None:
    from types import SimpleNamespace
    from core.config import generate_with_fallback

    seen_models: list[str] = []

    class _FakeModels:
        def generate_content(self, model, contents, config=None):
            seen_models.append(model)
            if model == "gemini-3.8-flash":
                raise RuntimeError("503 UNAVAILABLE. This model is currently experiencing high demand.")
            return SimpleNamespace(text="OK")

    fake_client = SimpleNamespace(models=_FakeModels())
    resp = generate_with_fallback(
        fake_client,
        primary_model="gemini-3.8-flash",
        contents="ping",
        fallback_models=("gemini-3.5-flash-lite",),
    )
    assert resp.text == "OK"
    assert seen_models == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]


def test_expanded_portal_url_extraction_and_interleaving() -> None:
    from core.discovery import _extract_ats_company_from_url, _rank_and_interleave

    assert _extract_ats_company_from_url("https://apply.workable.com/acme-labs/j/123")[0] == "workable"
    assert _extract_ats_company_from_url("https://acme.myworkdayjobs.com/en-US/Careers/job/1")[0] == "workday"
    assert _extract_ats_company_from_url("https://www.instahyre.com/job-123-devops/")[0] == "instahyre"
    assert _extract_ats_company_from_url("https://wellfound.com/company/stripe/jobs/1")[0] == "wellfound"

    jobs = [
        JobPosting(job_id="1", title="Sales Rep", company="A", portal="himalayas", job_url="https://h/1"),
        JobPosting(job_id="2", title="Senior DevOps Engineer", company="B", portal="remoteok", job_url="https://r/2"),
        JobPosting(job_id="3", title="Cloud Platform Architect", company="C", portal="workable", job_url="https://w/3"),
    ]
    ranked = _rank_and_interleave(jobs, ["DevOps Engineer", "Cloud Architect"])
    assert ranked[0].job_id in {"2", "3"}
    assert ranked[-1].job_id == "1"


def test_fast_role_relevance_prefilter() -> None:
    import json
    from core.evaluator import has_minimal_role_relevance

    example_path = Path(__file__).resolve().parent.parent / "profiles" / "fact_ledger.example.json"
    ledger = FactLedger.model_validate(json.loads(example_path.read_text(encoding="utf-8")))

    off_domain = JobPosting(
        job_id="off1",
        title="Clinical Trial Nurse Coordinator",
        company="BioMed",
        portal="himalayas",
        job_url="https://example.com/off1",
        description="Manage Phase III clinical trials, IRB regulatory submissions, patient dosing schedules, and hospital site audits across oncology centers.",
    )
    relevant = JobPosting(
        job_id="rel1",
        title="Platform Engineering Manager",
        company="FinCore",
        portal="remoteok",
        job_url="https://example.com/rel1",
        description="Lead Python, PostgreSQL, and Terraform distributed systems architecture and SLA reliability.",
    )
    assert has_minimal_role_relevance(off_domain, ledger) is False
    assert has_minimal_role_relevance(relevant, ledger) is True


def test_ghost_and_closed_job_filtering() -> None:
    from core.discovery import filter_valid_live_jobs

    open_job = JobPosting(
        job_id="open1",
        title="Senior DevOps Engineer",
        company="ValidCo",
        portal="indeed",
        job_url="https://in.indeed.com/viewjob?jk=123",
        description="Build Kubernetes and Terraform pipelines on AWS.",
    )
    closed_job = JobPosting(
        job_id="closed1",
        title="Platform Architect",
        company="OldCo",
        portal="indeed",
        job_url="https://in.indeed.com/viewjob?jk=999",
        description="Sorry, this job is no longer accepting applications.",
    )
    filtered = filter_valid_live_jobs([open_job, closed_job], check_http=False)
    assert [j.job_id for j in filtered] == ["open1"]


def test_global_region_country_inference() -> None:
    from core.discovery import _infer_jobspy_country

    assert _infer_jobspy_country("Dublin, Ireland") == "Ireland"
    assert _infer_jobspy_country("Cork") == "Ireland"
    assert _infer_jobspy_country("London, UK") == "UK"
    assert _infer_jobspy_country("Amsterdam, Netherlands") == "Netherlands"
    assert _infer_jobspy_country("Prague, Czech Republic") == "Czech Republic"
    assert _infer_jobspy_country("Dubai, UAE") == "United Arab Emirates"
    assert _infer_jobspy_country("Sydney, Australia") == "Australia"
    assert _infer_jobspy_country("Bengaluru, India") == "India"
    assert _infer_jobspy_country("New York, NY") == "USA"

    # Verify non-tech domain heuristic angle adapts to candidate's profession
    from core.config import load_config
    from core.evaluator import heuristic_job_fit
    from core.models import CandidatePreferences

    healthcare_ledger = FactLedger(
        full_name="Aoife Byrne",
        location="Dublin, Ireland",
        headline="Clinical Operations Lead",
        domain_tags=["Healthcare Operations", "Hospital Administration"],
        core_skills=["Clinical Audit", "Patient Flow", "SOP Compliance"],
        preferences=CandidatePreferences(
            target_roles=["Clinical Operations Manager"],
            target_locations=["Dublin, Ireland"],
        ),
    )
    job = JobPosting(
        job_id="hc1",
        title="Clinical Operations Manager",
        company="Dublin Med",
        location="Dublin, Ireland",
        portal="indeed",
        job_url="https://ie.indeed.com/viewjob?jk=hc1",
        description="Lead Clinical Audit, Patient Flow, and SOP Compliance in Dublin.",
    )
    ev = heuristic_job_fit(job, healthcare_ledger, load_config())
    assert ev.recommended_angle == "Healthcare Operations"
    assert ev.passed is True


def test_search_preferences_persistence_and_receipt_stats(tmp_path: Path, monkeypatch) -> None:
    import json
    from core.config import load_config
    from core.models import CandidatePreferences, FitEvaluation
    from core.pipeline import discover_and_score_jobs

    env_file = tmp_path / ".env"
    env_file.write_text(
        "DEFAULT_MAX_JOBS=100\nSEARCH_INCLUDE_JOBSPY=true\nSEARCH_INCLUDE_REMOTE=false\nSEARCH_INCLUDE_XRAY=true\n",
        encoding="utf-8",
    )
    cfg = load_config(root_dir=tmp_path, env_path=env_file)
    assert cfg.default_max_jobs == 100
    assert cfg.search_include_jobspy is True
    assert cfg.search_include_remote is False
    assert cfg.search_include_xray is True

    fake_jobs = [
        JobPosting(
            job_id="r1",
            title="Operations Lead",
            company="NorthBridge",
            location="Dublin, Ireland",
            portal="indeed",
            job_url="https://ie.indeed.com/viewjob?jk=r1",
            description="Operations Lead managing fulfillment and KPI dashboards.",
        ),
        JobPosting(
            job_id="r1",  # duplicate inside batch to verify raw vs unique counts
            title="Operations Lead",
            company="NorthBridge",
            location="Dublin, Ireland",
            portal="indeed",
            job_url="https://ie.indeed.com/viewjob?jk=r1",
            description="Operations Lead managing fulfillment and KPI dashboards.",
        ),
    ]

    def _fake_discover_jobs(ledger, config, **kwargs):
        stats_out = kwargs.get("stats_out")
        if stats_out is not None:
            stats_out.update(
                {
                    "sources_checked": 3,
                    "raw_fetched": 2,
                    "unique_after_dedup": 1,
                    "selected_for_live_check": 1,
                    "closed_filtered": 0,
                    "live_jobs_returned": 1,
                    "per_source_counts": {"Indeed (Operations)": 2, "Linkedin (Operations)": 0},
                }
            )
        return [fake_jobs[0]]

    monkeypatch.setattr("core.pipeline.discover_jobs", _fake_discover_jobs)
    monkeypatch.setattr(
        "core.pipeline.evaluate_job_fit",
        lambda job, ledger, config: FitEvaluation(
            score=88,
            passed=True,
            role_fit_score=90,
            wlb_score=85,
            recommended_angle="Operations Impact",
            reasoning="Strong fit.",
        ),
    )

    ledger = FactLedger(
        full_name="Aoife Byrne",
        location="Dublin, Ireland",
        preferences=CandidatePreferences(target_roles=["Operations Lead"], target_locations=["Dublin, Ireland"]),
    )
    scored_cnt, passed = discover_and_score_jobs(config=cfg, ledger=ledger, max_jobs=100)
    assert scored_cnt == 1
    assert len(passed) == 1
    assert cfg.last_search_stats_path.exists()
    receipt = json.loads(cfg.last_search_stats_path.read_text(encoding="utf-8"))
    assert receipt["requested_max_jobs"] == 100
    assert receipt["raw_fetched"] == 2
    assert receipt["unique_after_dedup"] == 1
    assert receipt["fit_passed"] == 1
    assert receipt["per_source_counts"]["Indeed (Operations)"] == 2
