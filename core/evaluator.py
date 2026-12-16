"""Pillar 3: Culture, WLB, Work-Authorization & Role-Fit Gate."""

from __future__ import annotations

import re

from core.config import AppConfig, generate_with_fallback, get_gemini_client
from core.models import FactLedger, FitEvaluation, JobPosting


def has_minimal_role_relevance(job: JobPosting, ledger: FactLedger) -> bool:
    """Fast deterministic pre-check skipping obviously off-domain postings before calling Gemini."""
    title_l = (job.title or "").lower()
    desc_l = (job.description or "").lower()
    if len(desc_l.strip()) < 80:
        return True  # Short/missing description handled by evaluator or enrichment

    role_tokens: set[str] = set()
    for role in ledger.preferences.target_roles:
        for tok in re.findall(r"[a-z0-9]+", role.lower()):
            if len(tok) > 2 and tok not in {"senior", "staff", "lead", "principal", "manager", "engineer", "director"}:
                role_tokens.add(tok)

    skill_tokens = {
        tok
        for s in [*ledger.core_skills[:20], *ledger.domain_tags]
        for tok in re.findall(r"[a-z0-9]+", s.lower())
        if len(tok) > 2
    }

    haystack = f"{title_l} {desc_l[:2500]}"
    role_hits = sum(1 for tok in role_tokens if tok in haystack)
    skill_hits = sum(1 for tok in skill_tokens if tok in haystack)
    return role_hits >= 1 or skill_hits >= 2


def check_hard_exclusions(job: JobPosting, ledger: FactLedger) -> list[str]:
    """Deterministic pre-filter checking excluded companies and keywords."""
    triggers: list[str] = []
    company_lower = job.company.strip().lower()
    for excluded_co in ledger.preferences.excluded_companies:
        if excluded_co.strip() and excluded_co.strip().lower() in company_lower:
            triggers.append(f"Excluded company match: {excluded_co}")

    haystack = f"{job.title}\n{job.location}\n{job.description}".lower()
    for kw in ledger.preferences.excluded_keywords:
        cleaned = kw.strip().lower()
        if cleaned and cleaned in haystack:
            triggers.append(f"Excluded keyword match: {kw}")

    if ledger.preferences.remote_only and not job.is_remote and "remote" not in job.location.lower():
        triggers.append("Non-remote role while remote_only=true")

    return triggers


def heuristic_job_fit(job: JobPosting, ledger: FactLedger, config: AppConfig) -> FitEvaluation:
    """Deterministic fallback scorer when all Gemini endpoints are temporarily unavailable (503/429)."""
    title_l = (job.title or "").lower()
    desc_l = (job.description or "").lower()
    loc_l = (job.location or "").lower()
    haystack = f"{title_l} {desc_l[:3500]}"

    role_tokens = {
        tok
        for role in ledger.preferences.target_roles
        for tok in re.findall(r"[a-z0-9]+", role.lower())
        if len(tok) > 2 and tok not in {"senior", "staff", "lead", "principal", "manager", "engineer"}
    }
    skill_tokens = [s for s in ledger.core_skills if s.strip()]
    matched_skills = [s for s in skill_tokens if s.lower() in haystack]
    role_hits = sum(1 for tok in role_tokens if tok in title_l)

    role_score = min(100, 45 + role_hits * 18 + min(len(matched_skills), 6) * 5)
    loc_ok = (
        job.is_remote
        or "remote" in loc_l
        or any(t.lower() in loc_l for t in ledger.preferences.target_locations if t.strip())
    )
    wlb_penalty = 20 if any(bad in haystack for bad in ("24/7", "rotational shift", "night shift", "weekend shift")) else 0
    wlb_score = max(40, 82 - wlb_penalty)
    overall = int(round(0.70 * role_score + 0.20 * wlb_score + (10 if loc_ok else 0)))
    overall = max(0, min(100, overall))

    return FitEvaluation(
        score=overall,
        passed=overall >= config.min_fit_score,
        role_fit_score=role_score,
        wlb_score=wlb_score,
        authorization_feasible=True,
        authorization_notes="Scored via fast local fallback during Gemini 503 spike.",
        compensation_alignment="unspecified",
        positive_signals=matched_skills[:6],
        red_flags=["On-site outside preferred locations"] if not loc_ok else [],
        exclusion_triggers=[],
        recommended_angle=(ledger.domain_tags[0] if ledger.domain_tags else "Impact & Delivery"),
        reasoning=(
            f"Matched skills ({', '.join(matched_skills[:5]) or 'role title alignment'}) "
            f"in {job.location}."
        ),
    )


