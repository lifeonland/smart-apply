"""Pydantic v2 data schemas for all Smart Apply architectural pillars."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class ApplicationStatus(str, Enum):
    """Lifecycle states of a discovered or submitted job application."""

    DISCOVERED = "discovered"
    FIT_REJECTED = "fit_rejected"
    FIT_PASSED = "fit_passed"
    TAILORED = "tailored"
    AWAITING_COPILOT = "awaiting_copilot"
    APPLIED = "applied"
    APPLY_FAILED = "apply_failed"
    OUTREACH_SENT = "outreach_sent"
    RECRUITER_REPLIED = "recruiter_replied"
    INTERVIEW = "interview"


class OutreachStatus(str, Enum):
    """Lifecycle states of a recruiter outreach item."""

    NONE = "none"
    DRAFT = "draft"
    AWAITING_COPILOT = "awaiting_copilot"
    SENT = "sent"
    REPLIED = "replied"
    INTERVIEW = "interview"


class VerifiedExperience(BaseModel):
    """Single verified work history entry from the candidate's Fact Ledger."""

    company: str
    title: str
    start_date: str
    end_date: str
    location: str = ""
    bullets: list[str] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)


class EducationEntry(BaseModel):
    """Verified academic degree or formal program."""

    institution: str
    degree: str
    field_of_study: str = ""
    graduation_date: str = ""
    honors: str = ""


class CompensationDefaults(BaseModel):
    """Candidate compensation floor and remote contracting preferences."""

    currency: str = "USD"
    min_annual: int = 0
    target_annual: int = 0
    hourly_contractor_min: int = 0
    accepts_b2b_eor: bool = True


class CandidatePreferences(BaseModel):
    """Target job criteria, exclusions, and work authorization profile."""

    target_roles: list[str] = Field(default_factory=list)
    target_locations: list[str] = Field(default_factory=lambda: ["Remote"])
    remote_only: bool = False
    excluded_keywords: list[str] = Field(default_factory=list)
    excluded_companies: list[str] = Field(default_factory=list)
    work_authorizations: list[str] = Field(default_factory=list)
    visa_sponsorship_required: bool = False
    notice_period_days: int = 30
    compensation: CompensationDefaults = Field(default_factory=CompensationDefaults)


class FactLedger(BaseModel):
    """Truth-grounded candidate record extracted from a single base resume."""

    full_name: str
    email: str = ""
    phone: str = ""
    location: str = ""
    linkedin_url: str = ""
    portfolio_url: str = ""
    headline: str = ""
    summary: str = ""
    core_skills: list[str] = Field(default_factory=list)
    domain_tags: list[str] = Field(default_factory=list)
    experiences: list[VerifiedExperience] = Field(default_factory=list)
    education: list[EducationEntry] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    verified_metrics: list[str] = Field(default_factory=list)
    preferences: CandidatePreferences = Field(default_factory=CandidatePreferences)
    raw_resume_text: str = ""
    source_filename: str = ""
    updated_at: str = Field(default_factory=utc_now_iso)


class QAEntry(BaseModel):
    """Learned screening question and candidate-approved answer."""

    question_pattern: str
    normalized_question: str
    answer: str
    category: str = "general"
    usage_count: int = 1
    last_used_at: str = Field(default_factory=utc_now_iso)
    auto_learned: bool = True


class QAMemory(BaseModel):
    """Persistent collection of reusable ATS/HR screening Q&A entries."""

    entries: list[QAEntry] = Field(default_factory=list)


class JobPosting(BaseModel):
    """Normalized job posting aggregated from local portals or remote feeds."""

    job_id: str
    title: str
    company: str
    location: str = "Remote"
    is_remote: bool = False
    portal: str
    job_url: str
    apply_url: str = ""
    description: str = ""
    posted_at: str = ""
    salary_text: str = ""
    employment_type: str = ""
    preferred_resume_format: Literal["pdf", "docx"] = "pdf"
    discovered_at: str = Field(default_factory=utc_now_iso)


class FitEvaluation(BaseModel):
    """Structured Culture, WLB, Work-Authorization & Role-Fit evaluation."""

    score: int = Field(ge=0, le=100)
    passed: bool
    role_fit_score: int = Field(ge=0, le=100)
    wlb_score: int = Field(ge=0, le=100)
    authorization_feasible: bool = True
    authorization_notes: str = ""
    compensation_alignment: Literal["above", "aligned", "below", "unspecified"] = "unspecified"
    positive_signals: list[str] = Field(default_factory=list)
    red_flags: list[str] = Field(default_factory=list)
    exclusion_triggers: list[str] = Field(default_factory=list)
    recommended_angle: str = "Impact & Delivery"
    reasoning: str = ""


