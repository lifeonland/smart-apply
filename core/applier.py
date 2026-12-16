"""Pillar 5A: Cross-Platform Persistent-Chrome Browser Auto-Applier via browser-use."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import subprocess
from pathlib import Path
from typing import Any

from core.config import AppConfig
from core.models import (
    ApplicationResult,
    ApplicationStatus,
    FactLedger,
    JobPosting,
    TailoredResume,
)
from core.onboarding import QAMemoryManager
from core.storage import count_todays_applications

logger = logging.getLogger(__name__)


def select_resume_file(tailored: TailoredResume) -> str:
    """Return the dynamically selected resume file path (.pdf or .docx)."""
    if tailored.selected_format == "docx" and tailored.docx_path:
        return tailored.docx_path
    if tailored.pdf_path:
        return tailored.pdf_path
    return tailored.docx_path


def _create_browser_use_llm(config: AppConfig) -> Any:
    """Instantiate browser-use's Google Gemini LLM adapter."""
    if not config.gemini_api_key or config.gemini_api_key == "your_gemini_api_key_here":
        raise ValueError("GEMINI_API_KEY is required to drive browser-use.")

    from browser_use import ChatGoogle

    return ChatGoogle(model=config.gemini_model, api_key=config.gemini_api_key)


def get_dedicated_chrome_profile_dir(config: AppConfig) -> Path:
    """Return Smart Apply's dedicated persistent Chrome profile directory."""
    profile_dir = config.output_dir / "chrome_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    return profile_dir