def evaluate_job_fit(
    job: JobPosting,
    ledger: FactLedger,
    config: AppConfig,
    client=None,
) -> FitEvaluation:
    """Score a JD (0-100) using Gemini structured output (with deterministic 503 fallback)."""
    hard_triggers = check_hard_exclusions(job, ledger)
    if hard_triggers:
        return FitEvaluation(
            score=0,
            passed=False,
            role_fit_score=0,
            wlb_score=0,
            authorization_feasible=False,
            authorization_notes="Blocked by user hard exclusion rules before LLM scoring.",
            compensation_alignment="unspecified",
            positive_signals=[],
            red_flags=hard_triggers,
            exclusion_triggers=hard_triggers,
            recommended_angle="None",
            reasoning="; ".join(hard_triggers),
        )

    if not has_minimal_role_relevance(job, ledger):
        return FitEvaluation(
            score=20,
            passed=False,
            role_fit_score=15,
            wlb_score=50,
            authorization_feasible=True,
            authorization_notes="Skipped fast pre-filter (off-domain role/skills).",
            compensation_alignment="unspecified",
            positive_signals=[],
            red_flags=["Off-domain title/skills mismatch"],
            exclusion_triggers=[],
            recommended_angle="None",
            reasoning="Fast pre-filter: role title and description do not overlap with your target domain or skills.",
        )

    gemini = client or get_gemini_client(config)
    comp_floor = ledger.preferences.compensation.min_annual
    comp_target = ledger.preferences.compensation.target_annual
    if comp_target and comp_floor > comp_target:
        comp_floor = comp_target

    location_rule = (
        "Candidate requires REMOTE ONLY."
        if ledger.preferences.remote_only
        else (
            f"Candidate accepts BOTH Remote AND on-site/hybrid roles in: "
            f"{', '.join(ledger.preferences.target_locations) or ledger.location}. "
            f"Do NOT penalize on-site/hybrid jobs located in those cities!"
        )
    )

    prompt = f"""
You are a rigorous executive career strategist evaluating whether a candidate should invest time applying to a job.
Score this job posting from 0 to 100 across Role Fit, Work-Life Balance (WLB), Compensation Alignment, and Work Authorization feasibility.

EVALUATION CRITERIA:
1. **Role & Skill Alignment (`role_fit_score`)**: Match against candidate's verified roles, domain tags, core skills, and seniority.
2. **Location & Remote Rule**: {location_rule}
3. **Role Exclusions**: Penalize or fail if the JD requires excluded items ({", ".join(ledger.preferences.excluded_keywords) or "None specified"}).
4. **Work-Authorization & Global Remote Feasibility (`authorization_feasible`)**:
   - Candidate authorizations: {", ".join(ledger.preferences.work_authorizations) or ledger.location}
   - Candidate location: {ledger.location}
   - Visa sponsorship required: {ledger.preferences.visa_sponsorship_required}
   - Accepts B2B Contractor / Employer of Record (Deel, Remote.com, Oyster): {ledger.preferences.compensation.accepts_b2b_eor}
5. **Work-Life Balance & Culture (`wlb_score`)**:
   - Penalize 24/7 rotational shifts, mandatory weekend coverage, "wear 10 hats 60+ hrs/week", toxic hustle cues, or unpaid trials.
6. **Compensation Tier (`compensation_alignment`)**: Compare JD salary ({job.salary_text or "Not listed"}) against candidate floor ({ledger.preferences.compensation.currency} {comp_floor}).
7. **Recommended Resume Angle (`recommended_angle`)**: Propose a concise 2-4 word positioning angle for A/B callback tracking.

CANDIDATE FACT LEDGER SUMMARY:
- Headline: {ledger.headline}
- Summary: {ledger.summary}
- Domains: {", ".join(ledger.domain_tags)}
- Core Skills: {", ".join(ledger.core_skills)}
- Target Roles: {", ".join(ledger.preferences.target_roles)}
- Verified Experience Titles: {", ".join(f"{e.title} @ {e.company}" for e in ledger.experiences)}

JOB POSTING:
- Title: {job.title}
- Company: {job.company}
- Portal: {job.portal}
- Location: {job.location} (Remote: {job.is_remote})
- Salary: {job.salary_text or "Unspecified"}
- Description:
\"\"\"
{job.description[:6000]}
\"\"\"
"""

    try:
        response = generate_with_fallback(
            gemini,
            config.gemini_model,
            prompt,
            config={
                "response_mime_type": "application/json",
                "response_schema": FitEvaluation,
                "temperature": 0.1,
            },
        )

        if getattr(response, "parsed", None) is not None:
            evaluation = FitEvaluation.model_validate(response.parsed)
        else:
            evaluation = FitEvaluation.model_validate_json(response.text)
    except Exception:
        return heuristic_job_fit(job, ledger, config)

    # Enforce deterministic policy gate on top of model score
    evaluation.passed = (
        evaluation.score >= config.min_fit_score
        and evaluation.authorization_feasible
        and len(evaluation.exclusion_triggers) == 0
    )
    return evaluation
