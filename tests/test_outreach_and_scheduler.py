"""Unit tests for Gmail/Mailto/SMTP outreach sending and daily schedule automation."""

from __future__ import annotations

import plistlib
from pathlib import Path

from core.config import load_config
from core.models import ApplicationRecord, ApplicationStatus, OutreachDraft, OutreachStatus
from core.outreach import (
    build_gmail_compose_url,
    build_mailto_url,
    send_cold_email_via_smtp,
)
from core.scheduler import (
    build_launchd_plist_bytes,
    build_schedule_spec,
    get_schedule_status,
    install_macos_launch_agent,
    remove_macos_launch_agent,
    upsert_crontab_line,
)
from core.storage import load_applications_log, upsert_application_record, upsert_outreach_draft


def test_gmail_and_mailto_url_builders() -> None:
    mailto = build_mailto_url("recruiter@acme.io", "Role Fit: Infra", "Hello team,\nMetrics: 42% latency cut.")
    assert mailto.startswith("mailto:recruiter%40acme.io?subject=")
    assert "Role%20Fit" in mailto

    gmail = build_gmail_compose_url("recruiter@acme.io", "Role Fit: Infra", "Hello team")
    assert gmail.startswith("https://mail.google.com/mail/?view=cm&fs=1")
    assert "recruiter%40acme.io" in gmail
    assert "su=Role+Fit" in gmail


def test_send_cold_email_via_smtp_updates_queue_and_applications(tmp_path: Path, monkeypatch) -> None:
    cfg = load_config(root_dir=tmp_path)
    cfg.smtp_host = "smtp.example.com"
    cfg.smtp_port = 587
    cfg.smtp_user = "candidate@example.com"
    cfg.smtp_password = "app-secret-password"
    cfg.smtp_from_email = "candidate@example.com"

    upsert_application_record(
        ApplicationRecord(
            job_id="job_smtp_1",
            company="AcmeCloud",
            title="Staff Platform Engineer",
            portal="greenhouse",
            job_url="https://example.com/job_smtp_1",
            status=ApplicationStatus.APPLIED.value,
        ),
        cfg,
    )

    draft = OutreachDraft(
        outreach_id="out_smtp_1",
        job_id="job_smtp_1",
        company="AcmeCloud",
        role_title="Staff Platform Engineer",
        contact_name="Priya",
        contact_email="priya@acmecloud.io",
        connection_note="Hi Priya, applied for Staff Platform Engineer — cut latency 42%.",
        cold_email_subject="Staff Platform Engineer — 42% latency reduction",
        cold_email_body="Hi Priya,\n\nI just applied and would love to connect briefly.",
    )
    upsert_outreach_draft(draft, cfg)

    sent_events: list[dict[str, str]] = []

    class _FakeSMTP:
        def __init__(self, host, port, timeout=20):
            self.host = host
            self.port = port

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def ehlo(self):
            pass

        def starttls(self):
            sent_events.append({"event": "starttls"})

        def login(self, user, password):
            sent_events.append({"event": "login", "user": user})

        def send_message(self, msg):
            sent_events.append({"event": "send", "to": str(msg["To"]), "subject": str(msg["Subject"])})

    monkeypatch.setattr("core.outreach.smtplib.SMTP", _FakeSMTP)

    updated = send_cold_email_via_smtp(draft, cfg)
    assert updated.status == OutreachStatus.SENT.value
    assert updated.sent_at
    assert {"event": "starttls"} in sent_events
    assert {"event": "send", "to": "priya@acmecloud.io", "subject": "Staff Platform Engineer — 42% latency reduction"} in sent_events

    apps_df = load_applications_log(cfg)
    assert apps_df.iloc[0]["outreach_status"] == OutreachStatus.SENT.value
    assert apps_df.iloc[0]["status"] == ApplicationStatus.OUTREACH_SENT.value