def launch_dedicated_chrome_for_login(
    config: AppConfig,
    start_url: str = "https://www.linkedin.com/login",
) -> None:
    """Open local Chrome with Smart Apply's dedicated profile so users can sign into job portals once."""
    chrome_bin = config.chrome_paths.executable_path
    if not chrome_bin or not Path(chrome_bin).exists():
        raise RuntimeError("Google Chrome executable was not found on this computer.")
    profile_dir = get_dedicated_chrome_profile_dir(config)
    subprocess.Popen(
        [chrome_bin, f"--user-data-dir={profile_dir}", start_url],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def _create_browser_session(config: AppConfig) -> Any:
    """Create a browser-use 1.0 persistent browser session using a dedicated Chrome profile dir."""
    chrome = config.chrome_paths
    from browser_use import Browser

    mode = (os.getenv("CHROME_BROWSER_MODE") or "dedicated").strip().lower()
    if mode == "attach":
        return Browser(
            kind="chrome",
            keep_alive=config.copilot_mode,
        )
    if mode == "copy_profile":
        kwargs: dict[str, Any] = {
            "kind": "chrome",
            "profile": chrome.profile_dir or "Default",
            "headless": False,
            "keep_alive": config.copilot_mode,
        }
        if chrome.executable_path:
            kwargs["executable_path"] = chrome.executable_path
        return Browser(**kwargs)

    dedicated_dir = get_dedicated_chrome_profile_dir(config)
    chromium_kwargs: dict[str, Any] = {
        "kind": "chromium",
        "user_data_dir": str(dedicated_dir),
        "headless": False,
        "keep_alive": config.copilot_mode,
    }
    if chrome.executable_path and Path(chrome.executable_path).exists():
        chromium_kwargs["executable_path"] = chrome.executable_path
    return Browser(**chromium_kwargs)


def _build_apply_task_prompt(
    job: JobPosting,
    ledger: FactLedger,
    resume_path: str,
    qa_manager: QAMemoryManager,
    copilot_mode: bool,
) -> str:
    qa_snippets = [
        f"- Q: {entry.question_pattern} => A: {entry.answer}"
        for entry in qa_manager.memory.entries[:25]
    ]
    qa_block = "\n".join(qa_snippets) if qa_snippets else "(None cached yet)"

    submit_instruction = (
        "CO-PILOT MODE IS ENABLED: Fill every field, upload the tailored resume, and answer all screening "
        "questions, then STOP on the final review/submit step WITHOUT clicking the final 'Submit Application' "
        "or 'Send' button. Report the exact questions you answered in JSON."
        if copilot_mode
        else "AUTO-PILOT MODE IS ENABLED: Fill every field, upload the tailored resume, answer all screening "
        "questions, and click the final 'Submit Application' button only if there is NO CAPTCHA or login wall."
    )

    raw_apply = (job.apply_url or "").strip()
    target_url = raw_apply if raw_apply.lower() not in {"", "nan", "none", "null"} else job.job_url

    return f"""
Apply to the following job posting using the candidate's verified profile and tailored resume.

TARGET URL: {target_url}
ROLE: {job.title} at {job.company}
RESUME FILE TO UPLOAD: {resume_path}

CANDIDATE PROFILE:
- Full Name: {ledger.full_name}
- Email: {ledger.email}
- Phone: {ledger.phone}
- Location: {ledger.location}
- LinkedIn: {ledger.linkedin_url}
- Portfolio: {ledger.portfolio_url}
- Work Authorizations: {", ".join(ledger.preferences.work_authorizations)}
- Visa Sponsorship Required: {"Yes" if ledger.preferences.visa_sponsorship_required else "No"}
- Notice Period (days): {ledger.preferences.notice_period_days}
- Accepts B2B/EOR: {"Yes" if ledger.preferences.compensation.accepts_b2b_eor else "No"}
- Compensation Target: {ledger.preferences.compensation.currency} {ledger.preferences.compensation.target_annual}

KNOWN SCREENING Q&A MEMORY:
{qa_block}

RULES:
1. Navigate directly to TARGET URL and act immediately via page clicks/inputs (do not run unnecessary CDP diagnostics).
2. Never solve or bypass a CAPTCHA, Cloudflare gate, or anti-bot verification. If encountered, stop immediately and return error in JSON.
3. Never fabricate credentials, work authorization, or experience.
4. {submit_instruction}
5. At the end, return a JSON object with keys:
   `submitted` (boolean), `awaiting_user_submit` (boolean), `questions_answered` (object mapping question -> answer), `error` (string or empty).
"""


async def apply_to_job_async(
    job: JobPosting,
    tailored: TailoredResume,
    ledger: FactLedger,
    config: AppConfig,
    qa_manager: QAMemoryManager | None = None,
    skip_delay: bool = False,
) -> ApplicationResult:
    """Autonomously fill and optionally submit a job application using browser-use."""
    todays_count = count_todays_applications(config)
    if todays_count >= config.max_daily_applications:
        return ApplicationResult(
            success=False,
            status=ApplicationStatus.APPLY_FAILED.value,
            job_id=job.job_id,
            company=job.company,
            title=job.title,
            error_message=(
                f"Daily application cap reached ({todays_count}/{config.max_daily_applications})."
            ),
        )

    resume_file = select_resume_file(tailored)
    if not resume_file or not Path(resume_file).exists():
        return ApplicationResult(
            success=False,
            status=ApplicationStatus.APPLY_FAILED.value,
            job_id=job.job_id,
            company=job.company,
            title=job.title,
            error_message="No tailored resume file (.pdf or .docx) was generated.",
        )

    qa = qa_manager or QAMemoryManager(config)

    # Human-paced delay only between batch applications (not blocking manual 1-click opens)
    if not skip_delay and config.human_delay_max_sec > 0:
        delay_sec = random.uniform(
            max(0, config.human_delay_min_sec),
            max(config.human_delay_min_sec, config.human_delay_max_sec),
        )
        if delay_sec > 0:
            await asyncio.sleep(min(delay_sec, 4.0) if config.copilot_mode else delay_sec)

    try:
        from browser_use import Agent  # type: ignore

        llm = _create_browser_use_llm(config)
        browser = _create_browser_session(config)
        task_prompt = _build_apply_task_prompt(
            job=job,
            ledger=ledger,
            resume_path=resume_file,
            qa_manager=qa,
            copilot_mode=config.copilot_mode,
        )

        agent = Agent(
            task=task_prompt,
            llm=llm,
            browser=browser,
            workspace=str(Path(resume_file).parent),
        )
        history = await agent.run(max_steps=18)
        final_text = ""
        if hasattr(history, "final_result"):
            final_text = str(history.final_result() or "")
        else:
            final_text = str(history or "")
    except Exception as exc:
        logger.exception("browser-use execution failed for %s: %s", job.job_id, exc)
        return ApplicationResult(
            success=False,
            status=ApplicationStatus.APPLY_FAILED.value,
            job_id=job.job_id,
            company=job.company,
            title=job.title,
            error_message=str(exc),
        )

    parsed: dict[str, Any] = {}
    try:
        start = final_text.find("{")
        end = final_text.rfind("}")
        if start != -1 and end > start:
            parsed = json.loads(final_text[start : end + 1])
    except Exception:
        parsed = {}

    questions_answered: dict[str, str] = {}
    learned_entries = []
    raw_qa = parsed.get("questions_answered") or {}
    if isinstance(raw_qa, dict):
        for q_text, ans_text in raw_qa.items():
            q_clean = str(q_text).strip()
            a_clean = str(ans_text).strip()
            if q_clean and a_clean:
                questions_answered[q_clean] = a_clean
                if qa.lookup(q_clean) is None:
                    learned_entries.append(
                        qa.learn_answer(q_clean, a_clean, category="ats_screening", auto_learned=True)
                    )

    if parsed.get("error"):
        return ApplicationResult(
            success=False,
            status=ApplicationStatus.APPLY_FAILED.value,
            job_id=job.job_id,
            company=job.company,
            title=job.title,
            questions_answered=questions_answered,
            new_qa_learned=learned_entries,
            error_message=str(parsed.get("error")),
        )

    if config.copilot_mode or parsed.get("awaiting_user_submit"):
        return ApplicationResult(
            success=True,
            status=ApplicationStatus.AWAITING_COPILOT.value,
            job_id=job.job_id,
            company=job.company,
            title=job.title,
            questions_answered=questions_answered,
            new_qa_learned=learned_entries,
            requires_human_review=True,
        )

    if not parsed.get("submitted"):
        return ApplicationResult(
            success=True,
            status=ApplicationStatus.AWAITING_COPILOT.value,
            job_id=job.job_id,
            company=job.company,
            title=job.title,
            questions_answered=questions_answered,
            new_qa_learned=learned_entries,
            requires_human_review=True,
            error_message="Browser session ended without confirming final submit; please verify in Chrome.",
        )

    return ApplicationResult(
        success=True,
        status=ApplicationStatus.APPLIED.value,
        job_id=job.job_id,
        company=job.company,
        title=job.title,
        questions_answered=questions_answered,
        new_qa_learned=learned_entries,
        requires_human_review=False,
    )


def apply_to_job(
    job: JobPosting,
    tailored: TailoredResume,
    ledger: FactLedger,
    config: AppConfig,
    qa_manager: QAMemoryManager | None = None,
    skip_delay: bool = False,
) -> ApplicationResult:
    """Synchronous wrapper for ``apply_to_job_async``."""
    return asyncio.run(
        apply_to_job_async(
            job=job,
            tailored=tailored,
            ledger=ledger,
            config=config,
            qa_manager=qa_manager,
            skip_delay=skip_delay,
        )
    )
