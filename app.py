"""Smart Apply — Option A Calm Minimalist Homepage with Proper Tabs & Sidebar."""

from __future__ import annotations

import asyncio
import difflib
import html
import json
import os
import re
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from core.applier import launch_dedicated_chrome_for_login
from core.config import AppConfig, load_config
from core.models import (
    ApplicationStatus,
    FactLedger,
    JobPosting,
    OutreachStatus,
    PipelineEvent,
    TailoredResume,
    utc_now_iso,
)
from core.demo import get_or_create_demo_dir, seed_demo_workspace
from core.onboarding import QAMemoryManager, onboard_resume
from core.outreach import (
    MAX_LINKEDIN_NOTE_CHARS,
    build_gmail_compose_url,
    build_mailto_url,
    enforce_note_limit,
    find_recruiter_via_browser_async,
    send_cold_email_via_smtp,
    send_linkedin_outreach,
)
from core.pipeline import (
    PipelineSummary,
    apply_single_job,
    discover_and_score_jobs,
    run_pipeline,
    tailor_and_draft_job,
)
from core.scheduler import (
    build_launchd_plist_bytes,
    build_schedule_spec,
    get_schedule_status,
    install_crontab_entry,
    install_macos_launch_agent,
    remove_crontab_entry,
    remove_macos_launch_agent,
)
from core.storage import (
    compute_funnel_metrics,
    count_todays_applications,
    load_applications_log,
    load_discovered_jobs,
    load_fact_ledger,
    load_outreach_queue,
    load_pipeline_events,
    save_applications_log,
    save_fact_ledger,
    save_outreach_queue,
    upsert_outreach_draft,
)
from core.tailor import (
    build_base_markdown,
    build_markdown_preview,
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
)

_LOGO_SVG_PATH = Path(__file__).resolve().parent / "assets" / "smartapply_logo.svg"

