"""Atomic local persistence for Fact Ledger, QA Memory, CSV logs, and telemetry."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from core.config import AppConfig
from core.models import (
    ApplicationRecord,
    ApplicationStatus,
    FactLedger,
    JobPosting,
    OutreachDraft,
    OutreachStatus,
    PipelineEvent,
    QAMemory,
)

_STORAGE_LOCK = threading.RLock()

APPLICATIONS_LOG_COLUMNS = [
    "job_id",
    "timestamp",
    "company",
    "title",
    "portal",
    "job_url",
    "fit_score",
    "ats_score",
    "resume_format",
    "resume_angle",
    "resume_path",
    "status",
    "copilot_approved",
    "outreach_status",
    "notes",
]


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def load_fact_ledger(config: AppConfig) -> FactLedger | None:
    """Load the user's verified Fact Ledger if present."""
    if not config.fact_ledger_path.exists():
        return None
    data = json.loads(config.fact_ledger_path.read_text(encoding="utf-8"))
    return FactLedger.model_validate(data)


def save_fact_ledger(ledger: FactLedger, config: AppConfig) -> Path:
    """Persist the verified Fact Ledger atomically to profiles/fact_ledger.json."""
    _atomic_write_text(config.fact_ledger_path, ledger.model_dump_json(indent=2))
    return config.fact_ledger_path


def load_qa_memory(config: AppConfig) -> QAMemory:
    """Load learned screening Q&A memory, initializing empty if missing."""
    if not config.qa_memory_path.exists():
        return QAMemory()
    data = json.loads(config.qa_memory_path.read_text(encoding="utf-8"))
    return QAMemory.model_validate(data)


def save_qa_memory(memory: QAMemory, config: AppConfig) -> Path:
    """Persist QA memory atomically to profiles/qa_memory.json."""
    _atomic_write_text(config.qa_memory_path, memory.model_dump_json(indent=2))
    return config.qa_memory_path


def ensure_applications_log(config: AppConfig) -> Path:
    """Create output/applications_log.csv with canonical headers if missing."""
    path = config.applications_log_path
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        df = pd.DataFrame(columns=APPLICATIONS_LOG_COLUMNS)
        df.to_csv(path, index=False)
    return path


_STRING_COLS = {
    "job_id": str,
    "timestamp": str,
    "company": str,
    "title": str,
    "portal": str,
    "job_url": str,
    "resume_format": str,
    "resume_angle": str,
    "resume_path": str,
    "status": str,
    "outreach_status": str,
    "notes": str,
}


def load_applications_log(config: AppConfig) -> pd.DataFrame:
    """Load output/applications_log.csv as a DataFrame with normalized columns."""
    path = ensure_applications_log(config)
    df = pd.read_csv(path, dtype=_STRING_COLS, keep_default_na=False)
    for col in APPLICATIONS_LOG_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    return df[APPLICATIONS_LOG_COLUMNS]


def save_applications_log(df: pd.DataFrame, config: AppConfig) -> Path:
    """Atomically write the applications log DataFrame to CSV."""
    path = config.applications_log_path
    path.parent.mkdir(parents=True, exist_ok=True)
    csv_text = df[APPLICATIONS_LOG_COLUMNS].to_csv(index=False)
    _atomic_write_text(path, csv_text)
    return path


def upsert_application_record(record: ApplicationRecord, config: AppConfig) -> None:
    """Insert or update an application record keyed by ``job_id``."""
    with _STORAGE_LOCK:
        df = load_applications_log(config)
        row = record.model_dump()
        if not df.empty and record.job_id in set(df["job_id"].astype(str)):
            idx = df.index[df["job_id"].astype(str) == record.job_id][0]
            for col, val in row.items():
                df.at[idx, col] = val
        else:
            df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
        save_applications_log(df, config)


def get_logged_job_keys(config: AppConfig) -> tuple[set[str], set[str], set[tuple[str, str]]]:
    """Return (job_ids, normalized_urls, (company_lower, title_lower)) from applications_log.csv."""
    df = load_applications_log(config)
    if df.empty:
        return set(), set(), set()

    job_ids = {str(v).strip() for v in df["job_id"].dropna() if str(v).strip()}
    urls = {str(v).strip().rstrip("/").lower() for v in df["job_url"].dropna() if str(v).strip()}
    signatures = {
        (str(c).strip().lower(), str(t).strip().lower())
        for c, t in zip(df["company"].fillna(""), df["title"].fillna(""))
        if str(c).strip() and str(t).strip()
    }
    return job_ids, urls, signatures


