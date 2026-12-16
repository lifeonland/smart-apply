"""Headless & Cron-Ready CLI for Smart Apply (`uv run python cli.py ...`)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from core.config import load_config
from core.discovery import discover_jobs
from core.models import PipelineEvent
from core.onboarding import onboard_resume
from core.pipeline import run_pipeline
from core.storage import compute_funnel_metrics, load_fact_ledger


def _print_event(evt: PipelineEvent) -> None:
    print(f"[{evt.timestamp}] [{evt.level}] [{evt.stage.upper()}] {evt.message}", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="smartapply",
        description="Smart Apply — Truth-grounded job discovery, ATS tailoring, auto-apply & outreach.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # onboard
    p_onboard = sub.add_parser("onboard", help="Extract Verified Fact Ledger from a .pdf or .docx resume.")
    p_onboard.add_argument("resume_path", type=Path, help="Path to existing .pdf or .docx resume.")

    # discover
    p_discover = sub.add_parser("discover", help="Run multi-portal job discovery without applying.")
    p_discover.add_argument("--hours-old", type=int, default=None, help="Freshness window in hours (default from .env).")
    p_discover.add_argument("--no-jobspy", action="store_true", help="Skip python-jobspy portals.")
    p_discover.add_argument("--no-remote", action="store_true", help="Skip Remotive & Himalayas.")
    p_discover.add_argument("--no-xray", action="store_true", help="Skip Greenhouse/Lever/Ashby X-Ray.")

    # run
    p_run = sub.add_parser("run", help="Run full Discovery -> Fit Gate -> Tailor -> Apply -> Outreach pipeline.")
    p_run.add_argument("--hours-old", type=int, default=None, help="Freshness window in hours.")
    p_run.add_argument("--max-jobs", type=int, default=60, help="Maximum discovered jobs to process.")
    p_run.add_argument("--dry-run", action="store_true", help="Tailor resumes and draft outreach without browser submission.")
    p_run.add_argument("--autopilot", action="store_true", help="Force COPILOT_MODE=false for hands-free cron execution.")
    p_run.add_argument("--no-outreach", action="store_true", help="Skip recruiter outreach draft generation.")

    # status
    sub.add_parser("status", help="Print Callback Telemetry Funnel and A/B resume angle metrics.")

    args = parser.parse_args(argv)
    cfg = load_config()

    if args.command == "onboard":
        if not args.resume_path.exists():
            print(f"Error: Resume not found at {args.resume_path}", file=sys.stderr)
            return 1
        ledger = onboard_resume(args.resume_path, args.resume_path.name, cfg)
        print(
            f"Onboarded {ledger.full_name} ({len(ledger.experiences)} experiences, "
            f"{len(ledger.verified_metrics)} verified metrics) -> {cfg.fact_ledger_path}"
        )
        return 0

    if args.command == "discover":
        ledger = load_fact_ledger(cfg)
        if not ledger:
            print("Error: No Fact Ledger found. Run `cli.py onboard <resume>` first.", file=sys.stderr)
            return 1
        jobs = discover_jobs(
            ledger,
            cfg,
            hours_old=args.hours_old,
            include_jobspy=not args.no_jobspy,
            include_remote_apis=not args.no_remote,
            include_ats_xray=not args.no_xray,
        )
        print(json.dumps([j.model_dump() for j in jobs], indent=2))
        return 0

    if args.command == "run":
        if args.autopilot:
            cfg.copilot_mode = False
        summary = run_pipeline(
            config=cfg,
            hours_old=args.hours_old,
            max_jobs=args.max_jobs,
            execute_apply=not args.dry_run,
            generate_outreach=not args.no_outreach,
            on_event=_print_event,
        )
        print(
            f"\nSummary: discovered={summary.discovered_count} "
            f"fit_passed={summary.fit_passed_count} tailored={summary.tailored_count} "
            f"applied={summary.applied_count} awaiting_copilot={summary.awaiting_copilot_count} "
            f"outreach={summary.outreach_generated_count}"
        )
        return 0

    if args.command == "status":
        print(json.dumps(compute_funnel_metrics(cfg), indent=2))
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