st.set_page_config(
    page_title="Smart Apply — Career Studio",
    page_icon=str(_LOGO_SVG_PATH) if _LOGO_SVG_PATH.exists() else "💼",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Obsidian & Electric Emerald Theme (#18181B Obsidian Ink + #059669 Electric Emerald + #FAFAFA Crisp Alabaster + #E4E4E7 Hairline Stone)
st.markdown(
    """
    <style>
      [data-testid="stAppViewContainer"] {
        background:
          radial-gradient(circle at 12% 8%, rgba(5, 150, 105, 0.065), transparent 40%),
          radial-gradient(circle at 88% 12%, rgba(24, 24, 27, 0.04), transparent 38%),
          linear-gradient(135deg, #FAFAFA 0%, #F4F4F5 55%, #ECFDF5 100%);
        background-attachment: fixed;
        color: #18181B;
      }
      [data-testid="stHeader"] {
        background: transparent;
      }
      [data-testid="stSidebar"],
      [data-testid="stSidebarCollapsedControl"],
      [data-testid="collapsedControl"] {
        display: none !important;
      }
      .block-container {
        padding-top: 1.25rem;
        padding-bottom: 3rem;
        max-width: 1180px;
      }
      /* Obsidian Pill Tabs */
      [data-baseweb="tab-list"] {
        background: rgba(255, 255, 255, 0.90);
        border: 1px solid #E4E4E7;
        border-radius: 16px;
        padding: 6px 8px;
        gap: 6px;
        margin-bottom: 1.1rem;
        box-shadow: 0 4px 16px rgba(24, 24, 27, 0.04);
      }
      [data-baseweb="tab"] {
        border-radius: 11px !important;
        padding: 8px 16px !important;
        font-weight: 500 !important;
        font-size: 14px !important;
        color: #52525B !important;
        transition: all 0.16s ease;
      }
      [data-baseweb="tab"][aria-selected="true"] {
        background: #18181B !important;
        color: #FFFFFF !important;
        font-weight: 600 !important;
        box-shadow: 0 2px 8px rgba(24, 24, 27, 0.18);
      }
      [data-baseweb="tab-highlight"] {
        display: none !important;
      }
      /* Crisp Alabaster Cards */
      .sa-hero,
      .sa-card,
      div[data-testid="stVerticalBlockBorderWrapper"] {
        background: rgba(255, 255, 255, 0.94) !important;
        border: 1px solid #E4E4E7 !important;
        border-radius: 18px !important;
        box-shadow: 0 8px 24px rgba(24, 24, 27, 0.04) !important;
      }
      .sa-hero {
        padding: 1.25rem 1.5rem;
        margin-bottom: 1rem;
        border-top: 3px solid #18181B !important;
      }
      .sa-card {
        padding: 1.25rem 1.4rem;
        margin-bottom: 0.9rem;
      }
      .sa-step-pill {
        background: #FFFFFF;
        border: 1px solid #E4E4E7;
        border-radius: 12px;
        padding: 0.6rem 0.85rem;
        font-size: 13px;
        color: #3F3F46;
      }
      .sa-step-pill-done {
        background: #ECFDF5;
        border: 1px solid #A7F3D0;
        border-radius: 12px;
        padding: 0.6rem 0.85rem;
        font-size: 13px;
        color: #065F46;
        font-weight: 600;
      }
      .sa-pill-green {
        background: #ECFDF5;
        border: 1px solid #A7F3D0;
        color: #047857;
        padding: 4px 11px;
        border-radius: 999px;
        font-size: 12px;
        font-weight: 600;
        display: inline-block;
      }
      .sa-pill-indigo {
        background: #F4F4F5;
        border: 1px solid #D4D4D8;
        color: #18181B;
        padding: 4px 11px;
        border-radius: 999px;
        font-size: 12px;
        font-weight: 600;
        display: inline-block;
        margin: 2px 4px 2px 0;
      }
      .sa-pill-red {
        background: #FEF2F2;
        border: 1px solid #FECACA;
        color: #991B1B;
        padding: 4px 11px;
        border-radius: 999px;
        font-size: 12px;
        font-weight: 500;
        display: inline-block;
        margin: 2px 4px 2px 0;
      }
      .sa-pill-muted {
        background: #F4F4F5;
        border: 1px solid #E4E4E7;
        color: #52525B;
        padding: 4px 11px;
        border-radius: 999px;
        font-size: 12px;
        font-weight: 500;
        display: inline-block;
        margin: 2px 4px 2px 0;
      }
      .sa-stat-card {
        background: #FFFFFF;
        border: 1px solid #E4E4E7;
        border-radius: 16px;
        padding: 1rem 0.75rem;
        text-align: center;
        box-shadow: 0 4px 14px rgba(24, 24, 27, 0.035);
      }
      .sa-stat-val {
        font-size: 24px;
        font-weight: 700;
        color: #18181B;
        line-height: 1.2;
      }
      .sa-stat-lbl {
        font-size: 12px;
        color: #71717A;
        margin-top: 4px;
      }
      .stButton > button {
        border-radius: 11px !important;
        font-weight: 600 !important;
      }
      .stButton > button[kind="primary"] {
        background: linear-gradient(135deg, #18181B 0%, #27272A 100%) !important;
        border: 1px solid #18181B !important;
        color: #FFFFFF !important;
        box-shadow: 0 4px 12px rgba(24, 24, 27, 0.18) !important;
      }
      .stButton > button[kind="primary"]:hover {
        background: linear-gradient(135deg, #27272A 0%, #3F3F46 100%) !important;
      }
      [data-testid="stExpander"] {
        background: rgba(255, 255, 255, 0.92);
        border: 1px solid #E4E4E7;
        border-radius: 14px;
      }
      [data-testid="stTextInput"] input,
      [data-testid="stNumberInput"] input,
      [data-testid="stTextArea"] textarea,
      [data-baseweb="select"] > div {
        background-color: #FFFFFF !important;
        border-radius: 10px !important;
      }
    </style>
    """,
    unsafe_allow_html=True,
)

_FRIENDLY_STATUS_LABELS = {
    ApplicationStatus.DISCOVERED.value: "Found",
    ApplicationStatus.FIT_REJECTED.value: "Skipped (Low Match)",
    ApplicationStatus.FIT_PASSED.value: "Good Match",
    ApplicationStatus.TAILORED.value: "Resume Ready",
    ApplicationStatus.AWAITING_COPILOT.value: "Waiting for Your OK",
    ApplicationStatus.APPLIED.value: "Applied",
    ApplicationStatus.APPLY_FAILED.value: "Needs Attention",
    ApplicationStatus.OUTREACH_SENT.value: "Messaged Recruiter",
    ApplicationStatus.RECRUITER_REPLIED.value: "Recruiter Replied",
    ApplicationStatus.INTERVIEW.value: "Interview",
}

_OUTREACH_FRIENDLY = {
    OutreachStatus.DRAFT.value: "Ready to Review",
    OutreachStatus.AWAITING_COPILOT.value: "Waiting for Your OK",
    OutreachStatus.SENT.value: "Sent",
    OutreachStatus.REPLIED.value: "Got a Reply",
    OutreachStatus.INTERVIEW.value: "Booked Interview",
    OutreachStatus.NONE.value: "Not Started",
}


def _is_demo_mode() -> bool:
    """Return True when the interactive Demo Sandbox is active."""
    if st.session_state.get("demo_mode") is True:
        return True
    if st.session_state.get("demo_mode") is False:
        return False
    q_demo = str(st.query_params.get("demo", "")).strip().lower()
    if q_demo in {"1", "true", "yes"}:
        st.session_state["demo_mode"] = True
        return True
    return False


def _enter_demo_mode() -> None:
    """Activate an isolated Demo Sandbox without modifying live user files."""
    demo_dir = get_or_create_demo_dir(st.session_state.get("demo_root_dir"))
    seed_demo_workspace(demo_dir)
    st.session_state["demo_root_dir"] = str(demo_dir)
    st.session_state["demo_mode"] = True
    st.session_state["selected_preview_job_id"] = "demo_finflow_001"
    st.session_state["show_resume_spotlight"] = True
    st.session_state["home_flash"] = "🧪 Interactive Demo Sandbox active — sample data only; your real profile and files are untouched."


def _exit_demo_mode() -> None:
    """Return cleanly from Demo Sandbox to the user's real workspace."""
    st.session_state["demo_mode"] = False
    st.session_state.pop("demo_runtime_overrides", None)
    st.session_state.pop("tailored_cache", None)
    st.session_state.pop("selected_preview_job_id", None)
    st.session_state.pop("show_resume_spotlight", None)
    try:
        if "demo" in st.query_params:
            del st.query_params["demo"]
    except Exception:
        pass
    st.session_state["home_flash"] = "✅ Returned to your personal workspace."


def _get_config() -> AppConfig:
    if _is_demo_mode():
        demo_dir = get_or_create_demo_dir(st.session_state.get("demo_root_dir"))
        st.session_state["demo_root_dir"] = str(demo_dir)
        cfg = seed_demo_workspace(demo_dir)
        overrides_key = "demo_runtime_overrides"
    else:
        cfg = load_config()
        overrides_key = "runtime_overrides"

    if overrides_key in st.session_state:
        ov = st.session_state[overrides_key]
        if ov.get("gemini_api_key") and not _is_demo_mode():
            cfg.gemini_api_key = ov["gemini_api_key"]
        cfg.copilot_mode = ov.get("copilot_mode", cfg.copilot_mode)
        cfg.max_daily_applications = ov.get("max_daily_applications", cfg.max_daily_applications)
        cfg.discovery_hours_old = ov.get("discovery_hours_old", cfg.discovery_hours_old)
        cfg.min_fit_score = ov.get("min_fit_score", cfg.min_fit_score)
        cfg.default_max_jobs = ov.get("default_max_jobs", cfg.default_max_jobs)
        cfg.search_include_jobspy = ov.get("search_include_jobspy", cfg.search_include_jobspy)
        cfg.search_include_remote = ov.get("search_include_remote", cfg.search_include_remote)
        cfg.search_include_xray = ov.get("search_include_xray", cfg.search_include_xray)
    return cfg


def _has_valid_api_key(cfg: AppConfig) -> bool:
    return bool(cfg.gemini_api_key and cfg.gemini_api_key != "your_gemini_api_key_here")


def _parse_csv_list(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def _persist_env_overrides(cfg: AppConfig, update_api_key: bool = False, update_smtp: bool = False) -> None:
    if _is_demo_mode():
        return
    from dotenv import set_key

    env_path = cfg.root_dir / ".env"
    if not env_path.exists():
        env_path.write_text("# Smart Apply Configuration\n", encoding="utf-8")

    env_file = str(env_path)
    if update_api_key and _has_valid_api_key(cfg):
        set_key(env_file, "GEMINI_API_KEY", cfg.gemini_api_key, quote_mode="never")
    set_key(env_file, "GEMINI_MODEL", cfg.gemini_model, quote_mode="never")
    set_key(env_file, "COPILOT_MODE", "true" if cfg.copilot_mode else "false", quote_mode="never")
    set_key(env_file, "MAX_DAILY_APPLICATIONS", str(cfg.max_daily_applications), quote_mode="never")
    set_key(env_file, "DISCOVERY_HOURS_OLD", str(cfg.discovery_hours_old), quote_mode="never")
    set_key(env_file, "MIN_FIT_SCORE", str(cfg.min_fit_score), quote_mode="never")
    set_key(env_file, "DEFAULT_MAX_JOBS", str(cfg.default_max_jobs), quote_mode="never")
    set_key(env_file, "SEARCH_INCLUDE_JOBSPY", "true" if cfg.search_include_jobspy else "false", quote_mode="never")
    set_key(env_file, "SEARCH_INCLUDE_REMOTE", "true" if cfg.search_include_remote else "false", quote_mode="never")
    set_key(env_file, "SEARCH_INCLUDE_XRAY", "true" if cfg.search_include_xray else "false", quote_mode="never")
    if update_smtp:
        set_key(env_file, "SMTP_HOST", cfg.smtp_host, quote_mode="never")
        set_key(env_file, "SMTP_PORT", str(cfg.smtp_port), quote_mode="never")
        set_key(env_file, "SMTP_USER", cfg.smtp_user, quote_mode="never")
        if cfg.smtp_password:
            set_key(env_file, "SMTP_PASSWORD", cfg.smtp_password, quote_mode="never")
        set_key(env_file, "SMTP_FROM_EMAIL", cfg.smtp_from_email, quote_mode="never")


def _save_search_settings(
    cfg: AppConfig,
    max_jobs: int,
    use_jobspy: bool,
    use_remote: bool,
    use_xray: bool,
) -> None:
    """Persist Search & Apply scan limit and board toggles to session and .env."""
    overrides_key = "demo_runtime_overrides" if _is_demo_mode() else "runtime_overrides"
    overrides = dict(st.session_state.get(overrides_key, {}))
    overrides["default_max_jobs"] = int(max_jobs)
    overrides["search_include_jobspy"] = bool(use_jobspy)
    overrides["search_include_remote"] = bool(use_remote)
    overrides["search_include_xray"] = bool(use_xray)
    st.session_state[overrides_key] = overrides
    if not _is_demo_mode():
        os.environ["DEFAULT_MAX_JOBS"] = str(int(max_jobs))
        os.environ["SEARCH_INCLUDE_JOBSPY"] = "true" if use_jobspy else "false"
        os.environ["SEARCH_INCLUDE_REMOTE"] = "true" if use_remote else "false"
        os.environ["SEARCH_INCLUDE_XRAY"] = "true" if use_xray else "false"
    cfg.default_max_jobs = int(max_jobs)
    cfg.search_include_jobspy = bool(use_jobspy)
    cfg.search_include_remote = bool(use_remote)
    cfg.search_include_xray = bool(use_xray)
    _persist_env_overrides(cfg)


def _format_friendly_event(evt: PipelineEvent) -> str:
    icon = {"INFO": "🔎", "SUCCESS": "✅", "WARNING": "⚠️", "ERROR": "❌"}.get(evt.level, "•")
    stage_label = {
        "discovery": "Finding Jobs",
        "evaluate": "Checking Match",
        "tailor": "Tailoring Resume",
        "apply": "Filling Form",
        "outreach": "Drafting Message",
    }.get(evt.stage, evt.stage.title())
    return f"{icon} **{stage_label}:** {evt.message}"


def _html(markup: str) -> str:
    """Strip leading indentation per line so CommonMark never turns HTML into code blocks."""
    return "\n".join(line.lstrip() for line in markup.splitlines()).strip()


def _highlight_plain_text(text: str, keywords: list[str], inserted: bool = False) -> str:
    """HTML-escape plain text and highlight matched JD keywords and/or edited phrases."""
    if not text:
        return ""
    cleaned_kws = sorted({kw.strip() for kw in keywords if kw and len(kw.strip()) >= 2}, key=len, reverse=True)
    plain_style = (
        "background:#FEF3C7; color:#92400E; border-bottom:1.5px solid #F59E0B; padding:1px 3px; border-radius:4px;"
    )
    kw_style = (
        "background:#ECFDF5; color:#065F46; border-bottom:2px solid #F59E0B; padding:1px 4px; border-radius:4px; font-weight:600;"
        if inserted
        else "background:#ECFDF5; color:#065F46; padding:1px 4px; border-radius:4px; font-weight:600;"
    )

    if not cleaned_kws:
        escaped = html.escape(text)
        return f'<mark style="{plain_style}">{escaped}</mark>' if inserted else escaped

    pattern = re.compile(r"(?i)(?<!\w)(" + "|".join(re.escape(kw) for kw in cleaned_kws) + r")(?!\w)")
    parts: list[str] = []
    last_idx = 0
    for match in pattern.finditer(text):
        if match.start() > last_idx:
            seg = html.escape(text[last_idx : match.start()])
            parts.append(f'<mark style="{plain_style}">{seg}</mark>' if inserted else seg)
        parts.append(f'<mark style="{kw_style}">{html.escape(match.group(0))}</mark>')
        last_idx = match.end()
    if last_idx < len(text):
        seg = html.escape(text[last_idx:])
        parts.append(f'<mark style="{plain_style}">{seg}</mark>' if inserted else seg)
    return "".join(parts)


def _highlight_diff_and_keywords(orig_text: str, new_text: str, keywords: list[str]) -> tuple[str, bool]:
    """Highlight word-level additions/edits relative to orig_text while preserving JD keyword badges.

    Returns ``(rendered_html, is_full_rewrite)``.
    """
    if not orig_text.strip():
        return _highlight_plain_text(new_text, keywords, inserted=False), True
    orig_tokens = re.findall(r"\S+\s*", orig_text)
    new_tokens = re.findall(r"\S+\s*", new_text)
    matcher = difflib.SequenceMatcher(None, orig_tokens, new_tokens)
    if matcher.ratio() < 0.42:
        return _highlight_plain_text(new_text, keywords, inserted=False), True

    rendered: list[str] = []
    for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
        chunk = "".join(new_tokens[j1:j2])
        if not chunk:
            continue
        if tag == "equal":
            rendered.append(_highlight_plain_text(chunk, keywords, inserted=False))
        elif tag in ("replace", "insert"):
            stripped = chunk.rstrip()
            trail = chunk[len(stripped) :]
            if stripped:
                rendered.append(_highlight_plain_text(stripped, keywords, inserted=True))
            if trail:
                rendered.append(html.escape(trail))
    return "".join(rendered), False


def _render_resume_paper_html(
    ledger: FactLedger,
    tailored: TailoredResume | None = None,
    changes: dict[str, Any] | None = None,
    max_height_px: int = 540,
) -> str:
    """Render an executive white-paper HTML card for either Original or Tailored resume."""
    is_tailored = tailored is not None
    change_info = changes or (summarize_tailoring_changes(ledger, tailored) if tailored else {})
    headline = tailored.headline if tailored else ledger.headline
    summary = tailored.summary if tailored else ledger.summary
    skills = list(tailored.skills_ordered if tailored else ledger.core_skills)
    experiences = list(tailored.experiences if tailored else ledger.experiences)
    education = list((tailored.education if tailored and tailored.education else ledger.education) or [])
    certifications = list((tailored.certifications if tailored and tailored.certifications else ledger.certifications) or [])
    highlight_kws = list(tailored.keywords_matched or []) if tailored else []
    matched_lower = {kw.strip().lower() for kw in highlight_kws if kw.strip()}
    skill_moves: dict[str, tuple[int | None, int]] = change_info.get("skill_moves", {}) if is_tailored else {}
    role_bullet_changes: dict[tuple[str, str], list[dict[str, Any]]] = (
        change_info.get("role_bullet_changes", {}) if is_tailored else {}
    )

    change_tag = (
        lambda label: f'<span style="background:#FEF3C7; border:1px solid #FDE68A; color:#92400E; '
        f'padding:1px 6px; border-radius:999px; font-size:9.5px; font-weight:700; margin-left:5px; '
        f'vertical-align:middle; text-transform:none; letter-spacing:0;">{html.escape(label)}</span>'
    )

    contact_parts = [
        part
        for part in [
            ledger.email,
            ledger.phone,
            ledger.location,
            ledger.linkedin_url.replace("https://", "").replace("http://", ""),
        ]
        if part
    ]
    contact_html = " &middot; ".join(html.escape(p) for p in contact_parts)

    skill_chips: list[str] = []
    for sk in skills:
        sk_low = sk.strip().lower()
        is_hit = sk_low in matched_lower or any(
            len(mk) >= 3 and (mk in sk_low or sk_low in mk) for mk in matched_lower
        )
        move_info = skill_moves.get(sk_low)
        is_moved_up = bool(move_info and (move_info[0] is None or move_info[0] > move_info[1]) and move_info[1] < 8)

        if is_tailored and is_hit:
            border_c = "#D97706" if is_moved_up else "#A7F3D0"
            chip_style = f"background:#ECFDF5; border:1px solid {border_c}; color:#047857; font-weight:600;"
        elif is_tailored and is_moved_up:
            chip_style = "background:#FEF3C7; border:1px solid #FDE68A; color:#92400E; font-weight:600;"
        else:
            chip_style = "background:#F4F4F5; border:1px solid #E4E4E7; color:#3F3F46; font-weight:500;"

        arrow_badge = ""
        title_attr = ""
        if is_tailored and is_moved_up and move_info is not None:
            old_pos, new_pos = move_info
            arrow_badge = ' <span style="color:#B45309;">↑</span>'
            if old_pos is not None:
                title_attr = f' title="Moved up from #{old_pos + 1} to #{new_pos + 1} for this JD"'
            else:
                title_attr = f' title="Highlighted at #{new_pos + 1} for this JD"'

        skill_chips.append(
            f'<span{title_attr} style="{chip_style} display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; margin:2px 4px 2px 0;">{html.escape(sk)}{arrow_badge}</span>'
        )
    skills_html = "".join(skill_chips) if skill_chips else '<span style="color:#71717A; font-size:12px;">Not specified</span>'

    exp_blocks: list[str] = []
    for exp in experiences:
        dates_str = f"{exp.start_date} – {exp.end_date}".strip(" –")
        if exp.location:
            dates_str = f"{dates_str} · {exp.location}" if dates_str else exp.location
        pair_key = (exp.company.strip().lower(), exp.title.strip().lower())
        b_states = role_bullet_changes.get(pair_key, [])

        bullets_list: list[str] = []
        for b_idx, b in enumerate(exp.bullets):
            st_entry = b_states[b_idx] if b_idx < len(b_states) else None
            b_status = st_entry["status"] if st_entry else "unchanged"
            if is_tailored and b_status == "edited":
                b_html, is_rewritten = _highlight_diff_and_keywords(
                    st_entry.get("orig_text", "") if st_entry else "",
                    b,
                    highlight_kws,
                )
                lbl = "Rewritten" if is_rewritten else "Edited"
                bullets_list.append(
                    f'<li style="margin-bottom:5px; color:#18181B; border-left:2.5px solid #D97706; '
                    f'padding-left:7px; list-style-position:outside; background:#FFFBEB;">'
                    f'{b_html}{change_tag(lbl)}</li>'
                )
            elif is_tailored and b_status == "moved_up":
                from_num = (st_entry.get("from_index") or 0) + 1 if st_entry else 0
                to_num = (st_entry.get("to_index") or b_idx) + 1 if st_entry else b_idx + 1
                lbl = f"↑ #{from_num}→#{to_num}" if from_num else "↑ Moved up"
                bullets_list.append(
                    f'<li style="margin-bottom:5px; color:#18181B; border-left:2.5px solid #F59E0B; '
                    f'padding-left:7px; list-style-position:outside;">'
                    f'{_highlight_plain_text(b, highlight_kws)}{change_tag(lbl)}</li>'
                )
            else:
                bullets_list.append(
                    f'<li style="margin-bottom:4px; color:#27272A;">{_highlight_plain_text(b, highlight_kws)}</li>'
                )

        exp_blocks.append(
            f'<div style="margin-bottom:10px;">'
            f'<div style="display:flex; justify-content:space-between; align-items:baseline; gap:10px; flex-wrap:wrap;">'
            f'<div style="font-size:12.5px; color:#111827;"><strong>{html.escape(exp.title)}</strong>'
            f' <span style="color:#52525B;">· {html.escape(exp.company)}</span></div>'
            f'<div style="font-size:11px; color:#71717A; white-space:nowrap;">{html.escape(dates_str)}</div>'
            f'</div>'
            f'<ul style="margin:4px 0 0 18px; padding:0; font-size:12px; line-height:1.45;">{"".join(bullets_list)}</ul>'
            f'</div>'
        )
    exp_html = "".join(exp_blocks) if exp_blocks else '<div style="color:#71717A; font-size:12px;">No experience entries.</div>'

    edu_blocks: list[str] = []
    for ed in education:
        deg_line = f"{ed.degree} in {ed.field_of_study}".strip() if ed.field_of_study else ed.degree
        right_txt = ed.graduation_date or ""
        edu_blocks.append(
            f'<div style="display:flex; justify-content:space-between; gap:8px; font-size:12px; margin-bottom:4px;">'
            f'<div><strong>{html.escape(ed.institution)}</strong>'
            f'{(" — " + html.escape(deg_line)) if deg_line else ""}</div>'
            f'<div style="color:#71717A; font-size:11px; white-space:nowrap;">{html.escape(right_txt)}</div>'
            f'</div>'
        )
    edu_section = (
        f'<div style="font-size:10px; font-weight:700; letter-spacing:0.08em; color:#52525B; text-transform:uppercase; border-bottom:1px solid #E4E4E7; padding-bottom:3px; margin:12px 0 6px 0;">Education</div>'
        + "".join(edu_blocks)
        if edu_blocks
        else ""
    )

    cert_section = ""
    if certifications:
        cert_section = (
            '<div style="font-size:10px; font-weight:700; letter-spacing:0.08em; color:#52525B; text-transform:uppercase; border-bottom:1px solid #E4E4E7; padding-bottom:3px; margin:12px 0 6px 0;">Certifications</div>'
            f'<div style="font-size:12px; color:#27272A;">{html.escape(" · ".join(certifications))}</div>'
        )

    top_accent = "#059669" if is_tailored else "#D4D4D8"
    headline_changed = bool(is_tailored and change_info.get("headline_changed"))
    headline_color = "#047857" if is_tailored else "#3F3F46"
    headline_html = (
        f'<span style="background:#FEF3C7; border:1px solid #FDE68A; border-radius:6px; padding:1px 6px; color:#92400E;">{html.escape(headline or "")}</span>{change_tag("Updated")}'
        if headline_changed
        else html.escape(headline or "")
    )

    summary_changed = bool(is_tailored and change_info.get("summary_changed"))
    if summary_changed:
        summary_body, sum_full_rewrite = _highlight_diff_and_keywords(ledger.summary or "", summary or "", highlight_kws)
        summary_badge = change_tag("Rewritten" if sum_full_rewrite else "Tailored")
        summary_wrap_style = (
            "border-left:3px solid #D97706; background:#FFFBEB; padding:6px 8px; border-radius:6px;"
            if sum_full_rewrite
            else "border-left:2.5px solid #F59E0B; padding-left:8px;"
        )
    else:
        summary_body = _highlight_plain_text(summary or "", highlight_kws)
        summary_badge = ""
        summary_wrap_style = ""

    skills_badge = change_tag("Reprioritized") if (is_tailored and change_info.get("skills_reordered")) else ""

    return _html(
        f"""
        <div style="background:#FFFFFF; border:1px solid #E4E4E7; border-top:3px solid {top_accent}; border-radius:14px;
                    padding:20px 22px; box-shadow:0 6px 20px rgba(24,24,27,0.05); color:#18181B;
                    font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;
                    font-size:12.5px; line-height:1.48; max-height:{max_height_px}px; overflow-y:auto;">
          <div style="border-bottom:1px solid #E4E4E7; padding-bottom:10px; margin-bottom:10px;">
            <div style="font-size:18px; font-weight:700; color:#111827; line-height:1.2;">{html.escape(ledger.full_name)}</div>
            <div style="font-size:12.5px; font-weight:600; color:{headline_color}; margin-top:4px;">{headline_html}</div>
            <div style="font-size:11px; color:#71717A; margin-top:4px;">{contact_html}</div>
          </div>

          <div style="font-size:10px; font-weight:700; letter-spacing:0.08em; color:#52525B; text-transform:uppercase; border-bottom:1px solid #E4E4E7; padding-bottom:3px; margin:0 0 6px 0;">Summary{summary_badge}</div>
          <div style="font-size:12px; color:#27272A; margin-bottom:10px; {summary_wrap_style}">{summary_body}</div>

          <div style="font-size:10px; font-weight:700; letter-spacing:0.08em; color:#52525B; text-transform:uppercase; border-bottom:1px solid #E4E4E7; padding-bottom:3px; margin:10px 0 6px 0;">Core Skills{skills_badge}</div>
          <div style="margin-bottom:10px;">{skills_html}</div>

          <div style="font-size:10px; font-weight:700; letter-spacing:0.08em; color:#52525B; text-transform:uppercase; border-bottom:1px solid #E4E4E7; padding-bottom:3px; margin:10px 0 6px 0;">Experience</div>
          {exp_html}
          {edu_section}
          {cert_section}
        </div>
        """
    )


def _render_pill_row(items: list[str], css_class: str = "sa-pill-indigo") -> str:
    if not items:
        return '<span class="sa-pill-muted">None yet</span>'
    return "".join(f'<span class="{css_class}">{html.escape(item)}</span>' for item in items)


def _render_top_bar(cfg: AppConfig, ledger: FactLedger | None) -> None:
    today_cnt = count_todays_applications(cfg)
    demo_active = _is_demo_mode()
    mode_cls = "sa-pill-green" if cfg.copilot_mode else "sa-pill-indigo"
    mode_txt = "Safe Mode" if cfg.copilot_mode else "Hands-Free"
    demo_pill = '<span class="sa-pill-green">🧪 Demo Sandbox</span>' if demo_active else ""
    profile_pill = (
        f'<span class="sa-pill-muted">{html.escape(ledger.full_name)}</span>'
        if ledger and ledger.full_name
        else ""
    )
    logo_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="40" height="40" fill="none">'
        '<defs><linearGradient id="saObsidianTop" x1="6" y1="6" x2="58" y2="58" gradientUnits="userSpaceOnUse">'
        '<stop offset="0%" stop-color="#18181B"/><stop offset="100%" stop-color="#27272A"/>'
        '</linearGradient></defs>'
        '<rect x="4" y="4" width="56" height="56" rx="16" fill="url(#saObsidianTop)" stroke="#3F3F46" stroke-width="1.5"/>'
        '<path d="M21 16.5H36.5L44 24V45.5C44 47.433 42.433 49 40.5 49H21C19.067 49 17.5 47.433 17.5 45.5V20C17.5 18.067 19.067 16.5 21 16.5Z" '
        'stroke="#FFFFFF" stroke-width="2.6" stroke-linejoin="round" fill="rgba(255,255,255,0.08)"/>'
        '<path d="M36 16.5V24.5H44" stroke="#E4E4E7" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>'
        '<path d="M24.5 36.5L29.5 41.5L39.5 29.5" stroke="#10B981" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>'
    )
    st.markdown(
        _html(
            f"""
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; margin-bottom:0.75rem;">
              <div style="display:flex; align-items:center; gap:12px;">
                <div style="line-height:0; filter:drop-shadow(0 4px 10px rgba(24,24,27,0.16));">{logo_svg}</div>
                <div>
                  <div style="font-size:18px; font-weight:700; color:#18181B; line-height:1.15; letter-spacing:-0.01em;">Smart Apply</div>
                  <div style="font-size:12px; color:#71717A;">Verified Career Copilot</div>
                </div>
              </div>
              <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
                {demo_pill}
                {profile_pill}
                <span class="sa-pill-muted">Today: {today_cnt} / 50</span>
                <span class="{mode_cls}">{mode_txt}</span>
              </div>
            </div>
            """
        ),
        unsafe_allow_html=True,
    )
    if demo_active:
        db_l, db_r = st.columns([3.5, 1.2], vertical_alignment="center")
        with db_l:
            st.info(
                "🧪 **Interactive Demo Mode** (Sample profile: Aarav Sharma) — Explore Resume Studio, "
                "Recruiter Bypass, and Callback Analytics with zero API key needed. Your personal data is untouched."
            )
        with db_r:
            if st.button("Exit Demo Mode", key="exit_demo_banner_btn", width="stretch"):
                _exit_demo_mode()
                st.rerun()


def _render_homepage_hero(cfg: AppConfig, ledger: FactLedger | None) -> None:
    has_resume = ledger is not None
    has_key = _has_valid_api_key(cfg)

    greeting = f"Welcome back, {ledger.full_name.split()[0]}" if ledger and ledger.full_name else "Welcome to Smart Apply"
    mode_pill = (
        '<span class="sa-pill-green">Safe Mode · Asks Before Submit</span>'
        if cfg.copilot_mode
        else '<span class="sa-pill-indigo">Hands-Free Mode</span>'
    )
    st.markdown(
        _html(
            f"""
            <div class="sa-hero">
              <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
                <div>
                  <h1 style="margin:0; font-size:25px; font-weight:700; color:#111827;">{html.escape(greeting)}</h1>
                  <p style="margin:4px 0 0 0; font-size:14px; color:#6B7280;">
                    Your truth-grounded job discovery, ATS resume tailoring &amp; recruiter outreach studio.
                  </p>
                </div>
                <div style="display:flex; gap:6px; flex-wrap:wrap; align-items:center;">
                  {mode_pill}
                </div>
              </div>
            </div>
            """
        ),
        unsafe_allow_html=True,
    )

    if not (has_resume and (has_key or _is_demo_mode())):
        s1, s2, s3 = st.columns(3)
        with s1:
            cls = "sa-step-pill-done" if has_resume else "sa-step-pill"
            txt = f"✅ Step 1: Resume ready ({ledger.full_name})" if has_resume else "1. Upload your resume below"
            st.markdown(f'<div class="{cls}">{html.escape(txt)}</div>', unsafe_allow_html=True)
        with s2:
            cls = "sa-step-pill-done" if has_key else "sa-step-pill"
            txt = "✅ Step 2: Gemini AI key connected" if has_key else "2. Paste your free Gemini AI key"
            st.markdown(f'<div class="{cls}">{txt}</div>', unsafe_allow_html=True)
        with s3:
            st.markdown('<div class="sa-step-pill">3. Open Find &amp; Apply tab</div>', unsafe_allow_html=True)
        st.write("")


def _process_resume_upload(uploaded_file, cfg: AppConfig, success_prefix: str) -> None:
    """Parse an uploaded .pdf/.docx resume into a verified FactLedger with live progress."""
    try:
        pbar = st.progress(20, text="20% · Reading text from your resume...")
        from core.onboarding import extract_fact_ledger, extract_text_from_resume
        from core.storage import save_fact_ledger as _save_ledger

        raw_text = extract_text_from_resume(uploaded_file.getvalue(), filename=uploaded_file.name)
        pbar.progress(55, text="55% · Extracting roles, skills, and metrics...")
        extracted = extract_fact_ledger(raw_text, source_filename=uploaded_file.name, config=cfg)
        pbar.progress(90, text="90% · Saving your profile...")
        _save_ledger(extracted, cfg)
        pbar.progress(100, text="100% · Done!")
        st.session_state["home_flash"] = f"✅ {success_prefix} **{extracted.full_name}**!"
        st.rerun()
    except Exception as exc:
        st.error(f"Could not read that file: {exc}")


def _tab_home_setup(cfg: AppConfig, ledger: FactLedger | None) -> None:
    _render_homepage_hero(cfg, ledger)

    flash = st.session_state.pop("home_flash", None)
    if flash:
        st.success(flash)

    is_onboarded = ledger is not None and (_has_valid_api_key(cfg) or _is_demo_mode())

    if is_onboarded:
        assert ledger is not None
        h_overview, h_profile, h_settings = st.tabs(
            ["📊 Overview", "👤 Profile & Q&A", "⚙️ Settings & Automation"]
        )

        with h_overview:
            today_cnt = count_todays_applications(cfg)
            metrics = compute_funnel_metrics(cfg)
            funnel = metrics["funnel"]
            tailored_cnt = metrics.get("tailored_count", 0)
            outreach_cnt = len(load_outreach_queue(cfg))
            apps_df = load_applications_log(cfg)
            awaiting_cnt = (
                int((apps_df["status"] == ApplicationStatus.AWAITING_COPILOT.value).sum())
                if not apps_df.empty
                else 0
            )

            k1, k2, k3, k4 = st.columns(4, gap="small")
            kpi_items = [
                (str(funnel["Fit Passed"]), "Matches Ready"),
                (str(tailored_cnt), "Tailored CVs"),
                (f"{today_cnt} / 50", "Applied Today"),
                (str(funnel["Recruiter Replied"]), "Replies"),
            ]
            for col, (val, lbl) in zip([k1, k2, k3, k4], kpi_items):
                with col:
                    st.markdown(
                        _html(
                            f"""
                            <div class="sa-stat-card">
                              <div class="sa-stat-val">{html.escape(val)}</div>
                              <div class="sa-stat-lbl">{html.escape(lbl)}</div>
                            </div>
                            """
                        ),
                        unsafe_allow_html=True,
                    )

            st.write("")
            with st.container(border=True):
                mom_l, mom_r = st.columns([2.2, 1], vertical_alignment="center")
                with mom_l:
                    st.markdown("#### Today's Momentum")
                with mom_r:
                    st.markdown(
                        f"<div style='text-align:right; font-size:13px; color:#52525B;'>"
                        f"<strong>{today_cnt} / 50</strong> daily minimum · Cap <strong>{cfg.max_daily_applications}</strong>/day</div>",
                        unsafe_allow_html=True,
                    )
                st.progress(min(1.0, today_cnt / 50.0))

                act_l, act_r = st.columns([3.2, 1.1], vertical_alignment="center")
                with act_l:
                    if awaiting_cnt > 0:
                        st.info(f"⏳ **{awaiting_cnt} application(s)** waiting for your Submit click in **🔎 Search & Apply**.")
                    elif funnel["Fit Passed"] > 0 and tailored_cnt == 0:
                        st.info(f"🎯 **{funnel['Fit Passed']} strong match(es)** waiting in **🔎 Search & Apply** — tailor & apply in 1 click.")
                    elif outreach_cnt > 0:
                        st.info(f"✉️ **{outreach_cnt} recruiter note(s)** ready to send in **✉️ Recruiter Bypass**.")
                    else:
                        st.info("🔎 Open **🔎 Search & Apply** to find fresh roles and tailor your resume in 1 click.")
                with act_r:
                    if cfg.discovery_hours_old < 24:
                        if st.button("⚡ Expand Search to 24h", width="stretch"):
                            ov = dict(st.session_state.get("runtime_overrides", {}))
                            ov["discovery_hours_old"] = 24
                            st.session_state["runtime_overrides"] = ov
                            cfg.discovery_hours_old = 24
                            os.environ["DISCOVERY_HOURS_OLD"] = "24"
                            _persist_env_overrides(cfg)
                            st.session_state["home_flash"] = "✅ Freshness expanded to 24 hours!"
                            st.rerun()
                    else:
                        st.caption(f"Freshness window: **{cfg.discovery_hours_old}h** · Score floor: **{cfg.min_fit_score}/100**")

            f1, f2, f3 = st.columns(3, gap="medium")
            highlights = [
                ("🎯 Live Multi-Portal Feed", "15+ portals scanned fresh, automatically filtering expired & ghost listings."),
                ("🛡️ Truth-Grounded Resumes", "Tailors wording to each JD while keeping 100% of your real dates, titles & metrics."),
                ("✉️ Recruiter Bypass", "Drafts concise metric-backed notes & tracks which resume angle gets replies."),
            ]
            for col, (title_txt, desc_txt) in zip([f1, f2, f3], highlights):
                with col:
                    with st.container(border=True):
                        st.markdown(f"**{title_txt}**")
                        st.caption(desc_txt)

        with h_profile:
            with st.container(border=True):
                p_info, p_up = st.columns([2.2, 1.3], gap="medium", vertical_alignment="center")
                with p_info:
                    st.markdown(f"#### {ledger.full_name}")
                    st.caption(" · ".join(x for x in [ledger.headline, ledger.location, ledger.email] if x))
                    st.markdown(_render_pill_row(ledger.preferences.target_roles, "sa-pill-indigo"), unsafe_allow_html=True)
                    st.markdown(_render_pill_row(ledger.preferences.target_locations, "sa-pill-muted"), unsafe_allow_html=True)
                with p_up:
                    rep_file = st.file_uploader("Replace resume (.pdf / .docx)", type=["pdf", "docx"], key="replace_resume")
                    if st.button("Read New Resume", disabled=rep_file is None, width="stretch"):
                        _process_resume_upload(rep_file, cfg, "Updated profile for")

            ed_col, hist_col = st.columns([1.65, 1], gap="medium")
            with ed_col:
                with st.container(border=True):
                    st.markdown("#### Edit Profile & Preferences")
                    with st.form("calm_profile_editor"):
                        c1, c2 = st.columns(2)
                        with c1:
                            full_name = st.text_input("Full Name", value=ledger.full_name)
                            email = st.text_input("Email Address", value=ledger.email)
                            location = st.text_input("City / Country", value=ledger.location)
                            target_roles_str = st.text_input("Target Job Titles (comma-separated)", value=", ".join(ledger.preferences.target_roles))
                        with c2:
                            phone = st.text_input("Phone", value=ledger.phone)
                            linkedin_url = st.text_input("LinkedIn URL", value=ledger.linkedin_url)
                            target_locs_str = st.text_input("Preferred Locations (comma-separated)", value=", ".join(ledger.preferences.target_locations))
                            excluded_kw_str = st.text_input("Dealbreakers to Avoid (comma-separated)", value=", ".join(ledger.preferences.excluded_keywords))

                        c3, c4, c5, c6 = st.columns([0.9, 0.75, 1.15, 1.1])
                        with c3:
                            notice_days = st.number_input("Notice (days)", min_value=0, max_value=180, value=ledger.preferences.notice_period_days)
                        with c4:
                            cur_opts = ["USD", "EUR", "GBP", "INR", "CAD", "AUD", "SGD", "AED", "CHF", "JPY"]
                            cur_val = (ledger.preferences.compensation.currency or "USD").upper()
                            if cur_val not in cur_opts:
                                cur_opts.insert(0, cur_val)
                            comp_currency = st.selectbox("Currency", cur_opts, index=cur_opts.index(cur_val))
                        with c5:
                            min_comp = st.number_input("Minimum Salary", min_value=0, step=1000, value=ledger.preferences.compensation.min_annual)
                        with c6:
                            remote_only = st.checkbox("Remote jobs only", value=ledger.preferences.remote_only)
                            accepts_b2b = st.checkbox("Open to B2B / EOR", value=ledger.preferences.compensation.accepts_b2b_eor)

                        headline = st.text_input("Headline", value=ledger.headline)
                        summary = st.text_area("Short Summary", value=ledger.summary, height=85)
                        skills_str = st.text_input("Key Skills (comma-separated)", value=", ".join(ledger.core_skills))
                        w1, w2 = st.columns(2)
                        with w1:
                            work_auth_str = st.text_input("Work Authorizations", value=", ".join(ledger.preferences.work_authorizations))
                        with w2:
                            excluded_co_str = st.text_input("Companies to Skip", value=", ".join(ledger.preferences.excluded_companies))
                        visa_req = st.checkbox("I need visa sponsorship", value=ledger.preferences.visa_sponsorship_required)

                        if st.form_submit_button("Save Profile Changes", type="primary", width="stretch"):
                            ledger.full_name = full_name.strip()
                            ledger.email = email.strip()
                            ledger.phone = phone.strip()
                            ledger.location = location.strip()
                            ledger.linkedin_url = linkedin_url.strip()
                            ledger.headline = headline.strip()
                            ledger.summary = summary.strip()
                            ledger.core_skills = _parse_csv_list(skills_str)
                            ledger.preferences.target_roles = _parse_csv_list(target_roles_str)
                            ledger.preferences.target_locations = _parse_csv_list(target_locs_str)
                            ledger.preferences.excluded_keywords = _parse_csv_list(excluded_kw_str)
                            ledger.preferences.excluded_companies = _parse_csv_list(excluded_co_str)
                            ledger.preferences.work_authorizations = _parse_csv_list(work_auth_str)
                            ledger.preferences.notice_period_days = int(notice_days)
                            ledger.preferences.remote_only = remote_only
                            ledger.preferences.visa_sponsorship_required = visa_req
                            ledger.preferences.compensation.currency = comp_currency
                            ledger.preferences.compensation.min_annual = int(min_comp)
                            ledger.preferences.compensation.accepts_b2b_eor = accepts_b2b
                            ledger.updated_at = utc_now_iso()
                            save_fact_ledger(ledger, cfg)
                            st.session_state["home_flash"] = "✅ Profile updated!"
                            st.rerun()

            with hist_col:
                with st.container(border=True):
                    st.markdown(f"#### Work History ({len(ledger.experiences)} roles)")
                    if ledger.source_filename:
                        st.caption(f"Source file: `{ledger.source_filename}`")
                    if ledger.experiences:
                        for exp in ledger.experiences:
                            st.markdown(
                                f"- **{exp.title}** at **{exp.company}**  \n"
                                f"  <span style='font-size:12px; color:#71717A;'>{html.escape(exp.start_date)} – {html.escape(exp.end_date)}</span>",
                                unsafe_allow_html=True,
                            )
                    else:
                        st.info("No work history roles extracted yet.")
                    if ledger.verified_metrics:
                        st.divider()
                        st.caption(f"Verified metrics locked against AI changes: **{len(ledger.verified_metrics)}**")

            qa_mgr = QAMemoryManager(cfg)
            with st.expander(f"💬 Saved Screening Q&A ({len(qa_mgr.memory.entries)})"):
                q_left, q_right = st.columns([1.45, 1], gap="medium")
                with q_left:
                    if qa_mgr.memory.entries:
                        qa_df = pd.DataFrame(
                            [
                                {"Question": e.question_pattern, "Saved Answer": e.answer}
                                for e in qa_mgr.memory.entries
                            ]
                        )
                        st.dataframe(qa_df, width="stretch", hide_index=True)
                    else:
                        st.info("Smart Apply learns your screening answers automatically as you apply.")
                with q_right:
                    q_in = st.text_input("Question", placeholder="e.g., Notice period?")
                    a_in = st.text_input("Your answer", placeholder="e.g., 30 days")
                    if st.button("Save Answer", type="primary", width="stretch") and q_in.strip() and a_in.strip():
                        qa_mgr.learn_answer(q_in, a_in, category="general", auto_learned=False)
                        st.session_state["home_flash"] = "✅ Saved Q&A answer!"
                        st.rerun()

        with h_settings:
            s_left, s_right = st.columns(2, gap="medium")
            with s_left:
                with st.container(border=True):
                    st.markdown("#### Application Safeguards")
                    safety_choice = st.radio(
                        "Before clicking Submit:",
                        options=["Ask me first (Recommended)", "Apply automatically (Hands-Free)"],
                        index=0 if cfg.copilot_mode else 1,
                        key="onboarded_safety",
                    )
                    copilot_toggle = safety_choice.startswith("Ask me")
                    sc1, sc2 = st.columns(2)
                    with sc1:
                        max_daily = st.number_input(
                            "Daily Apply Cap (min 50 recommended)",
                            min_value=1,
                            max_value=300,
                            value=max(50, cfg.max_daily_applications),
                            key="onboarded_max_daily",
                        )
                    with sc2:
                        hours_old = st.number_input(
                            "Job Freshness (hours)",
                            min_value=1,
                            max_value=168,
                            value=cfg.discovery_hours_old,
                            key="onboarded_hours_old",
                        )
                    min_fit = st.slider(
                        "Minimum Match Score",
                        min_value=0,
                        max_value=100,
                        value=cfg.min_fit_score,
                        key="onboarded_min_fit",
                    )

            with s_right:
                with st.container(border=True):
                    st.markdown("#### Gemini AI Engine")
                    key_tail = cfg.gemini_api_key[-4:] if len(cfg.gemini_api_key) >= 4 else "****"
                    st.success(f"Connected (`••••{key_tail}`) · Active model: `{cfg.gemini_model}`")
                    model_options = [
                        "gemini-3.5-flash-lite",
                        "gemini-flash-lite-latest",
                        "gemini-flash-latest",
                        "gemini-3.5-flash",
                        "gemini-3.1-flash-lite",
                    ]
                    if cfg.gemini_model not in model_options:
                        model_options.insert(0, cfg.gemini_model)
                    selected_model = st.selectbox(
                        "AI Model",
                        model_options,
                        index=model_options.index(cfg.gemini_model),
                        key="replace_model",
                    )
                    new_key = st.text_input(
                        "Replace Gemini API Key (optional)",
                        value="",
                        type="password",
                        placeholder="Leave blank to keep existing key",
                        key="replace_key",
                    )
                    st.caption(f"OS: `{cfg.chrome_paths.os_name}` · Dedicated Chrome Profile: `output/chrome_profile`")
                    if st.button("🌐 Open Smart Apply Chrome (Sign In Once)", key="open_login_chrome_btn", width="stretch"):
                        try:
                            launch_dedicated_chrome_for_login(cfg)
                            st.info("Opened Smart Apply Chrome! Sign into your regional job portals (LinkedIn, Indeed, Glassdoor, etc.) once — future auto-applies will reuse those sessions.")
                        except Exception as exc:
                            st.error(f"Could not launch Chrome: {exc}")

            with st.expander("📧 Direct Recruiter Email Sending (Optional SMTP)"):
                st.caption("Leave blank to use the 1-click Open in Gmail / Mail App buttons in Recruiter Bypass.")
                sm1, sm2 = st.columns([2, 1])
                with sm1:
                    smtp_host_in = st.text_input(
                        "SMTP Host",
                        value=cfg.smtp_host,
                        placeholder="smtp.gmail.com",
                        key="smtp_host_in",
                    )
                with sm2:
                    smtp_port_in = st.number_input(
                        "SMTP Port",
                        min_value=1,
                        max_value=65535,
                        value=cfg.smtp_port or 587,
                        key="smtp_port_in",
                    )
                sm3, sm4, sm5 = st.columns(3)
                with sm3:
                    smtp_user_in = st.text_input(
                        "SMTP Username / Email",
                        value=cfg.smtp_user,
                        placeholder="you@gmail.com",
                        key="smtp_user_in",
                    )
                with sm4:
                    smtp_pass_in = st.text_input(
                        "SMTP App Password",
                        value="",
                        type="password",
                        placeholder="Configured" if cfg.smtp_password else "App password",
                        key="smtp_pass_in",
                    )
                with sm5:
                    smtp_from_in = st.text_input(
                        "From Email (optional)",
                        value=cfg.smtp_from_email or ledger.email,
                        key="smtp_from_in",
                    )

            if st.button("Save Settings", type="primary", width="stretch", key="save_home_settings_btn"):
                clean_key = new_key.strip()
                overrides = dict(st.session_state.get("runtime_overrides", {}))
                if clean_key:
                    overrides["gemini_api_key"] = clean_key
                    os.environ["GEMINI_API_KEY"] = clean_key
                overrides["copilot_mode"] = copilot_toggle
                overrides["max_daily_applications"] = int(max_daily)
                overrides["discovery_hours_old"] = int(hours_old)
                overrides["min_fit_score"] = int(min_fit)
                st.session_state["runtime_overrides"] = overrides
                os.environ["GEMINI_MODEL"] = selected_model
                updated = _get_config()
                updated.gemini_model = selected_model
                updated.smtp_host = smtp_host_in.strip()
                updated.smtp_port = int(smtp_port_in)
                updated.smtp_user = smtp_user_in.strip()
                updated.smtp_from_email = smtp_from_in.strip()
                if smtp_pass_in.strip():
                    updated.smtp_password = smtp_pass_in.strip()
                    os.environ["SMTP_PASSWORD"] = updated.smtp_password
                os.environ["SMTP_HOST"] = updated.smtp_host
                os.environ["SMTP_PORT"] = str(updated.smtp_port)
                os.environ["SMTP_USER"] = updated.smtp_user
                os.environ["SMTP_FROM_EMAIL"] = updated.smtp_from_email
                _persist_env_overrides(updated, update_api_key=bool(clean_key), update_smtp=True)
                st.session_state["home_flash"] = "✅ Settings saved!"
                st.rerun()

        with st.expander("⏰ Automated Daily Schedule (Optional Cron / Mac LaunchAgent)"):
            sched_status = get_schedule_status()
            sc_left, sc_right = st.columns([1.2, 1], gap="medium")
            with sc_left:
                with st.container(border=True):
                    st.markdown("#### Schedule Timing & Mode")
                    st.caption("Run discovery, scoring, resume tailoring, and optional applications daily.")
                    t1, t2, t3 = st.columns(3)
                    with t1:
                        sched_hour = st.number_input("Hour (0-23)", min_value=0, max_value=23, value=8, key="sched_hour")
                    with t2:
                        sched_min = st.number_input("Minute (0-59)", min_value=0, max_value=59, value=30, key="sched_min")
                    with t3:
                        sched_max_jobs = st.number_input("Max Jobs", min_value=10, max_value=200, value=60, key="sched_max")

                    m1, m2 = st.columns(2)
                    with m1:
                        sched_mode_label = st.selectbox(
                            "Run Mode",
                            options=[
                                "Tailor & Draft Only (Safe Dry Run)",
                                "Fill Forms & Wait (Co-Pilot)",
                                "Hands-Free Auto-Apply",
                            ],
                            index=0,
                            key="sched_mode",
                        )
                    with m2:
                        sched_hours_old = st.number_input("Freshness Window (hours)", min_value=1, max_value=168, value=24, key="sched_hours_old")

                    mode_map = {
                        "Tailor & Draft Only (Safe Dry Run)": "dry-run",
                        "Fill Forms & Wait (Co-Pilot)": "copilot",
                        "Hands-Free Auto-Apply": "autopilot",
                    }
                    sched_mode_key = mode_map[sched_mode_label]
                    spec = build_schedule_spec(
                        cfg,
                        hour=int(sched_hour),
                        minute=int(sched_min),
                        max_jobs=int(sched_max_jobs),
                        hours_old=int(sched_hours_old),
                        mode=sched_mode_key,  # type: ignore[arg-type]
                    )

                    b_inst, b_cron, b_rem = st.columns([1.2, 1.1, 0.9])
                    if sched_status["os_name"] == "Darwin":
                        with b_inst:
                            if st.button("⏰ Activate Mac Schedule", type="primary", width="stretch"):
                                plist_p = install_macos_launch_agent(
                                    cfg,
                                    hour=int(sched_hour),
                                    minute=int(sched_min),
                                    max_jobs=int(sched_max_jobs),
                                    hours_old=int(sched_hours_old),
                                    mode=sched_mode_key,  # type: ignore[arg-type]
                                )
                                st.session_state["home_flash"] = f"✅ Daily macOS LaunchAgent installed for `{sched_status['current_user']}` at `{plist_p}` ({int(sched_hour):02d}:{int(sched_min):02d} daily)."
                                st.rerun()
                        with b_cron:
                            if st.button("📅 Install Crontab", width="stretch"):
                                install_crontab_entry(
                                    cfg,
                                    hour=int(sched_hour),
                                    minute=int(sched_min),
                                    max_jobs=int(sched_max_jobs),
                                    hours_old=int(sched_hours_old),
                                    mode=sched_mode_key,  # type: ignore[arg-type]
                                )
                                st.session_state["home_flash"] = f"✅ Installed user crontab entry for `{sched_status['current_user']}` ({int(sched_hour):02d}:{int(sched_min):02d} daily)."
                                st.rerun()
                        with b_rem:
                            has_any_sched = sched_status["launch_agent_installed"] or sched_status["cron_installed"]
                            if st.button("🛑 Disable", disabled=not has_any_sched, width="stretch"):
                                remove_macos_launch_agent()
                                remove_crontab_entry()
                                st.session_state["home_flash"] = "✅ Daily schedule disabled."
                                st.rerun()
                    elif sched_status["os_name"] != "Windows":
                        with b_inst:
                            if st.button("📅 Install Crontab Schedule", type="primary", width="stretch"):
                                install_crontab_entry(
                                    cfg,
                                    hour=int(sched_hour),
                                    minute=int(sched_min),
                                    max_jobs=int(sched_max_jobs),
                                    hours_old=int(sched_hours_old),
                                    mode=sched_mode_key,  # type: ignore[arg-type]
                                )
                                st.session_state["home_flash"] = f"✅ Daily cron job installed for `{sched_status['current_user']}` ({int(sched_hour):02d}:{int(sched_min):02d} daily)."
                                st.rerun()
                        with b_rem:
                            if st.button("🛑 Remove Cron", disabled=not sched_status["cron_installed"], width="stretch"):
                                remove_crontab_entry()
                                st.session_state["home_flash"] = "✅ Daily cron job removed."
                                st.rerun()

            with sc_right:
                with st.container(border=True):
                    os_user = sched_status.get("current_user", "current user")
                    st.markdown("#### Schedule Status & Command")
                    st.caption(f"System user: **`{os_user}`** · OS: `{sched_status['os_name']}`")
                    if sched_status["launch_agent_installed"]:
                        det = sched_status["launch_agent_details"]
                        hh = int(det.get("hour") or 0)
                        mm = int(det.get("minute") or 0)
                        st.success(f"✅ Active macOS LaunchAgent (`{os_user}`) · Daily at **{hh:02d}:{mm:02d}**")
                        st.caption(f"Plist: `{sched_status['launch_agent_path']}`")
                        active_args = det.get("program_arguments") or []
                        if active_args:
                            st.caption("Currently installed command:")
                            st.code(" ".join(str(a) for a in active_args), language="bash")
                    if sched_status["cron_installed"]:
                        st.success(f"✅ Active Crontab Entry for `{os_user}`")
                        st.code(sched_status["cron_line"], language="bash")
                    if not sched_status["launch_agent_installed"] and not sched_status["cron_installed"]:
                        st.info(f"No Smart Apply schedule active yet for `{os_user}` ({sched_status.get('user_cron_count', 0)} existing user cron jobs found).")

                    st.caption(f"Crontab entry for `{os_user}` (with timing):")
                    st.code(spec["cron_line"], language="bash")
                    st.caption("Manual Terminal command (run directly now):")
                    st.code(spec["shell_command"], language="bash")
                    if sched_status["os_name"] == "Darwin":
                        st.download_button(
                            "⬇️ Download LaunchAgent (.plist)",
                            data=build_launchd_plist_bytes(
                                cfg,
                                hour=int(sched_hour),
                                minute=int(sched_min),
                                max_jobs=int(sched_max_jobs),
                                hours_old=int(sched_hours_old),
                                mode=sched_mode_key,  # type: ignore[arg-type]
                            ),
                            file_name="com.smartapply.daily.plist",
                            mime="application/xml",
                            width="stretch",
                        )
            if not _is_demo_mode():
                with st.container(border=True):
                    d_l, d_r = st.columns([3, 1.2], vertical_alignment="center")
                    with d_l:
                        st.markdown("**🧪 Interactive Demo Sandbox**")
                        st.caption("Preview all 4 tabs using a sample profile without modifying your personal resume or logs.")
                    with d_r:
                        if st.button("Preview Demo Mode", key="enter_demo_from_settings_btn", width="stretch"):
                            _enter_demo_mode()
                            st.rerun()
        return

    # First-time onboarding (shown only until resume + AI key are ready)
    col_left, col_right = st.columns(2, gap="medium")

    with col_left:
        with st.container(border=True):
            st.markdown("#### 📄 1. Upload Your Resume")
            st.caption("Works for any profession — Tech, Finance, Healthcare, Operations, Design, or Executive.")
            uploaded = st.file_uploader(
                "Drop your .pdf or .docx resume",
                type=["pdf", "docx"],
                label_visibility="collapsed",
            )
            b1, b2 = st.columns(2)
            with b1:
                if st.button(
                    "Read My Resume",
                    type="primary",
                    disabled=uploaded is None,
                    width="stretch",
                ):
                    if not _has_valid_api_key(cfg):
                        st.error("Add your Gemini AI Key on the right first, then click Save Settings.")
                    else:
                        _process_resume_upload(uploaded, cfg, "Resume read successfully for")
            with b2:
                if st.button("🧪 Try Interactive Demo", width="stretch"):
                    _enter_demo_mode()
                    st.rerun()

    with col_right:
        with st.container(border=True):
            st.markdown("#### ⚙️ 2. Preferences & AI Connection")
            api_key_input = ""
            selected_model = cfg.gemini_model

            if _has_valid_api_key(cfg):
                key_tail = cfg.gemini_api_key[-4:] if len(cfg.gemini_api_key) >= 4 else "****"
                st.success(f"✅ **Gemini AI Connected** (`••••{key_tail}`)")
            else:
                api_key_input = st.text_input(
                    "Google Gemini API Key (one-time setup)",
                    value="",
                    type="password",
                    placeholder="Paste your key once (AIza...)",
                    help="Free at aistudio.google.com/apikey — saved permanently in .env on your computer.",
                )
                st.caption("Get a free key at [Google AI Studio](https://aistudio.google.com/apikey). Once saved, you won't be asked again.")

            safety_choice = st.radio(
                "Before clicking Submit on any application:",
                options=["Ask me first (Recommended)", "Apply automatically (Hands-Free)"],
                index=0 if cfg.copilot_mode else 1,
                horizontal=True,
            )
            copilot_toggle = safety_choice.startswith("Ask me")

            if st.button("Save Settings", type="primary", width="stretch"):
                new_key = api_key_input.strip()
                overrides = dict(st.session_state.get("runtime_overrides", {}))
                if new_key:
                    overrides["gemini_api_key"] = new_key
                    os.environ["GEMINI_API_KEY"] = new_key
                overrides["copilot_mode"] = copilot_toggle
                st.session_state["runtime_overrides"] = overrides
                os.environ["GEMINI_MODEL"] = selected_model
                updated = _get_config()
                updated.gemini_model = selected_model
                _persist_env_overrides(updated, update_api_key=bool(new_key))
                st.session_state["home_flash"] = "✅ Settings saved!"
                st.rerun()


def _row_to_job_posting(row: pd.Series, discovered_map: dict[str, JobPosting]) -> JobPosting:
    jid = str(row["job_id"])
    if jid in discovered_map:
        return discovered_map[jid]
    return JobPosting(
        job_id=jid,
        title=str(row["title"]),
        company=str(row["company"]),
        location="Remote",
        portal=str(row["portal"]),
        job_url=str(row["job_url"]),
        apply_url=str(row["job_url"]),
        description=str(row.get("notes") or row["title"]),
    )


def _tailor_or_load_for_row(
    row: pd.Series,
    jp: JobPosting,
    tailored_cache: dict[str, TailoredResume],
    ledger: FactLedger,
    cfg: AppConfig,
) -> TailoredResume:
    """Return cached/persisted TailoredResume for a job row, or tailor and save it."""
    jid = jp.job_id
    t_res = _resolve_tailored_artifact(jid, tailored_cache, cfg)
    if t_res is None:
        t_res, _ = tailor_and_draft_job(
            job=jp,
            ledger=ledger,
            config=cfg,
            fit_score=int(row["fit_score"] or 80),
            recommended_angle=str(row["resume_angle"] or "Impact & Delivery"),
            reasoning=str(row["notes"] or ""),
        )
        tailored_cache[jid] = t_res
    st.session_state["tailored_cache"] = tailored_cache
    return t_res


def _apply_job_for_row(
    row: pd.Series,
    jp: JobPosting,
    tailored_cache: dict[str, TailoredResume],
    ledger: FactLedger,
    cfg: AppConfig,
) -> None:
    """Tailor if needed and run Chrome auto-fill for a single job row."""
    if _is_demo_mode():
        st.session_state["find_error"] = (
            "🧪 Demo Sandbox: Chrome Auto-Apply only launches on live jobs outside Demo Mode. "
            "Try clicking **Preview** to inspect the side-by-side Resume Studio diff and downloads."
        )
        st.rerun()
    with st.spinner(f"Opening Chrome for {row['company']}..."):
        t_res = _tailor_or_load_for_row(row, jp, tailored_cache, ledger, cfg)
        res = apply_single_job(
            job=jp,
            tailored=t_res,
            ledger=ledger,
            config=cfg,
            fit_score=int(row["fit_score"] or 80),
            notes=str(row["notes"] or ""),
            skip_delay=True,
        )
    if res.success:
        st.session_state["find_flash"] = f"✅ Chrome finished for **{row['company']}** ({res.status})."
    else:
        st.session_state["find_error"] = f"⚠️ {row['company']}: {res.error_message}"
    st.rerun()


def _resolve_tailored_artifact(
    jid: str,
    tailored_cache: dict[str, TailoredResume],
    cfg: AppConfig,
) -> TailoredResume | None:
    """Resolve a tailored resume from session cache or persisted disk JSON."""
    if jid in tailored_cache:
        return tailored_cache[jid]
    loaded = load_tailored_resume_artifact(jid, cfg)
    if loaded is not None:
        tailored_cache[jid] = loaded
    return loaded


def _load_all_tailored_artifacts(
    tailored_cache: dict[str, TailoredResume],
    cfg: AppConfig,
) -> dict[str, TailoredResume]:
    """Combine session-cached and disk-persisted TailoredResume artifacts."""
    artifacts: dict[str, TailoredResume] = dict(tailored_cache)
    for meta_file in sorted(cfg.resumes_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        if meta_file.stem not in artifacts:
            loaded_art = load_tailored_resume_artifact(meta_file.stem, cfg)
            if loaded_art is not None:
                artifacts[meta_file.stem] = loaded_art
    return artifacts


def _ensure_resume_download_formats(
    tailored: TailoredResume,
    ledger: FactLedger,
    cfg: AppConfig,
) -> dict[str, tuple[bytes, str]]:
    """Ensure PDF, DOCX, Markdown, Plain Text, and HTML resume exports are ready."""
    safe_slug = re.sub(
        r"[^a-zA-Z0-9_-]+",
        "_",
        f"{tailored.target_company}_{tailored.target_title}_{tailored.target_job_id}",
    ).strip("_").lower()

    exports: dict[str, tuple[bytes, str]] = {}

    # PDF (WeasyPrint or Chrome headless fallback)
    pdf_name = f"{safe_slug}.pdf"
    if tailored.pdf_path and Path(tailored.pdf_path).exists():
        p_path = Path(tailored.pdf_path)
        exports["pdf"] = (p_path.read_bytes(), p_path.name)
    else:
        try:
            gen_pdf = render_ats_pdf(
                tailored,
                ledger,
                cfg.resumes_dir / pdf_name,
                chrome_executable=cfg.chrome_paths.executable_path,
            )
            if gen_pdf.exists():
                tailored.pdf_path = str(gen_pdf)
                (cfg.resumes_dir / f"{tailored.target_job_id}.json").write_text(
                    tailored.model_dump_json(indent=2), encoding="utf-8"
                )
                exports["pdf"] = (gen_pdf.read_bytes(), gen_pdf.name)
        except Exception:
            pass

    # DOCX
    docx_name = f"{safe_slug}.docx"
    if tailored.docx_path and Path(tailored.docx_path).exists():
        d_path = Path(tailored.docx_path)
        exports["docx"] = (d_path.read_bytes(), d_path.name)
    else:
        try:
            gen_docx = render_ats_docx(tailored, ledger, cfg.resumes_dir / docx_name)
            if gen_docx.exists():
                tailored.docx_path = str(gen_docx)
                (cfg.resumes_dir / f"{tailored.target_job_id}.json").write_text(
                    tailored.model_dump_json(indent=2), encoding="utf-8"
                )
                exports["docx"] = (gen_docx.read_bytes(), gen_docx.name)
        except Exception:
            pass

    md_text = tailored.markdown_preview or build_markdown_preview(tailored, ledger)
    txt_text = render_ats_plain_text(tailored, ledger)
    html_text = render_ats_html(tailored, ledger)
    exports["md"] = (md_text.encode("utf-8"), f"{safe_slug}.md")
    exports["txt"] = (txt_text.encode("utf-8"), f"{safe_slug}.txt")
    exports["html"] = (html_text.encode("utf-8"), f"{safe_slug}.html")
    return exports


def _ensure_cover_letter_download_formats(
    tailored: TailoredResume,
    ledger: FactLedger,
    cfg: AppConfig,
) -> dict[str, tuple[bytes, str]]:
    """Ensure PDF, DOCX, TXT, MD, and HTML exports are ready for a tailored cover letter."""
    safe_slug = re.sub(
        r"[^a-zA-Z0-9_-]+",
        "_",
        f"{tailored.target_company}_{tailored.target_title}_{tailored.target_job_id}_cover_letter",
    ).strip("_").lower()

    exports: dict[str, tuple[bytes, str]] = {}
    pdf_name = f"{safe_slug}.pdf"
    if tailored.cover_letter_pdf_path and Path(tailored.cover_letter_pdf_path).exists():
        p_path = Path(tailored.cover_letter_pdf_path)
        exports["pdf"] = (p_path.read_bytes(), p_path.name)
    else:
        try:
            gen_pdf = render_cover_letter_pdf(
                tailored,
                ledger,
                cfg.resumes_dir / pdf_name,
                chrome_executable=cfg.chrome_paths.executable_path,
            )
            if gen_pdf.exists():
                tailored.cover_letter_pdf_path = str(gen_pdf)
                (cfg.resumes_dir / f"{tailored.target_job_id}.json").write_text(
                    tailored.model_dump_json(indent=2), encoding="utf-8"
                )
                exports["pdf"] = (gen_pdf.read_bytes(), gen_pdf.name)
        except Exception:
            pass

    docx_name = f"{safe_slug}.docx"
    if tailored.cover_letter_docx_path and Path(tailored.cover_letter_docx_path).exists():
        d_path = Path(tailored.cover_letter_docx_path)
        exports["docx"] = (d_path.read_bytes(), d_path.name)
    else:
        try:
            gen_docx = render_cover_letter_docx(tailored, ledger, cfg.resumes_dir / docx_name)
            if gen_docx.exists():
                tailored.cover_letter_docx_path = str(gen_docx)
                (cfg.resumes_dir / f"{tailored.target_job_id}.json").write_text(
                    tailored.model_dump_json(indent=2), encoding="utf-8"
                )
                exports["docx"] = (gen_docx.read_bytes(), gen_docx.name)
        except Exception:
            pass

    body = (tailored.cover_letter_text or "").strip()
    md_text = f"# Cover Letter — {tailored.target_company} ({tailored.target_title})\n\n{body}\n"
    html_text = render_cover_letter_html(tailored, ledger)
    exports["txt"] = ((body + "\n").encode("utf-8"), f"{safe_slug}.txt")
    exports["md"] = (md_text.encode("utf-8"), f"{safe_slug}.md")
    exports["html"] = (html_text.encode("utf-8"), f"{safe_slug}.html")
    return exports


def _render_resume_spotlight(
    preview_tailored: TailoredResume,
    available_artifacts: dict[str, TailoredResume],
    apps_df: pd.DataFrame,
    discovered_map: dict[str, JobPosting],
    tailored_cache: dict[str, TailoredResume],
    ledger: FactLedger,
    cfg: AppConfig,
) -> None:
    """Render the clean focused Resume Comparison, Multi-Format Export & 1-Click Apply Spotlight."""
    jid = preview_tailored.target_job_id
    with st.container(border=True):
        top_l, top_mid, top_r = st.columns([2.2, 1.4, 0.55], gap="small")
        with top_l:
            truth_txt = "100% Verified Facts" if preview_tailored.hallucination_check_passed else "Needs Fact Check"
            st.markdown(f"#### 📄 Resume Studio — {preview_tailored.target_company}")
            st.caption(
                f"{preview_tailored.target_title} · **{preview_tailored.ats_coverage_score}% ATS Match** · {truth_txt}"
            )
        with top_mid:
            if len(available_artifacts) > 1:
                art_keys = list(available_artifacts.keys())
                chosen_jid = st.selectbox(
                    "Switch tailored resume",
                    art_keys,
                    index=art_keys.index(jid) if jid in art_keys else 0,
                    format_func=lambda k: f"{available_artifacts[k].target_company} — {available_artifacts[k].target_title} ({available_artifacts[k].ats_coverage_score}%)",
                    key="preview_resume_selector",
                    label_visibility="collapsed",
                )
                if chosen_jid != jid:
                    st.session_state["selected_preview_job_id"] = chosen_jid
                    st.rerun()
        with top_r:
            if st.button("✕ Close", key="close_resume_spotlight", width="stretch"):
                st.session_state["show_resume_spotlight"] = False
                st.rerun()

        rs_tab, cl_tab = st.tabs(["📄 Resume Diff & Export", "✉️ Cover Letter"])

        with rs_tab:
            changes = summarize_tailoring_changes(ledger, preview_tailored)
            changes_li = "".join(
                f'<li style="margin:2px 0; color:#3F3F46;">{html.escape(item)}</li>'
                for item in changes["highlights"]
            )
            st.markdown(
                _html(
                    f"""
                    <div style="background:#FAFAFA; border:1px solid #E4E4E7; border-left:4px solid #18181B;
                                border-radius:12px; padding:10px 14px; margin-bottom:0.75rem;">
                      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:4px;">
                        <span style="font-size:13px; font-weight:700; color:#18181B;">✨ What Changed Automatically (vs. Your Base Resume)</span>
                        <span style="font-size:11px; color:#52525B;">
                          <mark style="background:#FEF3C7; color:#92400E; border-bottom:1.5px solid #F59E0B; padding:1px 5px; border-radius:4px;">Amber</mark> = Edited / Moved Up
                          &nbsp;·&nbsp;
                          <mark style="background:#ECFDF5; color:#065F46; padding:1px 5px; border-radius:4px; font-weight:600;">Emerald</mark> = JD Keyword Match
                          &nbsp;·&nbsp; 0 metrics/dates altered
                        </span>
                      </div>
                      <ul style="margin:0 0 0 18px; padding:0; font-size:12px; line-height:1.45;">{changes_li}</ul>
                    </div>
                    """
                ),
                unsafe_allow_html=True,
            )

            left_col, right_col = st.columns(2, gap="medium")
            with left_col:
                st.markdown("**Original Resume**")
                st.markdown(_render_resume_paper_html(ledger, tailored=None, max_height_px=470), unsafe_allow_html=True)
            with right_col:
                st.markdown(f"**Tailored for {preview_tailored.target_company}** · `{preview_tailored.ats_coverage_score}% ATS`")
                st.markdown(
                    _render_resume_paper_html(ledger, tailored=preview_tailored, changes=changes, max_height_px=470),
                    unsafe_allow_html=True,
                )

            st.write("")
            exports = _ensure_resume_download_formats(preview_tailored, ledger, cfg)
            d1, d2, d3, d4, d5 = st.columns([1, 1, 1, 1, 1.35], gap="small")
            if "pdf" in exports:
                d1.download_button("⬇️ PDF", data=exports["pdf"][0], file_name=exports["pdf"][1], mime="application/pdf", width="stretch")
            else:
                d1.button("PDF N/A", disabled=True, width="stretch")
            if "docx" in exports:
                d2.download_button(
                    "⬇️ DOCX",
                    data=exports["docx"][0],
                    file_name=exports["docx"][1],
                    mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    width="stretch",
                )
            else:
                d2.button("DOCX N/A", disabled=True, width="stretch")
            d3.download_button("⬇️ MD", data=exports["md"][0], file_name=exports["md"][1], mime="text/markdown", width="stretch")
            d4.download_button("⬇️ TXT", data=exports["txt"][0], file_name=exports["txt"][1], mime="text/plain", width="stretch")

            # 1-Click Chrome Apply right inside the spotlight
            matching_rows = apps_df[apps_df["job_id"].astype(str) == jid] if not apps_df.empty else pd.DataFrame()
            if not matching_rows.empty:
                row_item = matching_rows.iloc[0]
                jp = _row_to_job_posting(row_item, discovered_map)
                if d5.button("🤖 Apply in Chrome", key=f"spotlight_apply_{jid}", type="primary", width="stretch"):
                    with st.spinner(f"Opening Chrome for {preview_tailored.target_company}..."):
                        res = apply_single_job(
                            job=jp,
                            tailored=preview_tailored,
                            ledger=ledger,
                            config=cfg,
                            fit_score=int(row_item["fit_score"] or 80),
                            notes=str(row_item["notes"] or ""),
                            skip_delay=True,
                        )
                    if res.success:
                        st.session_state["find_flash"] = f"✅ Chrome finished for **{preview_tailored.target_company}** ({res.status})."
                    else:
                        st.session_state["find_error"] = f"⚠️ {preview_tailored.target_company}: {res.error_message}"
                    st.rerun()
            elif "html" in exports:
                d5.download_button("⬇️ HTML", data=exports["html"][0], file_name=exports["html"][1], mime="text/html", width="stretch")

            with st.expander("More options (Clean ATS HTML & exact diff)"):
                st.download_button(
                    "⬇️ Download Clean ATS HTML (.html)",
                    data=exports["html"][0],
                    file_name=exports["html"][1],
                    mime="text/html",
                    width="stretch",
                )
                st.code(generate_resume_diff(ledger, preview_tailored) or "No changes.", language="diff")

        with cl_tab:
            matching_rows = apps_df[apps_df["job_id"].astype(str) == jid] if not apps_df.empty else pd.DataFrame()
            jp = (
                _row_to_job_posting(matching_rows.iloc[0], discovered_map)
                if not matching_rows.empty
                else JobPosting(
                    job_id=jid,
                    title=preview_tailored.target_title,
                    company=preview_tailored.target_company,
                    portal="direct",
                    job_url="",
                    description=preview_tailored.summary,
                )
            )
            if not preview_tailored.cover_letter_text:
                st.info("Generate a crisp, truth-grounded cover letter tailored to this exact job using only verified numbers and accomplishments.")
                if st.button("✨ Generate Cover Letter", key=f"gen_cl_{jid}", type="primary"):
                    with st.spinner(f"Writing cover letter for {preview_tailored.target_company}..."):
                        updated_t = generate_cover_letter(jp, preview_tailored, ledger, cfg)
                        tailored_cache[jid] = updated_t
                        st.session_state["tailored_cache"] = tailored_cache
                    st.rerun()
            else:
                paras_html = "".join(
                    f'<p style="margin:0 0 11px 0; color:#27272A;">{html.escape(p).replace(chr(10), "<br>")}</p>'
                    for p in preview_tailored.cover_letter_text.split("\n\n")
                    if p.strip()
                )
                st.markdown(
                    _html(
                        f"""
                        <div style="background:#FFFFFF; border:1px solid #E4E4E7; border-top:3px solid #10B981; border-radius:14px;
                                    padding:22px 26px; box-shadow:0 6px 20px rgba(24,24,27,0.05); color:#18181B;
                                    font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;
                                    font-size:13px; line-height:1.58; max-height:430px; overflow-y:auto;">
                          <div style="border-bottom:1px solid #E4E4E7; padding-bottom:8px; margin-bottom:14px;">
                            <div style="font-size:16px; font-weight:700; color:#111827;">{html.escape(ledger.full_name)}</div>
                            <div style="font-size:12px; color:#52525B;">Re: {html.escape(preview_tailored.target_title)} — {html.escape(preview_tailored.target_company)}</div>
                          </div>
                          {paras_html}
                        </div>
                        """
                    ),
                    unsafe_allow_html=True,
                )
                st.write("")
                cl_exports = _ensure_cover_letter_download_formats(preview_tailored, ledger, cfg)
                c1, c2, c3, c4, c5 = st.columns([1, 1, 1, 1, 1.2], gap="small")
                if "pdf" in cl_exports:
                    c1.download_button("⬇️ PDF", data=cl_exports["pdf"][0], file_name=cl_exports["pdf"][1], mime="application/pdf", width="stretch", key=f"cl_dl_pdf_{jid}")
                else:
                    c1.button("PDF N/A", disabled=True, width="stretch", key=f"cl_no_pdf_{jid}")
                if "docx" in cl_exports:
                    c2.download_button(
                        "⬇️ DOCX",
                        data=cl_exports["docx"][0],
                        file_name=cl_exports["docx"][1],
                        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        width="stretch",
                        key=f"cl_dl_docx_{jid}",
                    )
                else:
                    c2.button("DOCX N/A", disabled=True, width="stretch", key=f"cl_no_docx_{jid}")
                c3.download_button("⬇️ TXT", data=cl_exports["txt"][0], file_name=cl_exports["txt"][1], mime="text/plain", width="stretch", key=f"cl_dl_txt_{jid}")
                c4.download_button("⬇️ MD", data=cl_exports["md"][0], file_name=cl_exports["md"][1], mime="text/markdown", width="stretch", key=f"cl_dl_md_{jid}")
                if c5.button("🔄 Regenerate", key=f"regen_cl_{jid}", width="stretch"):
                    with st.spinner(f"Refreshing cover letter for {preview_tailored.target_company}..."):
                        updated_t = generate_cover_letter(jp, preview_tailored, ledger, cfg)
                        tailored_cache[jid] = updated_t
                        st.session_state["tailored_cache"] = tailored_cache
                    st.rerun()

                with st.expander("Edit cover letter wording"):
                    edited_cl = st.text_area("Cover letter text", value=preview_tailored.cover_letter_text, height=220, key=f"cl_edit_{jid}")
                    if st.button("💾 Save Cover Letter Edits", key=f"cl_save_{jid}"):
                        preview_tailored.cover_letter_text = edited_cl.strip()
                        preview_tailored.cover_letter_pdf_path = ""
                        preview_tailored.cover_letter_docx_path = ""
                        (cfg.resumes_dir / f"{preview_tailored.target_job_id}.json").write_text(
                            preview_tailored.model_dump_json(indent=2), encoding="utf-8"
                        )
                        tailored_cache[jid] = preview_tailored
                        st.session_state["tailored_cache"] = tailored_cache
                        st.rerun()


def _tab_find_and_apply(cfg: AppConfig, ledger: FactLedger | None) -> None:
    if not ledger:
        with st.container(border=True):
            st.info("Start on the **🏠 Home** tab by uploading your resume or loading the sample profile.")
        return

    if not _has_valid_api_key(cfg) and not _is_demo_mode():
        st.warning("Add your **Gemini API Key** on the **🏠 Home** tab first so Smart Apply can find and score jobs.")

    flash = st.session_state.pop("find_flash", None)
    if flash:
        st.success(flash)
    find_err = st.session_state.pop("find_error", None)
    if find_err:
        st.warning(find_err)

    # 1. Clean Search Strip
    with st.container(border=True):
        hdr_col, opt_col = st.columns([4, 1], vertical_alignment="center")
        with opt_col:
            with st.popover("⚙️ Options", width="stretch"):
                max_jobs = st.slider(
                    "Jobs to scan per search",
                    min_value=5,
                    max_value=200,
                    step=5,
                    value=max(5, min(200, cfg.default_max_jobs)),
                    key="search_max_jobs_slider",
                )
                use_jobspy = st.checkbox("Major Boards (LinkedIn, Indeed, Glassdoor, Naukri)", value=cfg.search_include_jobspy, key="search_opt_jobspy")
                use_remote = st.checkbox("Global Remote (Remotive, Himalayas, RemoteOK, Jobicy)", value=cfg.search_include_remote, key="search_opt_remote")
                use_xray = st.checkbox("Startup & Direct ATS (Greenhouse, Lever, Workable, Wellfound)", value=cfg.search_include_xray, key="search_opt_xray")
                if st.button("💾 Save Search Settings", key="save_search_opts_btn", width="stretch"):
                    _save_search_settings(cfg, int(max_jobs), use_jobspy, use_remote, use_xray)
                    st.session_state["find_flash"] = f"✅ Saved search settings: up to **{int(max_jobs)}** new jobs per search."
                    st.rerun()
                st.divider()
                full_run_clicked = st.button(
                    "🚀 One-Click Find, Tailor & Apply",
                    disabled=not _has_valid_api_key(cfg),
                    width="stretch",
                )
        with hdr_col:
            st.markdown("#### 🔎 Find & Apply")
            st.caption(
                f"Live verified jobs ({cfg.discovery_hours_old}h window · target up to **{max_jobs}** new jobs/search)."
            )

        q1, q2, q3 = st.columns([1.8, 1.5, 1.0], vertical_alignment="bottom")
        with q1:
            role_query = st.text_input(
                "What role?",
                value="",
                placeholder=", ".join(ledger.preferences.target_roles[:2]) or "e.g., Product Manager, Financial Analyst, Operations Lead",
            )
        with q2:
            loc_query = st.text_input(
                "Where?",
                value="",
                placeholder=", ".join(ledger.preferences.target_locations[:2]) or "e.g., Dublin, London, New York, Remote",
            )
        with q3:
            find_clicked = st.button(
                "🔎 Find Jobs",
                type="primary",
                disabled=not _has_valid_api_key(cfg),
                width="stretch",
            )

    progress_bar = st.empty()
    status_box = st.empty()

    if find_clicked or full_run_clicked:
        _save_search_settings(cfg, int(max_jobs), use_jobspy, use_remote, use_xray)
        bar = progress_bar.progress(3, text="Starting Smart Apply (3%)...")
        status_container = status_box.status("Searching live job boards...", expanded=True)

        def _on_event(evt: PipelineEvent) -> None:
            pct_val = int(round((evt.progress if evt.progress is not None else 0.05) * 100))
            pct_val = max(0, min(100, pct_val))
            bar.progress(pct_val, text=f"{pct_val}% · {evt.message}")
            with status_container:
                st.write(_format_friendly_event(evt))

        try:
            if find_clicked:
                disc_cnt, passed_pairs = discover_and_score_jobs(
                    config=cfg,
                    ledger=ledger,
                    max_jobs=max_jobs,
                    include_jobspy=use_jobspy,
                    include_remote_apis=use_remote,
                    include_ats_xray=use_xray,
                    role_override=role_query,
                    location_override=loc_query,
                    on_event=_on_event,
                )
                bar.progress(100, text="100% · Ready!")
                status_container.update(
                    label=f"✅ Checked {disc_cnt} fresh jobs · Found {len(passed_pairs)} strong matches!",
                    state="complete",
                    expanded=False,
                )
                st.session_state["find_flash"] = (
                    f"✅ Found **{len(passed_pairs)} matching jobs** out of **{disc_cnt}** scanned."
                )
                st.rerun()
            else:
                summary = run_pipeline(
                    config=cfg,
                    ledger=ledger,
                    max_jobs=max_jobs,
                    execute_apply=True,
                    generate_outreach=True,
                    include_jobspy=use_jobspy,
                    include_remote_apis=use_remote,
                    include_ats_xray=use_xray,
                    role_override=role_query,
                    location_override=loc_query,
                    on_event=_on_event,
                )
                bar.progress(100, text="100% · Finished!")
                status_container.update(
                    label=(
                        f"✅ Checked {summary.discovered_count} jobs · "
                        f"{summary.fit_passed_count} matches · {summary.tailored_count} tailored"
                    ),
                    state="complete",
                    expanded=False,
                )
                st.session_state["last_pipeline_summary"] = summary
                cache = dict(st.session_state.get("tailored_cache", {}))
                for it in summary.items:
                    if it.tailored is not None:
                        cache[it.job.job_id] = it.tailored
                st.session_state["tailored_cache"] = cache
                st.session_state["find_flash"] = (
                    f"✅ Batch complete: **{summary.fit_passed_count}** matches · "
                    f"**{summary.tailored_count}** tailored · **{summary.applied_count}** applied · "
                    f"**{summary.awaiting_copilot_count}** waiting for your click."
                )
                st.rerun()
        except Exception as exc:
            status_container.update(label="Run stopped with an error", state="error", expanded=True)
            st.error(f"Something went wrong: {exc}")

    apps_df = load_applications_log(cfg)
    discovered_map = load_discovered_jobs(cfg)
    tailored_cache: dict[str, TailoredResume] = dict(st.session_state.get("tailored_cache", {}))
    available_artifacts = _load_all_tailored_artifacts(tailored_cache, cfg)

    # Last Search Audit Strip (shows exact raw fetched vs deduped vs scored counts)
    if cfg.last_search_stats_path.exists():
        try:
            st_data = json.loads(cfg.last_search_stats_path.read_text(encoding="utf-8"))
            req_lim = st_data.get("requested_max_jobs", max_jobs)
            raw_cnt = st_data.get("raw_fetched", 0)
            uniq_cnt = st_data.get("unique_after_dedup", 0)
            scored_cnt = st_data.get("scored_count", 0)
            passed_cnt = st_data.get("fit_passed", 0)
            rej_cnt = st_data.get("fit_rejected", 0)
            src_cnt = st_data.get("sources_checked", 0)
            closed_cnt = st_data.get("closed_filtered", 0)
            st.caption(
                f"📊 **Last Search Receipt:** Target **{req_lim}** · Pulled **{raw_cnt}** raw across **{src_cnt}** source queries "
                f"→ **{uniq_cnt}** new unique ({closed_cnt} closed dropped) → Scored **{scored_cnt}** "
                f"(**{passed_cnt}** matched, **{rej_cnt}** skipped)"
            )
            per_src = st_data.get("per_source_counts") or {}
            if per_src:
                with st.expander(f"See exact per-board counts ({len(per_src)} queries)"):
                    src_df = pd.DataFrame(
                        [{"Source Query": k, "Jobs Returned": v} for k, v in per_src.items()]
                    ).sort_values(by="Jobs Returned", ascending=False)
                    st.dataframe(src_df, width="stretch", hide_index=True)
        except Exception:
            pass

    # 2. Resume Studio Spotlight (appears right below Search when opened/tailored)
    selected_jid = st.session_state.get("selected_preview_job_id")
    if selected_jid not in available_artifacts and available_artifacts:
        selected_jid = next(iter(available_artifacts.keys()))
        st.session_state["selected_preview_job_id"] = selected_jid

    preview_tailored = available_artifacts.get(selected_jid) if selected_jid else None
    if st.session_state.get("show_resume_spotlight") and preview_tailored is not None:
        _render_resume_spotlight(
            preview_tailored=preview_tailored,
            available_artifacts=available_artifacts,
            apps_df=apps_df,
            discovered_map=discovered_map,
            tailored_cache=tailored_cache,
            ledger=ledger,
            cfg=cfg,
        )

    # 3. Pending Chrome Co-pilot Confirmations
    if not apps_df.empty:
        awaiting_df = apps_df[apps_df["status"] == ApplicationStatus.AWAITING_COPILOT.value]
        if not awaiting_df.empty:
            with st.container(border=True):
                st.markdown(f"#### ⏳ Confirm Final Submit ({len(awaiting_df)})")
                st.caption("Smart Apply filled these forms in Chrome. Click confirm after pressing Submit in Chrome:")
                for idx, row in awaiting_df.iterrows():
                    c_txt, c_link, c_btn = st.columns([3.4, 1, 1.2], vertical_alignment="center")
                    with c_txt:
                        st.markdown(f"**{row['title']}** at **{row['company']}** · {row['fit_score']}% Fit")
                    with c_link:
                        st.link_button("↗ Open", str(row["job_url"]), width="stretch")
                    with c_btn:
                        if st.button("✅ Submitted", key=f"copilot_ok_{row['job_id']}", type="primary", width="stretch"):
                            apps_df.at[idx, "status"] = ApplicationStatus.APPLIED.value
                            apps_df.at[idx, "copilot_approved"] = True
                            save_applications_log(apps_df, cfg)
                            st.rerun()

    if apps_df.empty:
        if available_artifacts and not st.session_state.get("show_resume_spotlight"):
            if st.button(f"📄 Open Resume Studio ({len(available_artifacts)} saved)", width="stretch"):
                st.session_state["show_resume_spotlight"] = True
                st.rerun()
        st.info("Click **🔎 Find Jobs** above to pull fresh matching roles.")
        return

    # 4. Focused Job Queue Bar (Ready / Applied / Skipped + Clean Batch CTA)
    applied_statuses = {
        ApplicationStatus.APPLIED.value,
        ApplicationStatus.OUTREACH_SENT.value,
        ApplicationStatus.RECRUITER_REPLIED.value,
        ApplicationStatus.INTERVIEW.value,
    }
    skipped_df = apps_df[apps_df["status"] == ApplicationStatus.FIT_REJECTED.value].copy()
    applied_df = apps_df[apps_df["status"].isin(applied_statuses)].copy()
    ready_df = apps_df[
        (~apps_df["status"].isin(applied_statuses)) & (apps_df["status"] != ApplicationStatus.FIT_REJECTED.value)
    ].copy()
    ready_df = ready_df.sort_values(by=["fit_score", "ats_score"], ascending=[False, False])

    view_labels = {
        "ready": f"🎯 Ready ({len(ready_df)})",
        "applied": f"✅ Applied ({len(applied_df)})",
        "skipped": f"⏭️ Skipped ({len(skipped_df)})",
    }

    bar_l, bar_mid, bar_r = st.columns([2.2, 1.1, 1.1], vertical_alignment="center")
    with bar_l:
        selected_view = (
            st.segmented_control(
                "Queue filter",
                options=["ready", "applied", "skipped"],
                default="ready",
                format_func=lambda k: view_labels[k],
                key="search_apply_view_filter",
                label_visibility="collapsed",
            )
            or "ready"
        )
    with bar_mid:
        if available_artifacts:
            btn_lbl = "📄 Hide Studio" if st.session_state.get("show_resume_spotlight") else f"📄 Resumes ({len(available_artifacts)})"
            if st.button(btn_lbl, key="toggle_studio_btn", width="stretch"):
                st.session_state["show_resume_spotlight"] = not bool(st.session_state.get("show_resume_spotlight"))
                st.rerun()
    with bar_r:
        ready_to_apply = ready_df[
            ready_df["status"].isin([ApplicationStatus.FIT_PASSED.value, ApplicationStatus.TAILORED.value])
        ]
        batch_n = min(5, len(ready_to_apply))
        with st.popover(f"⚡ Batch ({len(ready_to_apply)})", width="stretch", disabled=ready_to_apply.empty or _is_demo_mode()):
            if st.button(f"🤖 Auto-Apply Top {batch_n}", type="primary", disabled=batch_n == 0 or _is_demo_mode(), width="stretch"):
                abar = progress_bar.progress(5, text="Opening Chrome auto-applier...")
                remaining_cap = max(1, cfg.max_daily_applications - count_todays_applications(cfg))
                run_n = min(batch_n, remaining_cap)
                for i, (_, r) in enumerate(ready_to_apply.head(run_n).iterrows(), 1):
                    jp = _row_to_job_posting(r, discovered_map)
                    t_res = _tailor_or_load_for_row(r, jp, tailored_cache, ledger, cfg)
                    apply_single_job(
                        job=jp,
                        tailored=t_res,
                        ledger=ledger,
                        config=cfg,
                        fit_score=int(r["fit_score"] or 80),
                        notes=str(r["notes"] or ""),
                    )
                    abar.progress(int((i / max(1, run_n)) * 100), text=f"Processed {i}/{run_n}: {jp.company}")
                st.session_state["find_flash"] = f"✅ Processed {run_n} applications in Chrome!"
                st.rerun()

            untailored_rows = ready_df[ready_df["resume_path"].fillna("") == ""]
            if st.button(f"✨ Tailor All Ready ({len(untailored_rows)})", disabled=untailored_rows.empty, width="stretch"):
                bbar = progress_bar.progress(5, text="Tailoring resumes...")
                total_u = len(untailored_rows)
                for i, (_, r) in enumerate(untailored_rows.iterrows(), 1):
                    jp = _row_to_job_posting(r, discovered_map)
                    t_res, _ = tailor_and_draft_job(
                        job=jp,
                        ledger=ledger,
                        config=cfg,
                        fit_score=int(r["fit_score"] or 80),
                        recommended_angle=str(r["resume_angle"] or "Impact & Delivery"),
                        reasoning=str(r["notes"] or ""),
                    )
                    tailored_cache[jp.job_id] = t_res
                    bbar.progress(int((i / total_u) * 100), text=f"Tailored {i}/{total_u}: {jp.company}")
                st.session_state["tailored_cache"] = tailored_cache
                if total_u:
                    st.session_state["selected_preview_job_id"] = str(untailored_rows.iloc[0]["job_id"])
                    st.session_state["show_resume_spotlight"] = True
                st.session_state["find_flash"] = f"✅ Tailored {total_u} resumes & recruiter notes!"
                st.rerun()

    # 5. Render Active Queue View
    if selected_view == "skipped":
        if skipped_df.empty:
            st.info("No skipped jobs yet.")
        else:
            sk_table = pd.DataFrame(
                {
                    "Company": skipped_df["company"],
                    "Job Title": skipped_df["title"],
                    "Portal": skipped_df["portal"],
                    "Match %": skipped_df["fit_score"],
                    "Reason": skipped_df["notes"].fillna("").astype(str).str.slice(0, 120),
                    "Link": skipped_df["job_url"],
                }
            )
            st.dataframe(
                sk_table,
                width="stretch",
                hide_index=True,
                column_config={"Link": st.column_config.LinkColumn("Link")},
            )
            r_col1, r_col2 = st.columns([3, 1], vertical_alignment="bottom")
            with r_col1:
                sk_indices = list(skipped_df.index)
                restore_idx = st.selectbox(
                    "Want to apply to one of these anyway?",
                    options=sk_indices,
                    format_func=lambda i: f"{skipped_df.at[i, 'company']} — {skipped_df.at[i, 'title']} ({skipped_df.at[i, 'fit_score']}% Fit)",
                    key="restore_skipped_select",
                )
            with r_col2:
                if st.button("↩️ Move to Ready", key="restore_skipped_btn", width="stretch"):
                    apps_df.at[restore_idx, "status"] = ApplicationStatus.FIT_PASSED.value
                    save_applications_log(apps_df, cfg)
                    st.session_state["find_flash"] = f"✅ Moved **{apps_df.at[restore_idx, 'company']}** back to Ready!"
                    st.rerun()
        return

    view_df = ready_df if selected_view == "ready" else applied_df.sort_values(by=["fit_score"], ascending=False)
    if view_df.empty:
        msg = "No jobs waiting here. Click **🔎 Find Jobs** above!" if selected_view == "ready" else "No completed applications yet."
        st.info(msg)
        return

    limit_key = f"queue_limit_{selected_view}"
    current_limit = int(st.session_state.get(limit_key, 8))

    for idx, row in view_df.head(current_limit).iterrows():
        jid = str(row["job_id"])
        jp = _row_to_job_posting(row, discovered_map)
        resume_path_str = str(row.get("resume_path") or "")
        has_tailored = (jid in available_artifacts) or bool(resume_path_str and Path(resume_path_str).exists())
        ats_val = float(row["ats_score"] or 0.0)
        friendly_st = _FRIENDLY_STATUS_LABELS.get(str(row["status"]), str(row["status"]))

        with st.container(border=True):
            info_col, act_col = st.columns([3.1, 1.5], gap="medium", vertical_alignment="center")
            with info_col:
                badges = [f'<span class="sa-pill-green">{int(row["fit_score"])}% Match</span>']
                if ats_val > 0:
                    badges.append(f'<span class="sa-pill-indigo">Resume {ats_val:.0f}%</span>')
                if str(row["status"]) != ApplicationStatus.FIT_PASSED.value:
                    badges.append(f'<span class="sa-pill-muted">{html.escape(friendly_st)}</span>')
                st.markdown(
                    _html(
                        f"""
                        <div style="font-size:15px; font-weight:700; color:#18181B; line-height:1.25;">{html.escape(str(row['title']))}</div>
                        <div style="font-size:12.5px; color:#52525B; margin:2px 0 6px 0;">
                          <strong>{html.escape(str(row['company']))}</strong> · {html.escape(jp.location)} · {html.escape(str(row['portal']).title())}
                        </div>
                        <div style="display:flex; gap:6px; flex-wrap:wrap;">{"".join(badges)}</div>
                        """
                    ),
                    unsafe_allow_html=True,
                )
                note_txt = str(row.get("notes") or "").strip()
                if note_txt:
                    st.caption(note_txt[:140] + ("..." if len(note_txt) > 140 else ""))

            with act_col:
                if has_tailored:
                    if st.button("🤖 Apply in Chrome", key=f"card_apply_{jid}", type="primary", width="stretch"):
                        _apply_job_for_row(row, jp, tailored_cache, ledger, cfg)
                    sub1_lbl = "📄 Preview"
                    sub1_fn = "preview"
                else:
                    if st.button("✨ Tailor & Preview", key=f"card_tailor_{jid}", type="primary", width="stretch"):
                        with st.spinner(f"Tailoring resume for {row['company']}..."):
                            _tailor_or_load_for_row(row, jp, tailored_cache, ledger, cfg)
                        st.session_state["selected_preview_job_id"] = jid
                        st.session_state["show_resume_spotlight"] = True
                        st.session_state["find_flash"] = f"✅ Tailored resume ready for **{row['company']}**!"
                        st.rerun()
                    sub1_lbl = "🤖 Apply"
                    sub1_fn = "apply"

                sub1, sub2, sub3 = st.columns([1.15, 0.9, 0.65], gap="small")
                with sub1:
                    btn_key = f"card_tailor_{jid}" if sub1_fn == "preview" else f"card_apply_{jid}"
                    if st.button(sub1_lbl, key=btn_key, width="stretch"):
                        if sub1_fn == "preview":
                            with st.spinner(f"Loading resume for {row['company']}..."):
                                _tailor_or_load_for_row(row, jp, tailored_cache, ledger, cfg)
                            st.session_state["selected_preview_job_id"] = jid
                            st.session_state["show_resume_spotlight"] = True
                            st.rerun()
                        else:
                            _apply_job_for_row(row, jp, tailored_cache, ledger, cfg)
                with sub2:
                    raw_app_url = (jp.apply_url or "").strip()
                    direct_url = raw_app_url if raw_app_url.lower() not in {"", "nan", "none", "null"} else str(row["job_url"])
                    link_lbl = "↗ Apply" if direct_url != str(row["job_url"]) else "↗ Job"
                    st.link_button(link_lbl, direct_url, width="stretch")
                with sub3:
                    if st.button("✕", key=f"card_skip_{jid}", help="Skip this job", width="stretch"):
                        apps_df.at[idx, "status"] = ApplicationStatus.FIT_REJECTED.value
                        apps_df.at[idx, "notes"] = "Skipped by user."
                        save_applications_log(apps_df, cfg)
                        st.rerun()

    if len(view_df) > current_limit:
        if st.button(f"Show more ({len(view_df) - current_limit} remaining)", width="stretch"):
            st.session_state[limit_key] = current_limit + 12
            st.rerun()


def _tab_messages(cfg: AppConfig) -> None:
    st.markdown("#### Recruiter Messages Ready to Send")
    st.caption("Short, specific notes referencing your real achievements — no generic AI fluff.")

    drafts = load_outreach_queue(cfg)
    if not drafts:
        with st.container(border=True):
            st.info("No messages drafted yet. Run a search on the **🔎 Search & Apply** tab to generate recruiter notes automatically.")
        return

    status_choices = [s.value for s in OutreachStatus]
    for idx, draft in enumerate(drafts):
        friendly_st = _OUTREACH_FRIENDLY.get(draft.status, draft.status)
        with st.container(border=True):
            h_l, h_r = st.columns([3, 1])
            with h_l:
                st.markdown(f"**{draft.company} — {draft.role_title}**")
                st.caption(f"To: {draft.contact_name} · {draft.contact_title}")
            with h_r:
                note_len_preview = len(draft.connection_note.strip())
                st.markdown(
                    f'<div style="text-align:right;"><span class="sa-pill-green">{note_len_preview} / {MAX_LINKEDIN_NOTE_CHARS} chars ✓</span> '
                    f'<span class="sa-pill-indigo">{html.escape(friendly_st)}</span></div>',
                    unsafe_allow_html=True,
                )

            with st.expander("Review, Edit or Send", expanded=(idx == 0)):
                c1, c2 = st.columns([1.8, 1.2])
                with c1:
                    contact_name = st.text_input("Contact Name", value=draft.contact_name, key=f"oname_{draft.outreach_id}")
                    contact_title = st.text_input("Role", value=draft.contact_title, key=f"otitle_{draft.outreach_id}")
                    linkedin_url = st.text_input("LinkedIn Link", value=draft.contact_linkedin_url, key=f"oli_{draft.outreach_id}")
                with c2:
                    contact_email_val = st.text_input(
                        "Recruiter Email",
                        value=draft.contact_email,
                        placeholder="recruiter@company.com",
                        key=f"oemail_{draft.outreach_id}",
                    )
                    cur_idx = status_choices.index(draft.status) if draft.status in status_choices else 0
                    new_status = st.selectbox(
                        "Outcome",
                        status_choices,
                        index=cur_idx,
                        format_func=lambda s: _OUTREACH_FRIENDLY.get(s, s),
                        key=f"ost_{draft.outreach_id}",
                    )
                    if st.button("🔍 Find Recruiter", key=f"find_rec_{draft.outreach_id}", width="stretch"):
                        found = asyncio.run(find_recruiter_via_browser_async(draft.company, draft.role_title, cfg))
                        draft.contact_name = found["contact_name"]
                        draft.contact_title = found["contact_title"]
                        draft.contact_linkedin_url = found["contact_linkedin_url"]
                        upsert_outreach_draft(draft, cfg)
                        st.rerun()

                note_val = st.text_area(
                    "Short LinkedIn Connection Note (280 character limit)",
                    value=draft.connection_note,
                    height=85,
                    key=f"onote_{draft.outreach_id}",
                )
                subj_val = st.text_input("Email Subject", value=draft.cold_email_subject, key=f"osubj_{draft.outreach_id}")
                body_val = st.text_area("Follow-Up Email", value=draft.cold_email_body, height=140, key=f"obody_{draft.outreach_id}")

                def _sync_draft_fields(target_status: str | None = None) -> None:
                    draft.contact_name = contact_name.strip()
                    draft.contact_title = contact_title.strip()
                    draft.contact_linkedin_url = linkedin_url.strip()
                    draft.contact_email = contact_email_val.strip()
                    draft.connection_note = enforce_note_limit(note_val, MAX_LINKEDIN_NOTE_CHARS)
                    draft.cold_email_subject = subj_val.strip()
                    draft.cold_email_body = body_val.strip()
                    if target_status is not None:
                        draft.status = target_status
                    drafts[idx] = draft
                    save_outreach_queue(drafts, cfg)

                b1, b2 = st.columns(2)
                with b1:
                    if st.button("💾 Save Edits & Outcome", key=f"save_out_{draft.outreach_id}", width="stretch"):
                        _sync_draft_fields(target_status=new_status)

                        apps_df = load_applications_log(cfg)
                        if not apps_df.empty and draft.job_id in set(apps_df["job_id"].astype(str)):
                            row_idx = apps_df.index[apps_df["job_id"].astype(str) == draft.job_id][0]
                            apps_df.at[row_idx, "outreach_status"] = new_status
                            if new_status == OutreachStatus.REPLIED.value:
                                apps_df.at[row_idx, "status"] = ApplicationStatus.RECRUITER_REPLIED.value
                            elif new_status == OutreachStatus.INTERVIEW.value:
                                apps_df.at[row_idx, "status"] = ApplicationStatus.INTERVIEW.value
                            elif new_status == OutreachStatus.SENT.value:
                                apps_df.at[row_idx, "status"] = ApplicationStatus.OUTREACH_SENT.value
                            save_applications_log(apps_df, cfg)
                        st.success("Saved!")
                        st.rerun()
                with b2:
                    if st.button("📨 Open LinkedIn & Paste Note", key=f"send_out_{draft.outreach_id}", type="primary", width="stretch"):
                        try:
                            _sync_draft_fields()
                            updated = send_linkedin_outreach(draft, cfg)
                            st.success(f"Done! Status: {_OUTREACH_FRIENDLY.get(updated.status, updated.status)}")
                        except Exception as exc:
                            st.error(f"Could not open Chrome: {exc}")

                e1, e2, e3 = st.columns(3, gap="small")
                with e1:
                    st.link_button(
                        "📧 Open in Gmail",
                        build_gmail_compose_url(contact_email_val, subj_val, body_val),
                        width="stretch",
                    )
                with e2:
                    st.link_button(
                        "✉️ Open Mail App",
                        build_mailto_url(contact_email_val, subj_val, body_val),
                        width="stretch",
                    )
                with e3:
                    can_smtp = cfg.smtp_configured and bool(contact_email_val.strip())
                    smtp_help = (
                        "Send directly via configured SMTP"
                        if can_smtp
                        else "Enter Recruiter Email and configure SMTP under Home -> Settings & Automation"
                    )
                    if st.button(
                        "📤 Send Direct (SMTP)",
                        key=f"smtp_send_{draft.outreach_id}",
                        disabled=not can_smtp,
                        help=smtp_help,
                        width="stretch",
                    ):
                        try:
                            _sync_draft_fields()
                            sent_draft = send_cold_email_via_smtp(draft, cfg)
                            st.success(f"✅ Email sent to {sent_draft.contact_email}!")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Could not send email via SMTP: {exc}")


def _tab_results(cfg: AppConfig) -> None:
    st.markdown("#### Your Progress & Callbacks")
    st.caption("See how many jobs you found, tailored, applied to, and turned into recruiter conversations.")

    today_cnt = count_todays_applications(cfg)
    daily_goal = 50
    with st.container(border=True):
        g_l, g_r = st.columns([3, 1])
        with g_l:
            st.markdown(f"**Daily Apply Goal: {today_cnt} / {daily_goal} minimum applies today**")
            st.caption(f"Daily safety limit is set to {cfg.max_daily_applications} applies/day.")
        with g_r:
            pct_goal = min(100, int(round((today_cnt / daily_goal) * 100)))
            st.markdown(f"<div style='text-align:right; font-weight:700; color:#059669;'>{pct_goal}% of goal</div>", unsafe_allow_html=True)
        st.progress(min(1.0, today_cnt / daily_goal))

    metrics = compute_funnel_metrics(cfg)
    funnel = metrics["funnel"]
    friendly_stage_map = {
        "Discovered": "Jobs Found",
        "Fit Passed": "Good Matches",
        "Applied": "Applied",
        "Outreach Sent": "Messaged",
        "Recruiter Replied": "Replies",
        "Interview": "Interviews",
    }

    cols = st.columns(6)
    for i, (key, count) in enumerate(funnel.items()):
        with cols[i]:
            st.markdown(
                _html(
                    f"""
                    <div class="sa-stat-card">
                      <div class="sa-stat-val">{count}</div>
                      <div class="sa-stat-lbl">{html.escape(friendly_stage_map.get(key, key))}</div>
                    </div>
                    """
                ),
                unsafe_allow_html=True,
            )

    tailored_cnt = metrics.get("tailored_count", 0)
    rejected_cnt = metrics.get("rejected_count", 0)
    st.caption(
        f"Summary: **{funnel['Discovered']}** checked · **{tailored_cnt}** tailored resumes created · "
        f"**{rejected_cnt}** skipped as low match."
    )

    chart_df = pd.DataFrame(
        {
            "Stage": [friendly_stage_map.get(k, k) for k in funnel.keys()],
            "Count": list(funnel.values()),
        }
    ).set_index("Stage")
    with st.container(border=True):
        st.markdown("**Job Pipeline Funnel**")
        st.bar_chart(chart_df, height=230)

    c_left, c_right = st.columns(2, gap="medium")
    with c_left:
        with st.container(border=True):
            st.markdown("**Which Resume Style Gets More Replies?**")
            ab_rows = metrics["ab_angles"]
            if ab_rows:
                for row in ab_rows:
                    pct = float(row["reply_rate_pct"])
                    st.caption(
                        f"{row['resume_angle']} — **{pct}% reply rate** ({row['replies']} of {row['applications']})"
                    )
                    st.progress(min(1.0, pct / 100.0))
            else:
                st.info("Once you apply to jobs, you'll see which resume positioning gets the most replies.")

    with c_right:
        with st.container(border=True):
            st.markdown("**Where Jobs Came From**")
            portal_rows = metrics["portals"]
            if portal_rows:
                portal_df = pd.DataFrame(portal_rows).rename(columns={"portal": "Job Board", "count": "Jobs"})
                st.dataframe(portal_df, width="stretch", hide_index=True)
            else:
                st.info("No jobs logged yet.")

    with st.container(border=True):
        f_col1, f_col2 = st.columns([2, 1.5])
        with f_col1:
            st.markdown("**All Checked Jobs**")
        with f_col2:
            filter_choice = st.radio(
                "Show",
                ["All", "Matches & Applied", "Skipped"],
                horizontal=True,
                label_visibility="collapsed",
            )

        apps_df = load_applications_log(cfg)
        if not apps_df.empty:
            filtered_df = apps_df.copy()
            if filter_choice == "Matches & Applied":
                filtered_df = filtered_df[filtered_df["status"] != ApplicationStatus.FIT_REJECTED.value]
            elif filter_choice == "Skipped":
                filtered_df = filtered_df[filtered_df["status"] == ApplicationStatus.FIT_REJECTED.value]

            if filtered_df.empty:
                st.info(f"No jobs in '{filter_choice}' yet.")
            else:
                display_df = pd.DataFrame(
                    {
                        "Company": filtered_df["company"],
                        "Job Title": filtered_df["title"],
                        "Job Board": filtered_df["portal"],
                        "Match %": filtered_df["fit_score"],
                        "Resume %": filtered_df["ats_score"],
                        "Status": filtered_df["status"].map(lambda s: _FRIENDLY_STATUS_LABELS.get(str(s), str(s))),
                        "Notes": filtered_df["notes"].fillna("").astype(str).str.slice(0, 120),
                        "Job Link": filtered_df["job_url"],
                    }
                )
                st.dataframe(
                    display_df,
                    width="stretch",
                    hide_index=True,
                    column_config={"Job Link": st.column_config.LinkColumn("Job Link")},
                )
            with st.expander("Advanced: Edit Raw Application Records"):
                edited_df = st.data_editor(apps_df, width="stretch")
                if st.button("Save Raw Records"):
                    save_applications_log(edited_df, cfg)
                    st.success("Saved!")
                    st.rerun()
        else:
            st.info("No activity yet — find jobs on the **🔎 Search & Apply** tab.")


def main() -> None:
    cfg = _get_config()
    ledger = load_fact_ledger(cfg)

    _render_top_bar(cfg, ledger)

    tab1, tab2, tab3, tab4 = st.tabs(
        [
            "🏠 Home",
            "🔎 Search & Apply",
            "✉️ Recruiter Bypass",
            "📊 Callback Analytics",
        ]
    )
    with tab1:
        _tab_home_setup(cfg, ledger)
    with tab2:
        _tab_find_and_apply(cfg, ledger)
    with tab3:
        _tab_messages(cfg)
    with tab4:
        _tab_results(cfg)


if __name__ == "__main__":
    main()