def count_todays_applications(config: AppConfig) -> int:
    """Count applications submitted today (UTC) toward MAX_DAILY_APPLICATIONS."""
    df = load_applications_log(config)
    if df.empty:
        return 0
    today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    submitted_statuses = {
        ApplicationStatus.APPLIED.value,
        ApplicationStatus.OUTREACH_SENT.value,
        ApplicationStatus.RECRUITER_REPLIED.value,
        ApplicationStatus.INTERVIEW.value,
    }
    mask = (
        df["timestamp"].astype(str).str.startswith(today_prefix)
        & df["status"].astype(str).isin(submitted_statuses)
    )
    return int(mask.sum())


def load_outreach_queue(config: AppConfig) -> list[OutreachDraft]:
    """Load persisted recruiter outreach drafts."""
    if not config.outreach_queue_path.exists():
        return []
    raw = json.loads(config.outreach_queue_path.read_text(encoding="utf-8"))
    return [OutreachDraft.model_validate(item) for item in raw]


def save_outreach_queue(drafts: list[OutreachDraft], config: AppConfig) -> Path:
    """Persist recruiter outreach drafts atomically."""
    payload = [d.model_dump() for d in drafts]
    _atomic_write_text(config.outreach_queue_path, json.dumps(payload, indent=2))
    return config.outreach_queue_path


def upsert_outreach_draft(draft: OutreachDraft, config: AppConfig) -> None:
    """Insert or update an outreach draft by ``outreach_id``."""
    with _STORAGE_LOCK:
        drafts = load_outreach_queue(config)
        updated = False
        for idx, existing in enumerate(drafts):
            if existing.outreach_id == draft.outreach_id or existing.job_id == draft.job_id:
                drafts[idx] = draft
                updated = True
                break
        if not updated:
            drafts.append(draft)
        save_outreach_queue(drafts, config)


def append_pipeline_event(event: PipelineEvent, config: AppConfig) -> None:
    """Append a structured pipeline event to output/pipeline_events.jsonl."""
    with _STORAGE_LOCK:
        config.events_log_path.parent.mkdir(parents=True, exist_ok=True)
        with config.events_log_path.open("a", encoding="utf-8") as handle:
            handle.write(event.model_dump_json() + "\n")


def load_pipeline_events(config: AppConfig, limit: int = 200) -> list[PipelineEvent]:
    """Read the most recent pipeline events."""
    if not config.events_log_path.exists():
        return []
    lines = config.events_log_path.read_text(encoding="utf-8").splitlines()
    events: list[PipelineEvent] = []
    for line in lines[-limit:]:
        if line.strip():
            events.append(PipelineEvent.model_validate_json(line))
    return events


def load_discovered_jobs(config: AppConfig) -> dict[str, JobPosting]:
    """Load persisted discovered JobPosting records keyed by job_id."""
    if not config.discovered_jobs_path.exists():
        return {}
    raw = json.loads(config.discovered_jobs_path.read_text(encoding="utf-8"))
    result: dict[str, JobPosting] = {}
    for item in raw:
        if isinstance(item, dict) and item.get("job_id"):
            jp = JobPosting.model_validate(item)
            if (jp.apply_url or "").strip().lower() in {"", "nan", "none", "null"}:
                jp.apply_url = jp.job_url
            result[str(item["job_id"])] = jp
    return result


def upsert_discovered_jobs(jobs: list[JobPosting], config: AppConfig) -> None:
    """Persist discovered JobPosting payloads atomically so cards/tailoring work across reloads."""
    with _STORAGE_LOCK:
        existing = load_discovered_jobs(config)
        for j in jobs:
            existing[j.job_id] = j
        payload = [j.model_dump() for j in existing.values()]
        _atomic_write_text(config.discovered_jobs_path, json.dumps(payload, indent=2))