def test_scheduler_plist_and_crontab_helpers(tmp_path: Path) -> None:
    cfg = load_config(root_dir=tmp_path)
    spec = build_schedule_spec(cfg, hour=9, minute=15, max_jobs=50, hours_old=24, mode="dry-run")
    assert spec["cron_expression"] == "15 9 * * *"
    assert "--dry-run" in spec["cli_args"]
    assert "# SmartApplyDaily" in spec["cron_line"]

    plist_bytes = build_launchd_plist_bytes(cfg, hour=9, minute=15, max_jobs=50, hours_old=24, mode="autopilot")
    parsed = plistlib.loads(plist_bytes)
    assert parsed["Label"] == "com.smartapply.daily"
    assert parsed["StartCalendarInterval"] == {"Hour": 9, "Minute": 15}
    assert "--autopilot" in parsed["ProgramArguments"]

    fake_agents_dir = tmp_path / "LaunchAgents"
    installed_path = install_macos_launch_agent(
        cfg,
        hour=7,
        minute=45,
        max_jobs=60,
        hours_old=24,
        mode="copilot",
        launch_agents_dir=fake_agents_dir,
    )
    assert installed_path.exists()

    status = get_schedule_status(launch_agents_dir=fake_agents_dir)
    assert status["current_user"]
    assert status["launch_agent_installed"] is True
    assert status["launch_agent_details"]["hour"] == 7
    assert status["launch_agent_details"]["minute"] == 45

    assert remove_macos_launch_agent(launch_agents_dir=fake_agents_dir) is True
    assert not installed_path.exists()

    existing_cron = "0 1 * * * /usr/bin/backup.sh\n30 8 * * * old_smartapply # SmartApplyDaily\n"
    updated_cron = upsert_crontab_line(existing_cron, spec["cron_line"])
    assert updated_cron.count("# SmartApplyDaily") == 1
    assert "/usr/bin/backup.sh" in updated_cron


def test_browser_session_uses_chromium_dedicated_profile_and_honest_status(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    from types import SimpleNamespace
    from core.applier import _create_browser_session, apply_to_job_async
    from core.models import FactLedger, JobPosting, TailoredResume

    cfg = load_config(root_dir=tmp_path)
    cfg.gemini_api_key = "test-key"
    cfg.copilot_mode = False
    monkeypatch.delenv("CHROME_BROWSER_MODE", raising=False)

    created_kwargs: dict[str, object] = {}

    class _FakeBrowser:
        def __init__(self, **kwargs):
            created_kwargs.update(kwargs)

    monkeypatch.setattr("browser_use.Browser", _FakeBrowser)
    _create_browser_session(cfg)
    assert created_kwargs["kind"] == "chromium"
    assert "user_data_dir" in created_kwargs
    assert "captcha_solver" not in created_kwargs
    assert "profile" not in created_kwargs

    # Verify auto-pilot does NOT report APPLIED if agent returned unsubmitted/incomplete output
    resume_file = tmp_path / "resume.pdf"
    resume_file.write_bytes(b"%PDF-1.4 test")
    ledger = FactLedger(full_name="Test Candidate", email="cand@example.com")
    job = JobPosting(job_id="b1", title="Engineer", company="Acme", portal="greenhouse", job_url="https://example.com/j1")
    tailored = TailoredResume(
        target_job_id="b1",
        target_company="Acme",
        target_title="Engineer",
        headline="Engineer",
        summary="Summary",
        pdf_path=str(resume_file),
    )

    class _FakeAgent:
        def __init__(self, **kwargs):
            pass

        async def run(self, max_steps=30):
            return SimpleNamespace(final_result=lambda: '{"submitted": false, "awaiting_user_submit": false, "error": ""}')

    monkeypatch.setattr("browser_use.Agent", _FakeAgent)
    monkeypatch.setattr("core.applier._create_browser_use_llm", lambda c: object())
    monkeypatch.setattr("core.applier._create_browser_session", lambda c: object())
    cfg.human_delay_min_sec = 0
    cfg.human_delay_max_sec = 0

    result = asyncio.run(apply_to_job_async(job, tailored, ledger, cfg))
    assert result.status == ApplicationStatus.AWAITING_COPILOT.value
    assert result.requires_human_review is True