class JDKeywordAnalysis(BaseModel):
    """Pass 1 ATS keyword and signal extraction output."""

    must_have_keywords: list[str] = Field(default_factory=list)
    nice_to_have_keywords: list[str] = Field(default_factory=list)
    role_domain: str = "General"
    preferred_format: Literal["pdf", "docx"] = "pdf"
    tone_notes: str = ""


class TailoredExperience(BaseModel):
    """Tailored experience block preserving verified employer, title, and dates."""

    company: str
    title: str
    start_date: str
    end_date: str
    location: str = ""
    bullets: list[str] = Field(default_factory=list)


class TailoredDraftPayload(BaseModel):
    """Structured LLM output for Pass 2 resume tailoring."""

    angle_label: str = "Impact & Delivery"
    headline: str
    summary: str
    skills_ordered: list[str] = Field(default_factory=list)
    experiences: list[TailoredExperience] = Field(default_factory=list)


class HallucinationReport(BaseModel):
    """Verification report from the deterministic Hallucination Guard."""

    passed: bool
    checked_metrics: list[str] = Field(default_factory=list)
    unverified_metrics: list[str] = Field(default_factory=list)
    unverified_companies: list[str] = Field(default_factory=list)
    unverified_dates: list[str] = Field(default_factory=list)
    unverified_titles: list[str] = Field(default_factory=list)
    slop_phrases_found: list[str] = Field(default_factory=list)
    violations: list[str] = Field(default_factory=list)


class TailoredResume(BaseModel):
    """Complete truth-grounded, ATS-scored tailored resume artifact."""

    target_job_id: str
    target_company: str
    target_title: str
    angle_label: str = "Impact & Delivery"
    headline: str
    summary: str
    skills_ordered: list[str] = Field(default_factory=list)
    experiences: list[TailoredExperience] = Field(default_factory=list)
    education: list[EducationEntry] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    keywords_matched: list[str] = Field(default_factory=list)
    keywords_missing: list[str] = Field(default_factory=list)
    ats_coverage_score: float = 0.0
    hallucination_check_passed: bool = False
    hallucination_report: HallucinationReport | None = None
    pdf_path: str = ""
    docx_path: str = ""
    selected_format: Literal["pdf", "docx"] = "pdf"
    markdown_preview: str = ""
    cover_letter_text: str = ""
    cover_letter_pdf_path: str = ""
    cover_letter_docx_path: str = ""


class ApplicationRecord(BaseModel):
    """Row schema persisted to output/applications_log.csv."""

    job_id: str
    timestamp: str = Field(default_factory=utc_now_iso)
    company: str
    title: str
    portal: str
    job_url: str
    fit_score: int = 0
    ats_score: float = 0.0
    resume_format: str = "pdf"
    resume_angle: str = "Impact & Delivery"
    resume_path: str = ""
    status: str = ApplicationStatus.DISCOVERED.value
    copilot_approved: bool = False
    outreach_status: str = OutreachStatus.NONE.value
    notes: str = ""


class ApplicationResult(BaseModel):
    """Result returned by the browser auto-applier."""

    success: bool
    status: str
    job_id: str
    company: str
    title: str
    questions_answered: dict[str, str] = Field(default_factory=dict)
    new_qa_learned: list[QAEntry] = Field(default_factory=list)
    screenshot_path: str = ""
    error_message: str = ""
    requires_human_review: bool = False


class OutreachDraft(BaseModel):
    """Recruiter bypass outreach bundle (LinkedIn note < 280 chars + cold email)."""

    outreach_id: str
    job_id: str
    company: str
    role_title: str
    contact_name: str = "Hiring Team"
    contact_title: str = "Technical Recruiter / Hiring Manager"
    contact_linkedin_url: str = ""
    contact_email: str = ""
    connection_note: str
    cold_email_subject: str
    cold_email_body: str
    angle_used: str = "Impact & Delivery"
    status: str = OutreachStatus.DRAFT.value
    created_at: str = Field(default_factory=utc_now_iso)
    sent_at: str = ""


class PipelineEvent(BaseModel):
    """Structured event logged during pipeline runs for UI/CLI streaming."""

    timestamp: str = Field(default_factory=utc_now_iso)
    stage: str
    level: Literal["INFO", "SUCCESS", "WARNING", "ERROR"] = "INFO"
    message: str
    job_id: str = ""
    progress: float | None = None
