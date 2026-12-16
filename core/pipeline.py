"""End-to-end orchestrator connecting Discovery, Fit Gate, Tailor, Apply, and Outreach."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
import json
from typing import Any, Callable

from core.applier import apply_to_job, select_resume_file
from core.config import AppConfig
from core.discovery import discover_jobs
from core.evaluator import evaluate_job_fit
from core.models import (
    ApplicationRecord,
    ApplicationResult,
    ApplicationStatus,
    FactLedger,
    FitEvaluation,
    JobPosting,
    OutreachDraft,
    OutreachStatus,
    PipelineEvent,
    TailoredResume,
    utc_now_iso,
)
from core.onboarding import QAMemoryManager
from core.outreach import generate_outreach_draft
from core.storage import (
    append_pipeline_event,
    count_todays_applications,
    load_fact_ledger,
    upsert_application_record,
    upsert_discovered_jobs,
)
from core.tailor import tailor_resume

EventCallback = Callable[[PipelineEvent], None]


@dataclass
class PipelineItemResult:
    """Per-job artifacts produced during a pipeline run."""

    job: JobPosting
    evaluation: FitEvaluation
    tailored: TailoredResume | None = None
    outreach: OutreachDraft | None = None
    status: str = ApplicationStatus.DISCOVERED.value
    error: str = ""


@dataclass
class PipelineSummary:
    """Aggregate summary of a discovery-to-outreach pipeline run."""

    discovered_count: int = 0
    fit_passed_count: int = 0
    tailored_count: int = 0
    applied_count: int = 0
    awaiting_copilot_count: int = 0
    outreach_generated_count: int = 0
    items: list[PipelineItemResult] = field(default_factory=list)


def _emit(
    config: AppConfig,
    stage: str,
    message: str,
    level: str = "INFO",
    job_id: str = "",
    progress: float | None = None,
    on_event: EventCallback | None = None,
) -> None:
    evt = PipelineEvent(
        stage=stage,
        level=level,  # type: ignore[arg-type]
        message=message,
        job_id=job_id,
        progress=progress,
    )
    append_pipeline_event(evt, config)
    if on_event is not None:
        on_event(evt)


def discover_and_score_jobs(
    config: AppConfig,
    ledger: FactLedger,
    hours_old: int | None = None,
    max_jobs: int = 25,
    include_jobspy: bool = True,
    include_remote_apis: bool = True,
    include_ats_xray: bool = True,
    role_override: str = "",
    location_override: str = "",
    on_event: EventCallback | None = None,
) -> tuple[int, list[tuple[JobPosting, FitEvaluation]]]:
    """Fast Stage 1+2: Concurrently discover jobs across 15+ portals and score them in parallel."""
    effective_ledger = ledger
    if role_override.strip() or location_override.strip():
        effective_ledger = ledger.model_copy(deep=True)
        if role_override.strip():
            effective_ledger.preferences.target_roles = [
                r.strip() for r in role_override.split(",") if r.strip()
            ]
        if location_override.strip():
            effective_ledger.preferences.target_locations = [
                l.strip() for l in location_override.split(",") if l.strip()
            ]

    _emit(
        config,
        "discovery",
        "Searching job boards in parallel...",
        progress=0.05,
        on_event=on_event,
    )

    def _on_source_progress(source: str, found_count: int, done: int, total: int) -> None:
        pct = 0.06 + (done / max(1, total)) * 0.44
        _emit(
            config,
            "discovery",
            f"Checked {source} ({done}/{total}) — {found_count} roles",
            progress=round(pct, 3),
            on_event=on_event,
        )

    discovery_stats: dict[str, Any] = {}
    jobs = discover_jobs(
        effective_ledger,
        config,
        hours_old=hours_old,
        include_jobspy=include_jobspy,
        include_remote_apis=include_remote_apis,
        include_ats_xray=include_ats_xray,
        limit=max_jobs,
        on_progress=_on_source_progress,
        stats_out=discovery_stats,
    )
    if jobs:
        upsert_discovered_jobs(jobs, config)

    _emit(
        config,
        "discovery",
        f"Pulled {discovery_stats.get('raw_fetched', len(jobs))} raw roles -> {len(jobs)} new live jobs to score.",
        level="SUCCESS" if jobs else "WARNING",
        progress=0.52 if jobs else 1.0,
        on_event=on_event,
    )
    if not jobs:
        receipt = {
            "timestamp": utc_now_iso(),
            "requested_max_jobs": int(max_jobs),
            **discovery_stats,
            "scored_count": 0,
            "fit_passed": 0,
            "fit_rejected": 0,
        }
        config.last_search_stats_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
        return 0, []

    passed_pairs: list[tuple[JobPosting, FitEvaluation]] = []
    eval_done = 0
    total_jobs = len(jobs)

    def _eval_one(job: JobPosting) -> tuple[JobPosting, FitEvaluation | None, str]:
        try:
            ev = evaluate_job_fit(job, effective_ledger, config)
            return job, ev, ""
        except Exception as exc:
            return job, None, str(exc)

    with ThreadPoolExecutor(max_workers=min(6, total_jobs)) as pool:
        futures = [pool.submit(_eval_one, j) for j in jobs]
        for fut in as_completed(futures):
            eval_done += 1
            job, evaluation, err = fut.result()
            pct = 0.52 + (eval_done / total_jobs) * 0.48
            if evaluation is None:
                _emit(
                    config,
                    "evaluate",
                    f"Skipped {job.company}: {err[:90]}",
                    level="ERROR",
                    job_id=job.job_id,
                    progress=round(pct, 3),
                    on_event=on_event,
                )
                continue

            if not evaluation.passed:
                upsert_application_record(
                    ApplicationRecord(
                        job_id=job.job_id,
                        company=job.company,
                        title=job.title,
                        portal=job.portal,
                        job_url=job.job_url,
                        fit_score=evaluation.score,
                        status=ApplicationStatus.FIT_REJECTED.value,
                        notes=evaluation.reasoning[:240],
                    ),
                    config,
                )
                _emit(
                    config,
                    "evaluate",
                    f"Scored ({eval_done}/{total_jobs}): Skipped {job.title} @ {job.company} ({evaluation.score}%)",
                    level="WARNING",
                    job_id=job.job_id,
                    progress=round(pct, 3),
                    on_event=on_event,
                )
            else:
                passed_pairs.append((job, evaluation))
                upsert_application_record(
                    ApplicationRecord(
                        job_id=job.job_id,
                        company=job.company,
                        title=job.title,
                        portal=job.portal,
                        job_url=job.job_url,
                        fit_score=evaluation.score,
                        resume_angle=evaluation.recommended_angle,
                        status=ApplicationStatus.FIT_PASSED.value,
                        notes=evaluation.reasoning[:200],
                    ),
                    config,
                )
                _emit(
                    config,
                    "evaluate",
                    f"Scored ({eval_done}/{total_jobs}): Match {evaluation.score}% — {job.title} @ {job.company}",
                    level="SUCCESS",
                    job_id=job.job_id,
                    progress=round(pct, 3),
                    on_event=on_event,
                )

    passed_pairs.sort(key=lambda pair: pair[1].score, reverse=True)
    receipt = {
        "timestamp": utc_now_iso(),
        "requested_max_jobs": int(max_jobs),
        **discovery_stats,
        "scored_count": eval_done,
        "fit_passed": len(passed_pairs),
        "fit_rejected": max(0, eval_done - len(passed_pairs)),
    }
    config.last_search_stats_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    return len(jobs), passed_pairs


def tailor_and_draft_job(
    job: JobPosting,
    ledger: FactLedger,
    config: AppConfig,
    fit_score: int = 80,
    recommended_angle: str = "Impact & Delivery",
    reasoning: str = "",
    generate_outreach: bool = True,
) -> tuple[TailoredResume, OutreachDraft | None]:
    """Tailor a truth-grounded resume (.docx/.pdf) and recruiter outreach for one job."""
    tailored = tailor_resume(
        job=job,
        ledger=ledger,
        config=config,
        recommended_angle=recommended_angle,
    )
    outreach_draft: OutreachDraft | None = None
    if generate_outreach:
        try:
            outreach_draft = generate_outreach_draft(job, tailored, ledger, config)
        except Exception:
            outreach_draft = None

    resume_file = select_resume_file(tailored)
    upsert_application_record(
        ApplicationRecord(
            job_id=job.job_id,
            company=job.company,
            title=job.title,
            portal=job.portal,
            job_url=job.job_url,
            fit_score=fit_score,
            ats_score=tailored.ats_coverage_score,
            resume_format=tailored.selected_format,
            resume_angle=tailored.angle_label,
            resume_path=resume_file,
            status=ApplicationStatus.TAILORED.value,
            copilot_approved=False,
            outreach_status=outreach_draft.status if outreach_draft else OutreachStatus.NONE.value,
            notes=reasoning[:200],
        ),
        config,
    )
    return tailored, outreach_draft


def apply_single_job(
    job: JobPosting,
    tailored: TailoredResume,
    ledger: FactLedger,
    config: AppConfig,
    fit_score: int = 80,
    outreach_status: str = OutreachStatus.NONE.value,
    notes: str = "",
    skip_delay: bool = False,
) -> ApplicationResult:
    """Run browser-use auto-fill/apply for one job and update applications_log.csv."""
    qa_manager = QAMemoryManager(config)
    res = apply_to_job(job, tailored, ledger, config, qa_manager=qa_manager, skip_delay=skip_delay)
    copilot_approved = res.status == ApplicationStatus.APPLIED.value and not config.copilot_mode
    upsert_application_record(
        ApplicationRecord(
            job_id=job.job_id,
            company=job.company,
            title=job.title,
            portal=job.portal,
            job_url=job.job_url,
            fit_score=fit_score,
            ats_score=tailored.ats_coverage_score,
            resume_format=tailored.selected_format,
            resume_angle=tailored.angle_label,
            resume_path=select_resume_file(tailored),
            status=res.status,
            copilot_approved=copilot_approved,
            outreach_status=outreach_status,
            notes=res.error_message or notes[:200],
        ),
        config,
    )
    return res


def run_pipeline(
    config: AppConfig,
    ledger: FactLedger | None = None,
    hours_old: int | None = None,
    max_jobs: int = 60,
    execute_apply: bool = True,
    generate_outreach: bool = True,
    include_jobspy: bool = True,
    include_remote_apis: bool = True,
    include_ats_xray: bool = True,
    role_override: str = "",
    location_override: str = "",
    on_event: EventCallback | None = None,
) -> PipelineSummary:
    """Run Pillars 2-5 with parallel discovery, evaluation, and tailoring plus strict daily caps."""
    active_ledger = ledger or load_fact_ledger(config)
    if active_ledger is None:
        raise ValueError("No Verified Fact Ledger found. Upload a resume in Setup or run `cli.py onboard` first.")

    summary = PipelineSummary()
    discovered_count, passed_pairs = discover_and_score_jobs(
        config=config,
        ledger=active_ledger,
        hours_old=hours_old,
        max_jobs=max_jobs,
        include_jobspy=include_jobspy,
        include_remote_apis=include_remote_apis,
        include_ats_xray=include_ats_xray,
        role_override=role_override,
        location_override=location_override,
        on_event=on_event,
    )
    summary.discovered_count = discovered_count
    summary.fit_passed_count = len(passed_pairs)

    if not passed_pairs:
        _emit(
            config,
            "discovery",
            f"Finished checking {discovered_count} jobs — 0 met your minimum match score ({config.min_fit_score}).",
            level="WARNING",
            progress=1.0,
            on_event=on_event,
        )
        return summary

    # Parallel Resume Tailoring & Outreach Drafting
    tailored_items: list[PipelineItemResult] = []
    tailor_done = 0
    total_passed = len(passed_pairs)

    def _tailor_worker(job: JobPosting, ev: FitEvaluation):
        try:
            t, o = tailor_and_draft_job(
                job=job,
                ledger=active_ledger,
                config=config,
                fit_score=ev.score,
                recommended_angle=ev.recommended_angle,
                reasoning=ev.reasoning,
                generate_outreach=generate_outreach,
            )
            return job, ev, t, o, ""
        except Exception as exc:
            return job, ev, None, None, str(exc)

    with ThreadPoolExecutor(max_workers=min(4, total_passed)) as pool:
        t_futures = [pool.submit(_tailor_worker, j, ev) for j, ev in passed_pairs]
        for fut in as_completed(t_futures):
            tailor_done += 1
            job, evaluation, tailored, outreach_draft, err = fut.result()
            pct = 0.65 + (tailor_done / total_passed) * (0.25 if execute_apply else 0.34)
            if tailored is None:
                _emit(
                    config,
                    "tailor",
                    f"Tailoring skipped for {job.company}: {err[:100]}",
                    level="ERROR",
                    job_id=job.job_id,
                    progress=round(pct, 3),
                    on_event=on_event,
                )
                continue

            summary.tailored_count += 1
            if outreach_draft is not None:
                summary.outreach_generated_count += 1

            tailored_items.append(
                PipelineItemResult(
                    job=job,
                    evaluation=evaluation,
                    tailored=tailored,
                    outreach=outreach_draft,
                    status=ApplicationStatus.TAILORED.value,
                )
            )
            _emit(
                config,
                "tailor",
                f"Tailored ({tailor_done}/{total_passed}): {job.title} @ {job.company} (ATS {tailored.ats_coverage_score}%)",
                level="SUCCESS",
                job_id=job.job_id,
                progress=round(pct, 3),
                on_event=on_event,
            )

    if execute_apply and tailored_items:
        total_apply = len(tailored_items)
        for idx, item in enumerate(tailored_items):
            assert item.tailored is not None
            pct = 0.90 + ((idx + 1) / total_apply) * 0.09
            if count_todays_applications(config) >= config.max_daily_applications:
                _emit(
                    config,
                    "apply",
                    f"Daily apply cap ({config.max_daily_applications}) reached.",
                    level="WARNING",
                    job_id=item.job.job_id,
                    progress=round(pct, 3),
                    on_event=on_event,
                )
                break

            _emit(
                config,
                "apply",
                f"Filling application ({idx + 1}/{total_apply}): {item.job.title} @ {item.job.company}...",
                job_id=item.job.job_id,
                progress=round(pct, 3),
                on_event=on_event,
            )
            res = apply_single_job(
                job=item.job,
                tailored=item.tailored,
                ledger=active_ledger,
                config=config,
                fit_score=item.evaluation.score,
                outreach_status=item.outreach.status if item.outreach else OutreachStatus.NONE.value,
                notes=item.evaluation.reasoning,
            )
            item.status = res.status
            item.error = res.error_message
            if item.status == ApplicationStatus.APPLIED.value:
                summary.applied_count += 1
            elif item.status == ApplicationStatus.AWAITING_COPILOT.value:
                summary.awaiting_copilot_count += 1

    summary.items.extend(tailored_items)
    _emit(
        config,
        "discovery",
        f"Finished! {summary.fit_passed_count} good matches · {summary.tailored_count} tailored resumes ready.",
        level="SUCCESS",
        progress=1.0,
        on_event=on_event,
    )
    return summary
