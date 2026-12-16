"""Pillar 5B: Recruiter Bypass Discovery & Sub-280-Char Metric-Backed Outreach."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import smtplib
from email.message import EmailMessage
from urllib.parse import quote, quote_plus

from pydantic import BaseModel, Field

from core.applier import _create_browser_session, _create_browser_use_llm
from core.config import AppConfig, generate_with_fallback, get_gemini_client
from core.models import (
    ApplicationStatus,
    FactLedger,
    JobPosting,
    OutreachDraft,
    OutreachStatus,
    TailoredResume,
    utc_now_iso,
)
from core.storage import load_applications_log, save_applications_log, upsert_outreach_draft

logger = logging.getLogger(__name__)

MAX_LINKEDIN_NOTE_CHARS = 280


class _OutreachLLMOutput(BaseModel):
    connection_note: str = Field(description="LinkedIn connection note strictly <= 280 characters.")
    cold_email_subject: str
    cold_email_body: str


def enforce_note_limit(note: str, max_chars: int = MAX_LINKEDIN_NOTE_CHARS) -> str:
    """Guarantee a LinkedIn connection note never exceeds 280 characters."""
    cleaned = " ".join((note or "").split()).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    trimmed = cleaned[: max_chars - 3].rsplit(" ", 1)[0].rstrip(",;:-")
    if not trimmed:
        trimmed = cleaned[: max_chars - 3]
    return f"{trimmed}..."


def build_linkedin_recruiter_search_url(company: str, role_title: str = "") -> str:
    """Construct a targeted LinkedIn people search URL for Technical Recruiters / Hiring Managers."""
    query = f'"{company}" ("Technical Recruiter" OR "Talent Acquisition" OR "Hiring Manager" OR "Recruiter")'
    if role_title:
        domain_word = role_title.split()[0]
        query = f'"{company}" ("Recruiter" OR "Talent Acquisition" OR "{domain_word} Manager")'
    return f"https://www.linkedin.com/search/results/people/?keywords={quote_plus(query)}"


async def find_recruiter_via_browser_async(
    company: str,
    role_title: str,
    config: AppConfig,
) -> dict[str, str]:
    """Use the authenticated Chrome session via browser-use to locate a recruiter or hiring manager."""
    search_url = build_linkedin_recruiter_search_url(company, role_title)
    try:
        from browser_use import Agent  # type: ignore

        llm = _create_browser_use_llm(config)
        browser = _create_browser_session(config)
        task = f"""
Open {search_url} in the authenticated browser.
Locate the most relevant Technical Recruiter, Talent Acquisition Partner, or Hiring Manager at "{company}" for "{role_title}".
Return ONLY a JSON object with keys: `contact_name`, `contact_title`, `contact_linkedin_url`.
Do NOT click Connect or send any message yet.
"""
        agent = Agent(task=task, llm=llm, browser=browser)
        history = await agent.run(max_steps=12)
        text = str(history.final_result() if hasattr(history, "final_result") else history or "")
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            data = json.loads(text[start : end + 1])
            return {
                "contact_name": str(data.get("contact_name") or "Hiring Team"),
                "contact_title": str(data.get("contact_title") or "Technical Recruiter / Hiring Manager"),
                "contact_linkedin_url": str(data.get("contact_linkedin_url") or search_url),
            }
    except Exception as exc:
        logger.warning("Browser recruiter lookup fell back to search URL for %s: %s", company, exc)

    return {
        "contact_name": "Hiring Team",
        "contact_title": "Technical Recruiter / Hiring Manager",
        "contact_linkedin_url": search_url,
    }


def generate_outreach_draft(
    job: JobPosting,
    tailored: TailoredResume,
    ledger: FactLedger,
    config: AppConfig,
    contact_info: dict[str, str] | None = None,
    client=None,
) -> OutreachDraft:
    """Generate a sub-280-char metric-backed LinkedIn connection note and tailored cold-email draft."""
    gemini = client or get_gemini_client(config)
    contact = contact_info or {
        "contact_name": "Hiring Team",
        "contact_title": "Technical Recruiter / Hiring Manager",
        "contact_linkedin_url": build_linkedin_recruiter_search_url(job.company, job.title),
        "contact_email": "",
    }

    verified_bullets = []
    for exp in tailored.experiences[:2]:
        verified_bullets.extend(exp.bullets[:2])

    prompt = f"""
Write high-conversion, zero-fluff recruiter outreach for a candidate who just applied to {job.title} at {job.company}.

STRICT REQUIREMENTS:
1. `connection_note`: MUST be strictly under 280 characters (target 220-265 chars). Include:
   - Role applied to ({job.title})
   - 1 concrete verified metric from the bullets below
   - Polite, direct CTA (no clichés like "synergy", "rockstar", or "hope this finds you well").
2. `cold_email_subject`: Specific, scannable subject line referencing the role and strongest verified outcome.
3. `cold_email_body`: 90-130 words, referencing 1-2 verified metrics from the candidate's Fact Ledger, why their background aligns with {job.company}, and a crisp 15-min intro offer.

