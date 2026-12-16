"""Isolated in-memory/tempdir Demo Mode sandbox for trying Smart Apply without an API key."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from core.config import ROOT_DIR, AppConfig, load_config
from core.models import (
    ApplicationRecord,
    ApplicationStatus,
    FactLedger,
    HallucinationReport,
    JobPosting,
    OutreachDraft,
    OutreachStatus,
    QAMemory,
    TailoredExperience,
    TailoredResume,
)
from core.storage import (
    save_fact_ledger,
    save_outreach_queue,
    save_qa_memory,
    upsert_application_record,
    upsert_discovered_jobs,
)
from core.tailor import build_markdown_preview


def get_or_create_demo_dir(existing_path: str | None = None) -> Path:
    """Return a temporary directory isolated from the user's workspace profiles/output."""
    if existing_path:
        p = Path(existing_path)
        if p.exists() and p.resolve() != ROOT_DIR.resolve():
            return p
    return Path(tempfile.mkdtemp(prefix="smartapply_demo_"))


def seed_demo_workspace(demo_root: Path, source_root: Path = ROOT_DIR) -> AppConfig:
    """Populate a temporary directory with realistic sample data without touching real user files."""
    if demo_root.resolve() == source_root.resolve():
        raise ValueError("Demo workspace must never point at the live project root directory.")

    cfg = load_config(root_dir=demo_root, env_path=demo_root / ".env.nonexistent")
    cfg.gemini_api_key = ""
    cfg.copilot_mode = True
    cfg.ensure_directories()

    # Seed only once per sandbox directory so edits inside Demo Mode persist during the session
    marker = demo_root / ".demo_seeded"
    if marker.exists():
        return cfg

    example_ledger_path = source_root / "profiles" / "fact_ledger.example.json"
    if example_ledger_path.exists():
        ledger = FactLedger.model_validate(
            json.loads(example_ledger_path.read_text(encoding="utf-8"))
        )
    else:
        ledger = FactLedger(
            full_name="Aarav Sharma",
            email="aarav.sharma@example.com",
            location="Bengaluru, India",
            headline="Senior Product & Platform Operations Lead | Distributed Systems & FinTech Growth",
            summary=(
                "Platform operations and product engineering leader with 7+ years scaling B2B FinTech workflows "
                "across APAC and global remote teams, reducing settlement latency by 42% and growing enterprise NRR to 118%."
            ),
            core_skills=["Distributed Systems", "Python", "SQL", "API Architecture", "PostgreSQL", "Terraform"],
            verified_metrics=["7+", "42%", "118%", "1.8M", "28", "48 minutes", "11 minutes", "14", "$240K", "6", "3", "99.95%"],
        )
    save_fact_ledger(ledger, cfg)

    example_qa_path = source_root / "profiles" / "qa_memory.example.json"
    if example_qa_path.exists():
        qa_mem = QAMemory.model_validate(
            json.loads(example_qa_path.read_text(encoding="utf-8"))
        )
        save_qa_memory(qa_mem, cfg)

    jobs = [
        JobPosting(
            job_id="demo_finflow_001",
            title="Staff Platform Operations Engineer",
            company="FinFlow Global",
            location="Remote (Global / B2B EOR)",
            is_remote=True,
            portal="greenhouse",
            job_url="https://boards.greenhouse.io/example/jobs/demo_finflow_001",
            apply_url="https://boards.greenhouse.io/example/jobs/demo_finflow_001#app",
            description=(
                "Seeking a Staff Platform Operations Engineer to own high-throughput Python & PostgreSQL "
                "reconciliation pipelines, Terraform cloud infrastructure, automated SLA alerting, and "
                "enterprise B2B onboarding across distributed teams."
            ),
            salary_text="$110,000 - $135,000 USD (Remote B2B / Deel)",
            employment_type="Full-time",
        ),
        JobPosting(
            job_id="demo_northstar_002",
            title="Technical Operations Lead - Payments",
            company="Northstar Cloud",
            location="Bengaluru, India (Hybrid)",
            is_remote=False,
            portal="linkedin",
            job_url="https://www.linkedin.com/jobs/view/demo_northstar_002",
            apply_url="https://www.linkedin.com/jobs/view/demo_northstar_002",
            description=(
                "Lead payment ledger reliability, incident management runbooks, SQL analytics, and "
                "API architecture for enterprise FinTech partners across APAC."
            ),
            salary_text="₹42L - ₹54L",
            employment_type="Full-time",
        ),
        JobPosting(
            job_id="demo_meridian_003",
            title="Solutions Architect (FinTech APIs)",
            company="Meridian Pay",
            location="Remote (APAC / EMEA)",
            is_remote=True,
            portal="himalayas",
            job_url="https://himalayas.app/jobs/demo_meridian_003",
            apply_url="https://meridianpay.example.com/careers/solutions-architect",
            description=(
                "Partner with Enterprise Sales and Compliance to architect B2B payment API integrations, "
                "reduce onboarding time, and drive net revenue retention."
            ),
            salary_text="$105,000 - $128,000 USD",
            employment_type="Full-time",
        ),
        JobPosting(
            job_id="demo_noc_004",
            title="24/7 Rotational NOC Support Analyst",
            company="LegacyOps Corp",
            location="On-site",
            is_remote=False,
            portal="indeed",
            job_url="https://www.indeed.com/viewjob?jk=demo_noc_004",
            apply_url="https://www.indeed.com/viewjob?jk=demo_noc_004",
            description="Mandatory 24/7 rotational shift and weekend on-call coverage for L1 ticketing.",
            salary_text="Unspecified",
            employment_type="Full-time",
        ),
    ]
    upsert_discovered_jobs(jobs, cfg)

    # Build one rich, strictly truth-grounded TailoredResume artifact for FinFlow Global
    base_exp_1 = ledger.experiences[0] if ledger.experiences else None
    base_exp_2 = ledger.experiences[1] if len(ledger.experiences) > 1 else None
    tailored_exps: list[TailoredExperience] = []
    if base_exp_1:
        tailored_exps.append(
            TailoredExperience(
                company=base_exp_1.company,
                title=base_exp_1.title,
                start_date=base_exp_1.start_date,
                end_date=base_exp_1.end_date,
                location=base_exp_1.location,
                bullets=[
                    "Architected high-throughput Python & PostgreSQL reconciliation pipelines, cutting settlement latency by 42% across 1.8M daily transactions.",
                    base_exp_1.bullets[2] if len(base_exp_1.bullets) > 2 else base_exp_1.bullets[0],
                    base_exp_1.bullets[1] if len(base_exp_1.bullets) > 1 else base_exp_1.bullets[0],
                ],
            )
        )
    if base_exp_2:
        tailored_exps.append(
            TailoredExperience(
                company=base_exp_2.company,
                title=base_exp_2.title,
                start_date=base_exp_2.start_date,
                end_date=base_exp_2.end_date,
                location=base_exp_2.location,
                bullets=list(base_exp_2.bullets),
            )
        )

    tailored = TailoredResume(
        target_job_id="demo_finflow_001",
        target_company="FinFlow Global",
        target_title="Staff Platform Operations Engineer",
        angle_label="Platform Reliability",
        headline="Staff Platform Operations Engineer | Python, PostgreSQL & Payments Reliability",
        summary=(
            "Platform operations and product engineering leader with 7+ years scaling B2B FinTech reconciliation "
            "pipelines in Python and PostgreSQL across distributed teams, cutting settlement latency by 42% and "
            "growing enterprise NRR to 118%."
        ),
        skills_ordered=[
            "Python",
            "PostgreSQL",
            "Terraform",
            "Distributed Systems",
            "Payments & Ledger Operations",
            "Incident Management",
            "API Architecture",
            "SQL",
            "Cross-Functional Leadership",
            "Product Strategy",
        ],
        experiences=tailored_exps,
        education=list(ledger.education),
        certifications=list(ledger.certifications),
        keywords_matched=["Python", "PostgreSQL", "Terraform", "Distributed Systems", "Reconciliation", "SLA", "B2B"],
        keywords_missing=["Kubernetes"],
        ats_coverage_score=91.5,
        hallucination_check_passed=True,
        hallucination_report=HallucinationReport(
            passed=True,
            checked_metrics=["7+", "42%", "1.8M", "118%", "28", "48 minutes", "11 minutes", "14", "$240K", "99.95%"],
        ),
        cover_letter_text=(
            "Dear FinFlow Global Hiring Team,\n\n"
            "I am excited to apply for the Staff Platform Operations Engineer role at FinFlow Global. "
            "At FinScale Payments, I redesigned high-throughput reconciliation pipelines in Python and PostgreSQL "
            "that cut settlement latency by 42% across 1.8M daily transactions, and built automated SLA alerting "
            "that lowered P1 mean-time-to-resolution from 48 minutes to 11 minutes.\n\n"
            "I would welcome the chance to bring this FinTech reliability and enterprise onboarding background "
            "to FinFlow Global's distributed platform team.\n\n"
            "Best regards,\nAarav Sharma"
        ),
    )
    tailored.markdown_preview = build_markdown_preview(tailored, ledger)
    (cfg.resumes_dir / f"{tailored.target_job_id}.json").write_text(
        tailored.model_dump_json(indent=2),
        encoding="utf-8",
    )

    sample_records = [
        ApplicationRecord(
            job_id="demo_finflow_001",
            company="FinFlow Global",
            title="Staff Platform Operations Engineer",
            portal="greenhouse",
            job_url="https://boards.greenhouse.io/example/jobs/demo_finflow_001",
            fit_score=93,
            ats_score=91.5,
            resume_format="pdf",
            resume_angle="Platform Reliability",
            resume_path=str(cfg.resumes_dir / "demo_finflow_001.json"),
            status=ApplicationStatus.TAILORED.value,
            notes="Strong match: Python/PostgreSQL reconciliation + B2B EOR remote support.",
        ),
        ApplicationRecord(
            job_id="demo_northstar_002",
            company="Northstar Cloud",
            title="Technical Operations Lead - Payments",
            portal="linkedin",
            job_url="https://www.linkedin.com/jobs/view/demo_northstar_002",
            fit_score=87,
            ats_score=88.0,
            resume_format="pdf",
            resume_angle="Impact & Delivery",
            status=ApplicationStatus.RECRUITER_REPLIED.value,
            copilot_approved=True,
            outreach_status=OutreachStatus.REPLIED.value,
            notes="Recruiter replied to LinkedIn note; intro call scheduled.",
        ),
        ApplicationRecord(
            job_id="demo_meridian_003",
            company="Meridian Pay",
            title="Solutions Architect (FinTech APIs)",
            portal="himalayas",
            job_url="https://himalayas.app/jobs/demo_meridian_003",
            fit_score=84,
            ats_score=86.0,
            resume_format="pdf",
            resume_angle="Impact & Delivery",
            status=ApplicationStatus.INTERVIEW.value,
            copilot_approved=True,
            outreach_status=OutreachStatus.INTERVIEW.value,
            notes="Strong B2B onboarding & 118% NRR alignment.",
        ),
        ApplicationRecord(
            job_id="demo_scaleledger_005",
            company="ScaleLedger",
            title="Principal Reliability Engineer",
            portal="lever",
            job_url="https://jobs.lever.co/example/demo_scaleledger_005",
            fit_score=81,
            ats_score=87.5,
            resume_format="pdf",
            resume_angle="Platform Reliability",
            status=ApplicationStatus.APPLIED.value,
            copilot_approved=True,
            outreach_status=OutreachStatus.DRAFT.value,
            notes="Applied via Co-Pilot verification; outreach queued.",
        ),
        ApplicationRecord(
            job_id="demo_noc_004",
            company="LegacyOps Corp",
            title="24/7 Rotational NOC Support Analyst",
            portal="indeed",
            job_url="https://www.indeed.com/viewjob?jk=demo_noc_004",
            fit_score=22,
            status=ApplicationStatus.FIT_REJECTED.value,
            notes="Excluded keyword triggered: 24/7 rotational shift.",
        ),
    ]
    for rec in sample_records:
        upsert_application_record(rec, cfg)

    outreach_drafts = [
        OutreachDraft(
            outreach_id="demo_out_001",
            job_id="demo_finflow_001",
            company="FinFlow Global",
            role_title="Staff Platform Operations Engineer",
            contact_name="Maya Chen",
            contact_title="Senior Technical Recruiter",
            connection_note=(
                "Hi Maya, applied for Staff Platform Ops at FinFlow Global. At FinScale Payments I cut "
                "reconciliation latency 42% across 1.8M daily txns & lowered MTTR from 48m to 11m. "
                "Would love to connect!"
            ),
            cold_email_subject="Staff Platform Operations Engineer — 42% lower reconciliation latency",
            cold_email_body=(
                "Hi Maya,\n\n"
                "I recently submitted my application for the Staff Platform Operations Engineer role at FinFlow Global.\n\n"
                "At FinScale Payments, I redesigned our Python/PostgreSQL reconciliation pipelines (cutting latency 42% "
                "across 1.8M daily transactions) and reduced P1 MTTR from 48 minutes to 11 minutes.\n\n"
                "Happy to share any extra details — thanks for your time!\n"
                "Aarav Sharma"
            ),
            angle_used="Platform Reliability",
            status=OutreachStatus.DRAFT.value,
        ),
        OutreachDraft(
            outreach_id="demo_out_002",
            job_id="demo_scaleledger_005",
            company="ScaleLedger",
            role_title="Principal Reliability Engineer",
            contact_name="Hiring Team",
            contact_title="Engineering Hiring Manager",
            connection_note=(
                "Hi! Applied for Principal Reliability Engineer at ScaleLedger — led migration of 14 services "
                "saving $240K/yr at 99.95% uptime. Excited to connect."
            ),
            cold_email_subject="Principal Reliability Engineer — $240K cloud savings & 99.95% uptime",
            cold_email_body=(
                "Hello ScaleLedger Team,\n\n"
                "I applied for the Principal Reliability Engineer opening and wanted to reach out directly. "
                "Previously I led a 14-service container migration saving $240K annually at 99.95% API uptime.\n\n"
                "Best,\nAarav Sharma"
            ),
            angle_used="Platform Reliability",
            status=OutreachStatus.DRAFT.value,
        ),
    ]
    save_outreach_queue(outreach_drafts, cfg)

    marker.write_text("seeded\n", encoding="utf-8")
    return cfg