def compute_funnel_metrics(config: AppConfig) -> dict[str, Any]:
    """Compute Callback Telemetry Funnel counts and resume-angle A/B stats."""
    df = load_applications_log(config)
    if df.empty:
        return {
            "funnel": {
                "Discovered": 0,
                "Fit Passed": 0,
                "Applied": 0,
                "Outreach Sent": 0,
                "Recruiter Replied": 0,
                "Interview": 0,
            },
            "tailored_count": 0,
            "rejected_count": 0,
            "ab_angles": [],
            "portals": [],
        }

    statuses = df["status"].astype(str).str.lower()
    outreach_statuses = df["outreach_status"].astype(str).str.lower()

    fit_passed_set = {
        ApplicationStatus.FIT_PASSED.value,
        ApplicationStatus.TAILORED.value,
        ApplicationStatus.AWAITING_COPILOT.value,
        ApplicationStatus.APPLIED.value,
        ApplicationStatus.OUTREACH_SENT.value,
        ApplicationStatus.RECRUITER_REPLIED.value,
        ApplicationStatus.INTERVIEW.value,
    }
    applied_set = {
        ApplicationStatus.APPLIED.value,
        ApplicationStatus.OUTREACH_SENT.value,
        ApplicationStatus.RECRUITER_REPLIED.value,
        ApplicationStatus.INTERVIEW.value,
    }
    outreach_sent_set = {
        OutreachStatus.SENT.value,
        OutreachStatus.REPLIED.value,
        OutreachStatus.INTERVIEW.value,
    }
    replied_set = {
        ApplicationStatus.RECRUITER_REPLIED.value,
        ApplicationStatus.INTERVIEW.value,
    }

    discovered_cnt = int(len(df))
    fit_passed_cnt = int(statuses.isin(fit_passed_set).sum())
    applied_cnt = int(statuses.isin(applied_set).sum())
    outreach_cnt = int(
        (statuses.isin({ApplicationStatus.OUTREACH_SENT.value, *replied_set}) | outreach_statuses.isin(outreach_sent_set)).sum()
    )
    replied_cnt = int(
        (statuses.isin(replied_set) | outreach_statuses.isin({OutreachStatus.REPLIED.value, OutreachStatus.INTERVIEW.value})).sum()
    )
    interview_cnt = int(
        ((statuses == ApplicationStatus.INTERVIEW.value) | (outreach_statuses == OutreachStatus.INTERVIEW.value)).sum()
    )

    # A/B tracking by resume_angle
    applied_df = df[statuses.isin(applied_set)].copy()
    ab_rows: list[dict[str, Any]] = []
    if not applied_df.empty:
        applied_df["resume_angle"] = applied_df["resume_angle"].fillna("Impact & Delivery").replace("", "Impact & Delivery")
        for angle, group in applied_df.groupby("resume_angle"):
            g_status = group["status"].astype(str).str.lower()
            g_out = group["outreach_status"].astype(str).str.lower()
            total = int(len(group))
            replies = int(
                (g_status.isin(replied_set) | g_out.isin({OutreachStatus.REPLIED.value, OutreachStatus.INTERVIEW.value})).sum()
            )
            interviews = int(
                ((g_status == ApplicationStatus.INTERVIEW.value) | (g_out == OutreachStatus.INTERVIEW.value)).sum()
            )
            ab_rows.append(
                {
                    "resume_angle": angle,
                    "applications": total,
                    "replies": replies,
                    "interviews": interviews,
                    "reply_rate_pct": round((replies / total) * 100.0, 1) if total else 0.0,
                }
            )

    portal_counts = (
        df["portal"].fillna("unknown").value_counts().reset_index().rename(columns={"portal": "portal", "count": "count"})
    )

    tailored_set = {
        ApplicationStatus.TAILORED.value,
        ApplicationStatus.AWAITING_COPILOT.value,
        ApplicationStatus.APPLIED.value,
        ApplicationStatus.OUTREACH_SENT.value,
        ApplicationStatus.RECRUITER_REPLIED.value,
        ApplicationStatus.INTERVIEW.value,
    }
    tailored_cnt = int(statuses.isin(tailored_set).sum())
    rejected_cnt = int((statuses == ApplicationStatus.FIT_REJECTED.value).sum())

    return {
        "funnel": {
            "Discovered": discovered_cnt,
            "Fit Passed": fit_passed_cnt,
            "Applied": applied_cnt,
            "Outreach Sent": outreach_cnt,
            "Recruiter Replied": replied_cnt,
            "Interview": interview_cnt,
        },
        "tailored_count": tailored_cnt,
        "rejected_count": rejected_cnt,
        "ab_angles": ab_rows,
        "portals": portal_counts.to_dict(orient="records"),
    }