CANDIDATE:
- Name: {ledger.full_name}
- Headline: {tailored.headline}
- Verified Metrics: {", ".join(ledger.verified_metrics[:8])}
- Verified Top Bullets: {verified_bullets}
- Recipient: {contact.get("contact_name", "Hiring Team")} ({contact.get("contact_title", "Hiring Manager")})
"""
    response = generate_with_fallback(
        gemini,
        config.gemini_model,
        prompt,
        config={
            "response_mime_type": "application/json",
            "response_schema": _OutreachLLMOutput,
            "temperature": 0.25,
        },
    )

    if getattr(response, "parsed", None) is not None:
        out = _OutreachLLMOutput.model_validate(response.parsed)
    else:
        out = _OutreachLLMOutput.model_validate_json(response.text)

    note_capped = enforce_note_limit(out.connection_note, MAX_LINKEDIN_NOTE_CHARS)
    outreach_id = hashlib.sha256(f"{job.job_id}|{job.company}|{utc_now_iso()}".encode("utf-8")).hexdigest()[:12]

    draft = OutreachDraft(
        outreach_id=outreach_id,
        job_id=job.job_id,
        company=job.company,
        role_title=job.title,
        contact_name=contact.get("contact_name") or "Hiring Team",
        contact_title=contact.get("contact_title") or "Technical Recruiter / Hiring Manager",
        contact_linkedin_url=contact.get("contact_linkedin_url")
        or build_linkedin_recruiter_search_url(job.company, job.title),
        contact_email=contact.get("contact_email") or "",
        connection_note=note_capped,
        cold_email_subject=out.cold_email_subject.strip(),
        cold_email_body=out.cold_email_body.strip(),
        angle_used=tailored.angle_label,
        status=(
            OutreachStatus.AWAITING_COPILOT.value
            if config.copilot_mode
            else OutreachStatus.DRAFT.value
        ),
    )
    upsert_outreach_draft(draft, config)
    return draft


async def send_linkedin_outreach_async(
    draft: OutreachDraft,
    config: AppConfig,
) -> OutreachDraft:
    """Open the recruiter's LinkedIn profile and send/prepare the <280-char connection note."""
    note = enforce_note_limit(draft.connection_note, MAX_LINKEDIN_NOTE_CHARS)
    from browser_use import Agent  # type: ignore

    llm = _create_browser_use_llm(config)
    browser = _create_browser_session(config)
    action_rule = (
        "CO-PILOT MODE: Click Connect -> Add a note, paste the note text, and STOP BEFORE clicking Send so the user can verify."
        if config.copilot_mode
        else "AUTO-PILOT MODE: Click Connect -> Add a note, paste the note text, and click Send."
    )
    task = f"""
Navigate to: {draft.contact_linkedin_url}
If this is a search results page, open the top matching Recruiter or Hiring Manager profile at {draft.company}.
Note text ({len(note)} chars):
\"\"\"{note}\"\"\"

{action_rule}
"""
    agent = Agent(task=task, llm=llm, browser=browser)
    await agent.run(max_steps=15)

    draft.status = (
        OutreachStatus.AWAITING_COPILOT.value
        if config.copilot_mode
        else OutreachStatus.SENT.value
    )
    if not config.copilot_mode:
        draft.sent_at = utc_now_iso()
    upsert_outreach_draft(draft, config)
    return draft


def send_linkedin_outreach(draft: OutreachDraft, config: AppConfig) -> OutreachDraft:
    """Synchronous wrapper for ``send_linkedin_outreach_async``."""
    return asyncio.run(send_linkedin_outreach_async(draft, config))


def build_mailto_url(to_email: str, subject: str, body: str) -> str:
    """Build a pre-filled ``mailto:`` URL for any local mail client."""
    recipient = quote((to_email or "").strip())
    return f"mailto:{recipient}?subject={quote(subject or '')}&body={quote(body or '')}"


def build_gmail_compose_url(to_email: str, subject: str, body: str) -> str:
    """Build a pre-filled Gmail web compose URL."""
    return (
        "https://mail.google.com/mail/?view=cm&fs=1"
        f"&to={quote_plus((to_email or '').strip())}"
        f"&su={quote_plus(subject or '')}"
        f"&body={quote_plus(body or '')}"
    )


def send_cold_email_via_smtp(
    draft: OutreachDraft,
    config: AppConfig,
    from_email: str = "",
) -> OutreachDraft:
    """Send the tailored cold email directly via configured SMTP and sync outreach telemetry."""
    to_addr = (draft.contact_email or "").strip()
    if not to_addr:
        raise ValueError("Recruiter contact_email is required before sending via SMTP.")
    if not config.smtp_configured:
        raise ValueError(
            "SMTP settings are not configured. Add SMTP host, user, and app password in Home -> Settings & AI."
        )

    sender = (from_email or config.smtp_from_email or config.smtp_user).strip()
    msg = EmailMessage()
    msg["Subject"] = draft.cold_email_subject.strip()
    msg["From"] = sender
    msg["To"] = to_addr
    msg.set_content(draft.cold_email_body.strip())

    if int(config.smtp_port) == 465:
        with smtplib.SMTP_SSL(config.smtp_host, int(config.smtp_port), timeout=20) as smtp:
            smtp.login(config.smtp_user, config.smtp_password)
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(config.smtp_host, int(config.smtp_port), timeout=20) as smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.ehlo()
            smtp.login(config.smtp_user, config.smtp_password)
            smtp.send_message(msg)

    draft.status = OutreachStatus.SENT.value
    draft.sent_at = utc_now_iso()
    upsert_outreach_draft(draft, config)

    apps_df = load_applications_log(config)
    if not apps_df.empty and draft.job_id in set(apps_df["job_id"].astype(str)):
        row_idx = apps_df.index[apps_df["job_id"].astype(str) == draft.job_id][0]
        apps_df.at[row_idx, "outreach_status"] = OutreachStatus.SENT.value
        cur_status = str(apps_df.at[row_idx, "status"])
        if cur_status not in {
            ApplicationStatus.RECRUITER_REPLIED.value,
            ApplicationStatus.INTERVIEW.value,
        }:
            apps_df.at[row_idx, "status"] = ApplicationStatus.OUTREACH_SENT.value
        save_applications_log(apps_df, config)

    return draft
