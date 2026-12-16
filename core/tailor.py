"""Pillar 4: Anti-AI-Slop Truth-Grounded Resume Tailor, Hallucination Guard & PDF/DOCX Generator."""

from __future__ import annotations

import ctypes.util
import difflib
import html
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from pydantic import BaseModel, Field

from core.config import AppConfig, detect_chrome_paths, generate_with_fallback, get_gemini_client
from core.discovery import detect_preferred_resume_format
from core.models import (
    FactLedger,
    HallucinationReport,
    JDKeywordAnalysis,
    JobPosting,
    TailoredDraftPayload,
    TailoredExperience,
    TailoredResume,
)
from core.onboarding import extract_numeric_tokens

_AI_SLOP_PHRASES = (
    "delve",
    "tapestry",
    "synergy",
    "synergize",
    "testament",
    "rockstar",
    "ninja",
    "guru",
    "results-driven professional",
    "dynamic self-starter",
    "think outside the box",
    "game-changer",
    "spearheaded paradigm",
    "leveraged cutting-edge",
    "proven track record of success",
    "detail-oriented team player",
)

_YEAR_PATTERN = re.compile(r"\b(?:19|20)\d{2}\b")


def _normalize_company(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def _normalize_metric_token(token: str) -> str:
    cleaned = re.sub(r"[\s,]+", "", (token or "").lower())
    return cleaned.rstrip("+")


def _build_verified_metric_set(ledger: FactLedger) -> set[str]:
    """Collect every verified metric/numeric token from the candidate's Fact Ledger."""
    tokens: set[str] = set()
    for m in ledger.verified_metrics:
        norm = _normalize_metric_token(m)
        if norm:
            tokens.add(norm)
    sources = [ledger.summary, ledger.headline, ledger.raw_resume_text]
    for exp in ledger.experiences:
        sources.append(exp.start_date)
        sources.append(exp.end_date)
        sources.extend(exp.bullets)
        for m in exp.metrics:
            norm = _normalize_metric_token(m)
            if norm:
                tokens.add(norm)
    for src in sources:
        for tok in extract_numeric_tokens(src or ""):
            norm = _normalize_metric_token(tok)
            if norm:
                tokens.add(norm)
        for yr in _YEAR_PATTERN.findall(src or ""):
            tokens.add(yr)
    return tokens


def detect_ai_slop(text: str) -> list[str]:
    """Detect banned cliché/AI-slop phrases in generated resume text."""
    lower = (text or "").lower()
    return [phrase for phrase in _AI_SLOP_PHRASES if phrase in lower]


def verify_truth_grounding(
    draft: TailoredDraftPayload,
    ledger: FactLedger,
) -> HallucinationReport:
    """Deterministic Hallucination Guard ensuring 100% of metrics, companies, titles, and dates match FactLedger."""
    violations: list[str] = []
    unverified_companies: list[str] = []
    unverified_dates: list[str] = []
    unverified_titles: list[str] = []
    unverified_metrics: list[str] = []
    checked_metrics: list[str] = []

    ledger_by_company = {
        _normalize_company(exp.company): exp for exp in ledger.experiences
    }

    for exp in draft.experiences:
        norm_co = _normalize_company(exp.company)
        matched_ledger = ledger_by_company.get(norm_co)
        if matched_ledger is None:
            unverified_companies.append(exp.company)
            violations.append(f"Unverified company '{exp.company}' not found in Fact Ledger.")
            continue

        if (
            exp.start_date.strip() != matched_ledger.start_date.strip()
            or exp.end_date.strip().lower() != matched_ledger.end_date.strip().lower()
        ):
            date_str = f"{exp.company}: {exp.start_date} - {exp.end_date}"
            unverified_dates.append(date_str)
            violations.append(
                f"Date mismatch for {exp.company}: got '{exp.start_date} - {exp.end_date}', "
                f"expected '{matched_ledger.start_date} - {matched_ledger.end_date}'."
            )

        if exp.title.strip().lower() != matched_ledger.title.strip().lower():
            title_str = f"{exp.company}: {exp.title}"
            unverified_titles.append(title_str)
            violations.append(
                f"Title mismatch for {exp.company}: got '{exp.title}', expected '{matched_ledger.title}'."
            )

    verified_metric_set = _build_verified_metric_set(ledger)
    generated_texts = [draft.summary]
    for exp in draft.experiences:
        generated_texts.extend(exp.bullets)

    for block in generated_texts:
        for tok in extract_numeric_tokens(block):
            checked_metrics.append(tok)
            norm = _normalize_metric_token(tok)
            if norm not in verified_metric_set:
                unverified_metrics.append(tok)
                violations.append(f"Unverified metric '{tok}' is not present in Fact Ledger.")

    combined_text = "\n".join([draft.headline, *generated_texts])
    slop_found = detect_ai_slop(combined_text)
    for phrase in slop_found:
        violations.append(f"AI-slop cliché detected: '{phrase}'.")

    return HallucinationReport(
        passed=len(violations) == 0,
        checked_metrics=list(dict.fromkeys(checked_metrics)),
        unverified_metrics=list(dict.fromkeys(unverified_metrics)),
        unverified_companies=unverified_companies,
        unverified_dates=unverified_dates,
        unverified_titles=unverified_titles,
        slop_phrases_found=slop_found,
        violations=violations,
    )


def compute_ats_keyword_score(
    resume_text: str,
    must_have_keywords: list[str],
    nice_to_have_keywords: list[str] | None = None,
) -> tuple[float, list[str], list[str]]:
    """Compute weighted ATS keyword coverage score (0-100) and matched/missing keyword lists."""
    nice = nice_to_have_keywords or []
    haystack = re.sub(r"\s+", " ", (resume_text or "").lower())

    def _contains_kw(kw: str) -> bool:
        cleaned = re.sub(r"\s+", " ", kw.strip().lower())
        if not cleaned:
            return False
        pattern = rf"(?<![a-z0-9]){re.escape(cleaned)}(?![a-z0-9])"
        return bool(re.search(pattern, haystack))

    matched: list[str] = []
    missing: list[str] = []
    total_weight = 0.0
    earned_weight = 0.0

    for kw in must_have_keywords:
        if not kw.strip():
            continue
        total_weight += 2.0
        if _contains_kw(kw):
            earned_weight += 2.0
            matched.append(kw)
        else:
            missing.append(kw)

    for kw in nice:
        if not kw.strip() or kw in must_have_keywords:
            continue
        total_weight += 1.0
        if _contains_kw(kw):
            earned_weight += 1.0
            matched.append(kw)
        else:
            missing.append(kw)

    if total_weight == 0.0:
        return 100.0, matched, missing
    score = round((earned_weight / total_weight) * 100.0, 1)
    return score, matched, missing


def extract_jd_keywords_heuristic(job: JobPosting) -> JDKeywordAnalysis:
    """Deterministic keyword fallback for offline tests or heuristic pre-analysis."""
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9+#.-]{2,}", job.description or "")
    stop = {
        "the", "and", "for", "with", "that", "this", "you", "your", "are", "our",
        "will", "from", "have", "has", "all", "not", "but", "can", "about", "who",
        "work", "role", "team", "company", "experience", "years", "skills",
    }
    freq: dict[str, int] = {}
    for tok in tokens:
        low = tok.lower().strip(".,")
        if low in stop or len(low) < 3:
            continue
        freq[tok.strip(".,")] = freq.get(tok.strip(".,"), 0) + 1
    ranked = [k for k, _ in sorted(freq.items(), key=lambda kv: kv[1], reverse=True)]
    return JDKeywordAnalysis(
        must_have_keywords=ranked[:10],
        nice_to_have_keywords=ranked[10:16],
        role_domain="General",
        preferred_format=detect_preferred_resume_format(job.description),
        tone_notes="Direct, metric-driven.",
    )


def analyze_jd_keywords(
    job: JobPosting,
    config: AppConfig,
    client=None,
) -> JDKeywordAnalysis:
    """Pass 1: Extract top ATS keywords and formatting cues from the JD via Gemini 2.5 Flash."""
    gemini = client or get_gemini_client(config)
    prompt = f"""
Analyze this job description and extract the top ATS screening keywords.
Return:
- `must_have_keywords`: 8-14 core technical, clinical, financial, operational, or domain keywords/phrases explicitly required.
- `nice_to_have_keywords`: 4-8 secondary keywords.
- `role_domain`: 1-3 word domain label.
- `preferred_format`: "docx" if the posting explicitly asks for Word/DOCX format, else "pdf".
- `tone_notes`: Brief note on terminology style.

JOB TITLE: {job.title}
COMPANY: {job.company}
DESCRIPTION:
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
                "response_schema": JDKeywordAnalysis,
                "temperature": 0.1,
            },
        )
        if getattr(response, "parsed", None) is not None:
            return JDKeywordAnalysis.model_validate(response.parsed)
        return JDKeywordAnalysis.model_validate_json(response.text)
    except Exception:
        return extract_jd_keywords_heuristic(job)


def _assemble_resume_text(draft: TailoredDraftPayload) -> str:
    parts = [draft.headline, draft.summary, " ".join(draft.skills_ordered)]
    for exp in draft.experiences:
        parts.append(f"{exp.title} {exp.company}")
        parts.extend(exp.bullets)
    return "\n".join(parts)


def build_markdown_preview(tailored: TailoredResume, ledger: FactLedger) -> str:
    """Render a clean Markdown preview of the tailored resume for diffing and inspection."""
    contact_line = " | ".join(
        item for item in [ledger.email, ledger.phone, ledger.location, ledger.linkedin_url] if item
    )
    lines = [
        f"# {ledger.full_name}",
        f"**{tailored.headline}**",
        contact_line,
        "",
        "## Summary",
        tailored.summary,
        "",
        "## Core Skills",
        ", ".join(tailored.skills_ordered),
        "",
        "## Experience",
    ]
    for exp in tailored.experiences:
        lines.append(f"### {exp.title} — {exp.company} ({exp.start_date} – {exp.end_date})")
        if exp.location:
            lines.append(f"*{exp.location}*")
        for b in exp.bullets:
            lines.append(f"- {b}")
        lines.append("")

    if tailored.education:
        lines.append("## Education")
        for edu in tailored.education:
            deg = f"{edu.degree} in {edu.field_of_study}" if edu.field_of_study else edu.degree
            lines.append(f"- **{edu.institution}** — {deg} ({edu.graduation_date})")
        lines.append("")

    if tailored.certifications:
        lines.append("## Certifications")
        for cert in tailored.certifications:
            lines.append(f"- {cert}")

    return "\n".join(lines).strip()


def build_base_markdown(ledger: FactLedger) -> str:
    """Render the untailored base Fact Ledger in the same Markdown layout for side-by-side diff."""
    contact_line = " | ".join(
        item for item in [ledger.email, ledger.phone, ledger.location, ledger.linkedin_url] if item
    )
    lines = [
        f"# {ledger.full_name}",
        f"**{ledger.headline}**",
        contact_line,
        "",
        "## Summary",
        ledger.summary,
        "",
        "## Core Skills",
        ", ".join(ledger.core_skills),
        "",
        "## Experience",
    ]
    for exp in ledger.experiences:
        lines.append(f"### {exp.title} — {exp.company} ({exp.start_date} – {exp.end_date})")
        if exp.location:
            lines.append(f"*{exp.location}*")
        for b in exp.bullets:
            lines.append(f"- {b}")
        lines.append("")

    if ledger.education:
        lines.append("## Education")
        for edu in ledger.education:
            deg = f"{edu.degree} in {edu.field_of_study}" if edu.field_of_study else edu.degree
            lines.append(f"- **{edu.institution}** — {deg} ({edu.graduation_date})")
        lines.append("")

    if ledger.certifications:
        lines.append("## Certifications")
        for cert in ledger.certifications:
            lines.append(f"- {cert}")

    return "\n".join(lines).strip()


def generate_resume_diff(ledger: FactLedger, tailored: TailoredResume) -> str:
    """Generate a unified diff string comparing the base resume to the tailored resume."""
    base_lines = build_base_markdown(ledger).splitlines()
    tailored_lines = (tailored.markdown_preview or build_markdown_preview(tailored, ledger)).splitlines()
    diff = difflib.unified_diff(
        base_lines,
        tailored_lines,
        fromfile="base_resume.md",
        tofile=f"tailored_{tailored.target_company.lower().replace(' ', '_')}.md",
        lineterm="",
    )
    return "\n".join(diff)


def render_ats_html(tailored: TailoredResume, ledger: FactLedger) -> str:
    """Build a clean single-column ATS-compliant HTML document (Arial/Calibri 10.5pt)."""
    contact_items = [
        html.escape(item)
        for item in [ledger.email, ledger.phone, ledger.location, ledger.linkedin_url, ledger.portfolio_url]
        if item
    ]

    exp_blocks = []
    for exp in tailored.experiences:
        bullets_html = "".join(f"<li>{html.escape(b)}</li>" for b in exp.bullets)
        loc_part = f" | {html.escape(exp.location)}" if exp.location else ""
        exp_blocks.append(
            f"""
            <div class="role">
              <div class="role-header">
                <span class="role-title">{html.escape(exp.title)}</span>
                <span class="role-dates">{html.escape(exp.start_date)} – {html.escape(exp.end_date)}</span>
              </div>
              <div class="role-company">{html.escape(exp.company)}{loc_part}</div>
              <ul>{bullets_html}</ul>
            </div>
            """
        )

    edu_blocks = []
    for edu in tailored.education:
        deg = f"{edu.degree} in {edu.field_of_study}" if edu.field_of_study else edu.degree
        edu_blocks.append(
            f"<li><strong>{html.escape(edu.institution)}</strong> — {html.escape(deg)} ({html.escape(edu.graduation_date)})</li>"
        )

    cert_html = ""
    if tailored.certifications:
        cert_items = ", ".join(html.escape(c) for c in tailored.certifications)
        cert_html = f"<h2>CERTIFICATIONS</h2><p>{cert_items}</p>"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<style>
  @page {{
    size: letter;
    margin: 0.55in 0.6in;
  }}
  body {{
    font-family: Arial, Calibri, Helvetica, sans-serif;
    font-size: 10.5pt;
    line-height: 1.35;
    color: #111111;
    margin: 0;
  }}
  h1 {{
    font-size: 16pt;
    margin: 0 0 2pt 0;
    letter-spacing: 0.2pt;
  }}
  .headline {{
    font-size: 10.5pt;
    font-weight: bold;
    color: #222222;
    margin-bottom: 3pt;
  }}
  .contact {{
    font-size: 9.5pt;
    color: #333333;
    margin-bottom: 8pt;
  }}
  h2 {{
    font-size: 11pt;
    border-bottom: 1px solid #333333;
    padding-bottom: 2pt;
    margin: 10pt 0 5pt 0;
    letter-spacing: 0.4pt;
  }}
  p {{
    margin: 0 0 6pt 0;
  }}
  .role {{
    margin-bottom: 7pt;
  }}
  .role-header {{
    display: flex;
    justify-content: space-between;
    font-weight: bold;
  }}
  .role-company {{
    font-style: italic;
    color: #222222;
    margin-bottom: 2pt;
  }}
  ul {{
    margin: 2pt 0 4pt 16pt;
    padding: 0;
  }}
  li {{
    margin-bottom: 2pt;
  }}
</style>
</head>
<body>
  <h1>{html.escape(ledger.full_name)}</h1>
  <div class="headline">{html.escape(tailored.headline)}</div>
  <div class="contact">{" | ".join(contact_items)}</div>

  <h2>PROFESSIONAL SUMMARY</h2>
  <p>{html.escape(tailored.summary)}</p>

  <h2>CORE SKILLS</h2>
  <p>{html.escape(", ".join(tailored.skills_ordered))}</p>

  <h2>EXPERIENCE</h2>
  {"".join(exp_blocks)}

  {"<h2>EDUCATION</h2><ul>" + "".join(edu_blocks) + "</ul>" if edu_blocks else ""}
  {cert_html}
</body>
</html>
"""


def render_ats_plain_text(tailored: TailoredResume, ledger: FactLedger) -> str:
    """Render a clean single-column plain-text (.txt) resume for legacy ATS paste fields."""
    contact = " | ".join(
        item for item in [ledger.email, ledger.phone, ledger.location, ledger.linkedin_url, ledger.portfolio_url] if item
    )
    lines = [
        ledger.full_name.upper(),
        tailored.headline,
        contact,
        "",
        "PROFESSIONAL SUMMARY",
        "-" * 20,
        tailored.summary,
        "",
        "CORE SKILLS",
        "-" * 11,
        ", ".join(tailored.skills_ordered),
        "",
        "EXPERIENCE",
        "-" * 10,
    ]
    for exp in tailored.experiences:
        loc_txt = f" | {exp.location}" if exp.location else ""
        lines.append(f"{exp.title} — {exp.company}{loc_txt} ({exp.start_date} - {exp.end_date})")
        for b in exp.bullets:
            lines.append(f"  * {b}")
        lines.append("")
    if tailored.education:
        lines.extend(["EDUCATION", "-" * 9])
        for edu in tailored.education:
            deg = f"{edu.degree} in {edu.field_of_study}" if edu.field_of_study else edu.degree
            lines.append(f"  * {edu.institution} — {deg} ({edu.graduation_date})")
        lines.append("")
    if tailored.certifications:
        lines.extend(["CERTIFICATIONS", "-" * 14, ", ".join(tailored.certifications)])
    return "\n".join(lines).strip() + "\n"


def _render_html_to_pdf(
    html_doc: str,
    output_path: Path,
    chrome_executable: str | None = None,
) -> Path:
    """Render an HTML document to PDF via WeasyPrint (when native libs exist) or headless Chrome."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    has_pango = (
        "weasyprint" in sys.modules
        or bool(ctypes.util.find_library("pango-1.0"))
        or bool(ctypes.util.find_library("pango-1.0-0"))
    )
    if has_pango:
        try:
            from weasyprint import HTML

            HTML(string=html_doc).write_pdf(str(output_path))
            return output_path
        except Exception:
            pass

    chrome_bin = chrome_executable or detect_chrome_paths().executable_path
    if not chrome_bin or not Path(chrome_bin).exists():
        raise RuntimeError(
            "Neither WeasyPrint native libs (pango) nor Chrome executable is available for PDF export."
        )
    with tempfile.NamedTemporaryFile(suffix=".html", mode="w", encoding="utf-8", delete=True) as tmp_html:
        tmp_html.write(html_doc)
        tmp_html.flush()
        cmd = [
            chrome_bin,
            "--headless=new",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--print-to-pdf={output_path}",
            Path(tmp_html.name).resolve().as_uri(),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=25)
    if not output_path.exists():
        raise RuntimeError("Chrome headless PDF generation did not produce an output file.")
    return output_path


def render_ats_pdf(
    tailored: TailoredResume,
    ledger: FactLedger,
    output_path: Path,
    chrome_executable: str | None = None,
) -> Path:
    """Render a clean single-column ATS-compliant PDF via WeasyPrint or headless Chrome fallback."""
    return _render_html_to_pdf(render_ats_html(tailored, ledger), output_path, chrome_executable=chrome_executable)


def render_ats_docx(
    tailored: TailoredResume,
    ledger: FactLedger,
    output_path: Path,
) -> Path:
    """Render a clean single-column ATS-compliant DOCX (Calibri 10.5pt) via python-docx."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()

    for section in doc.sections:
        section.top_margin = Inches(0.55)
        section.bottom_margin = Inches(0.55)
        section.left_margin = Inches(0.6)
        section.right_margin = Inches(0.6)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(10.5)
    normal_style.font.color.rgb = RGBColor(0x11, 0x11, 0x11)

    def _add_heading_line(text: str) -> None:
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(8)
        p.paragraph_format.space_after = Pt(3)
        run = p.add_run(text.upper())
        run.bold = True
        run.font.size = Pt(11)

    name_p = doc.add_paragraph()
    name_p.paragraph_format.space_after = Pt(2)
    name_run = name_p.add_run(ledger.full_name)
    name_run.bold = True
    name_run.font.size = Pt(16)

    head_p = doc.add_paragraph()
    head_p.paragraph_format.space_after = Pt(2)
    head_run = head_p.add_run(tailored.headline)
    head_run.bold = True
    head_run.font.size = Pt(10.5)

    contact_parts = [
        item for item in [ledger.email, ledger.phone, ledger.location, ledger.linkedin_url, ledger.portfolio_url] if item
    ]
    if contact_parts:
        c_p = doc.add_paragraph(" | ".join(contact_parts))
        c_p.paragraph_format.space_after = Pt(6)

    _add_heading_line("Professional Summary")
    sum_p = doc.add_paragraph(tailored.summary)
    sum_p.paragraph_format.space_after = Pt(4)

    _add_heading_line("Core Skills")
    sk_p = doc.add_paragraph(", ".join(tailored.skills_ordered))
    sk_p.paragraph_format.space_after = Pt(4)

    _add_heading_line("Experience")
    for exp in tailored.experiences:
        role_p = doc.add_paragraph()
        role_p.paragraph_format.space_before = Pt(4)
        role_p.paragraph_format.space_after = Pt(1)
        r1 = role_p.add_run(f"{exp.title} — {exp.company}")
        r1.bold = True
        loc_txt = f" | {exp.location}" if exp.location else ""
        r2 = role_p.add_run(f" ({exp.start_date} – {exp.end_date}{loc_txt})")
        r2.italic = True

        for bullet in exp.bullets:
            bp = doc.add_paragraph(bullet, style="List Bullet")
            bp.paragraph_format.space_before = Pt(0)
            bp.paragraph_format.space_after = Pt(2)

    if tailored.education:
        _add_heading_line("Education")
        for edu in tailored.education:
            deg = f"{edu.degree} in {edu.field_of_study}" if edu.field_of_study else edu.degree
            doc.add_paragraph(f"{edu.institution} — {deg} ({edu.graduation_date})", style="List Bullet")

    if tailored.certifications:
        _add_heading_line("Certifications")
        doc.add_paragraph(", ".join(tailored.certifications))

    doc.save(str(output_path))
    return output_path


def _build_deterministic_tailored_draft(
    job: JobPosting,
    ledger: FactLedger,
    kw_analysis: JDKeywordAnalysis,
    recommended_angle: str,
) -> TailoredDraftPayload:
    """Truth-grounded deterministic tailoring fallback if Gemini is unavailable (503/429)."""
    jd_lower = (job.description or "").lower()
    kw_lower = [k.lower() for k in [*kw_analysis.must_have_keywords, *kw_analysis.nice_to_have_keywords]]

    # Reorder verified core skills so JD-matching skills lead
    matching_skills = [s for s in ledger.core_skills if s.lower() in jd_lower or any(s.lower() in k for k in kw_lower)]
    other_skills = [s for s in ledger.core_skills if s not in matching_skills]
    ordered_skills = [*matching_skills, *other_skills]

    # Reorder bullets within each verified experience by JD keyword overlap
    tailored_exps: list[TailoredExperience] = []
    for exp in ledger.experiences:
        ranked_bullets = sorted(
            exp.bullets,
            key=lambda b: sum(1 for kw in kw_lower if kw and kw in b.lower()),
            reverse=True,
        )
        tailored_exps.append(
            TailoredExperience(
                company=exp.company,
                title=exp.title,
                start_date=exp.start_date,
                end_date=exp.end_date,
                location=exp.location,
                bullets=ranked_bullets,
            )
        )

    return TailoredDraftPayload(
        angle_label=recommended_angle,
        headline=f"{job.title} | {ledger.headline}" if ledger.headline else job.title,
        summary=ledger.summary,
        skills_ordered=ordered_skills,
        experiences=tailored_exps,
    )


def tailor_resume(
    job: JobPosting,
    ledger: FactLedger,
    config: AppConfig,
    recommended_angle: str = "Impact & Delivery",
    client=None,
    render_files: bool = True,
) -> TailoredResume:
    """Run 2-pass ATS tailoring + Hallucination Guard + PDF/DOCX rendering."""
    gemini = client or get_gemini_client(config)
    kw_analysis = analyze_jd_keywords(job, config, client=gemini)

    verified_exp_json = [exp.model_dump() for exp in ledger.experiences]
    feedback_note = ""
    draft: TailoredDraftPayload | None = None
    report: HallucinationReport | None = None

    for attempt in range(2):
        prompt = f"""
You are an anti-AI-slop executive resume editor. Tailor the candidate's resume for this exact job posting.

ABSOLUTE TRUTH-GROUNDING RULES (VIOLATION = AUTOMATIC REJECTION):
1. Keep EVERY company name, job title, start_date, and end_date IDENTICAL to the Verified Fact Ledger below.
2. NEVER invent, round up, or extrapolate any number, percentage, dollar amount, timeframe, or metric. Use ONLY exact numbers present in `verified_metrics` or the verified bullets.
3. Mirror natural JD terminology (`{", ".join(kw_analysis.must_have_keywords)}`) ONLY where truthfully supported by the candidate's Fact Ledger.
4. Reorder `skills_ordered` so matching JD skills appear first, and reorder bullets within each role so the most relevant accomplishments lead.
5. NO AI-SLOP CLICHÉS. Never use: delve, tapestry, synergy, rockstar, ninja, guru, results-driven professional, dynamic self-starter, game-changer, proven track record of success. Write crisp, concrete, human sentences.
6. Positioning angle to emphasize: "{recommended_angle}". Set `angle_label` to "{recommended_angle}".

{feedback_note}

CANDIDATE FACT LEDGER:
- Current Headline: {ledger.headline}
- Current Summary: {ledger.summary}
- Verified Core Skills: {", ".join(ledger.core_skills)}
- Verified Metrics Whitelist: {", ".join(ledger.verified_metrics)}
- Verified Experiences: {verified_exp_json}

TARGET JOB:
- Title: {job.title}
- Company: {job.company}
- Must-Have Keywords: {", ".join(kw_analysis.must_have_keywords)}
- Nice-to-Have Keywords: {", ".join(kw_analysis.nice_to_have_keywords)}
- JD Excerpt: {job.description[:4000]}
"""
        try:
            response = generate_with_fallback(
                gemini,
                config.gemini_model,
                prompt,
                config={
                    "response_mime_type": "application/json",
                    "response_schema": TailoredDraftPayload,
                    "temperature": 0.15,
                },
            )
            if getattr(response, "parsed", None) is not None:
                draft = TailoredDraftPayload.model_validate(response.parsed)
            else:
                draft = TailoredDraftPayload.model_validate_json(response.text)
        except Exception:
            draft = _build_deterministic_tailored_draft(job, ledger, kw_analysis, recommended_angle)
            report = verify_truth_grounding(draft, ledger)
            break

        report = verify_truth_grounding(draft, ledger)
        if report.passed:
            # Check ATS keyword coverage; if below threshold and first attempt, request truthful alignment boost
            score_preview, _, missing_kws = compute_ats_keyword_score(
                _assemble_resume_text(draft),
                kw_analysis.must_have_keywords,
                kw_analysis.nice_to_have_keywords,
            )
            if score_preview >= config.min_ats_score or attempt == 1:
                break
            feedback_note = (
                f"REVISION REQUEST: Current ATS keyword score is {score_preview}% (target >= {config.min_ats_score}%). "
                f"Truthfully incorporate applicable missing keywords from [{', '.join(missing_kws[:8])}] "
                f"ONLY if genuinely supported by the candidate's Fact Ledger, without inventing any metrics."
            )
        else:
            feedback_note = (
                "CRITICAL CORRECTION REQUIRED — PREVIOUS DRAFT FAILED HALLUCINATION GUARD:\n"
                + "\n".join(f"- {v}" for v in report.violations)
                + "\nFix every violation above strictly using exact dates, titles, companies, and verified metrics."
            )

    assert draft is not None and report is not None

    resume_text = _assemble_resume_text(draft)
    ats_score, matched, missing = compute_ats_keyword_score(
        resume_text,
        kw_analysis.must_have_keywords,
        kw_analysis.nice_to_have_keywords,
    )

    preferred_fmt = kw_analysis.preferred_format or detect_preferred_resume_format(job.description)
    tailored = TailoredResume(
        target_job_id=job.job_id,
        target_company=job.company,
        target_title=job.title,
        angle_label=draft.angle_label or recommended_angle,
        headline=draft.headline,
        summary=draft.summary,
        skills_ordered=draft.skills_ordered,
        experiences=draft.experiences,
        education=ledger.education,
        certifications=ledger.certifications,
        keywords_matched=matched,
        keywords_missing=missing,
        ats_coverage_score=ats_score,
        hallucination_check_passed=report.passed,
        hallucination_report=report,
        selected_format=preferred_fmt,  # type: ignore[arg-type]
    )
    tailored.markdown_preview = build_markdown_preview(tailored, ledger)

    if render_files:
        safe_slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", f"{job.company}_{job.title}_{job.job_id}").strip("_").lower()
        docx_path = config.resumes_dir / f"{safe_slug}.docx"
        pdf_path = config.resumes_dir / f"{safe_slug}.pdf"

        render_ats_docx(tailored, ledger, docx_path)
        tailored.docx_path = str(docx_path)

        try:
            render_ats_pdf(tailored, ledger, pdf_path, chrome_executable=config.chrome_paths.executable_path)
            tailored.pdf_path = str(pdf_path)
        except Exception:
            tailored.pdf_path = ""
            if tailored.selected_format == "pdf":
                tailored.selected_format = "docx"

        meta_path = config.resumes_dir / f"{job.job_id}.json"
        meta_path.write_text(tailored.model_dump_json(indent=2), encoding="utf-8")

    return tailored


def load_tailored_resume_artifact(job_id: str, config: AppConfig) -> TailoredResume | None:
    """Reload a persisted TailoredResume JSON artifact for side-by-side preview across reloads."""
    meta_path = config.resumes_dir / f"{job_id}.json"
    if not meta_path.exists():
        return None
    return TailoredResume.model_validate_json(meta_path.read_text(encoding="utf-8"))


def summarize_tailoring_changes(ledger: FactLedger, tailored: TailoredResume) -> dict[str, Any]:
    """Compare a tailored resume against the candidate's base FactLedger to highlight exact changes."""
    orig_headline = (ledger.headline or "").strip()
    new_headline = (tailored.headline or "").strip()
    headline_changed = orig_headline != new_headline

    orig_summary = (ledger.summary or "").strip()
    new_summary = (tailored.summary or "").strip()
    summary_changed = orig_summary != new_summary

    orig_skill_pos = {s.strip().lower(): i for i, s in enumerate(ledger.core_skills) if s.strip()}
    promoted_skills: list[str] = []
    skill_moves: dict[str, tuple[int | None, int]] = {}
    for new_idx, skill in enumerate(tailored.skills_ordered):
        s_clean = skill.strip()
        s_low = s_clean.lower()
        if not s_low:
            continue
        old_idx = orig_skill_pos.get(s_low)
        if old_idx is None:
            skill_moves[s_low] = (None, new_idx)
            if new_idx < 8:
                promoted_skills.append(s_clean)
        elif old_idx > new_idx:
            skill_moves[s_low] = (old_idx, new_idx)
            if new_idx < 8:
                promoted_skills.append(s_clean)

    skills_reordered = [s.strip().lower() for s in tailored.skills_ordered] != [
        s.strip().lower() for s in ledger.core_skills
    ]

    orig_by_pair = {
        (exp.company.strip().lower(), exp.title.strip().lower()): exp for exp in ledger.experiences
    }
    orig_by_company = {exp.company.strip().lower(): exp for exp in ledger.experiences}

    role_bullet_changes: dict[tuple[str, str], list[dict[str, Any]]] = {}
    bullets_rewritten = 0
    bullets_reordered = 0

    for idx, t_exp in enumerate(tailored.experiences):
        pair_key = (t_exp.company.strip().lower(), t_exp.title.strip().lower())
        orig_exp = orig_by_pair.get(pair_key) or orig_by_company.get(t_exp.company.strip().lower())
        if orig_exp is None and idx < len(ledger.experiences):
            orig_exp = ledger.experiences[idx]

        orig_bullets = [b.strip() for b in (orig_exp.bullets if orig_exp else [])]
        orig_idx_map: dict[str, int] = {}
        for bi, ob in enumerate(orig_bullets):
            orig_idx_map.setdefault(ob.lower(), bi)

        bullet_entries: list[dict[str, Any]] = []
        for b_idx, bullet in enumerate(t_exp.bullets):
            b_clean = bullet.strip()
            b_low = b_clean.lower()
            if b_low in orig_idx_map:
                oi = orig_idx_map[b_low]
                if oi > b_idx:
                    bullets_reordered += 1
                    bullet_entries.append(
                        {
                            "status": "moved_up",
                            "from_index": oi,
                            "to_index": b_idx,
                            "orig_text": orig_bullets[oi],
                        }
                    )
                else:
                    bullet_entries.append(
                        {
                            "status": "unchanged",
                            "from_index": oi,
                            "to_index": b_idx,
                            "orig_text": orig_bullets[oi],
                        }
                    )
            else:
                best_orig = ""
                best_ratio = 0.0
                for ob in orig_bullets:
                    ratio = difflib.SequenceMatcher(None, b_low, ob.lower()).ratio()
                    if ratio > best_ratio:
                        best_ratio = ratio
                        best_orig = ob
                bullets_rewritten += 1
                bullet_entries.append(
                    {
                        "status": "edited",
                        "from_index": None,
                        "to_index": b_idx,
                        "orig_text": best_orig if best_ratio >= 0.25 else "",
                    }
                )
        role_bullet_changes[pair_key] = bullet_entries

    highlights: list[str] = []
    if headline_changed and new_headline:
        highlights.append(f'Updated headline to match role: "{new_headline}"')
    if summary_changed:
        highlights.append("Rewrote summary to emphasize job-relevant skills & terminology")
    if promoted_skills:
        highlights.append(f"Moved top matching skills to lead: {', '.join(promoted_skills[:5])}")
    elif skills_reordered:
        highlights.append("Reordered Core Skills list to match JD priority")
    if bullets_rewritten and bullets_reordered:
        highlights.append(
            f"Tailored {bullets_rewritten} experience bullet(s) & moved {bullets_reordered} top bullet(s) higher"
        )
    elif bullets_rewritten:
        highlights.append(f"Refined {bullets_rewritten} experience bullet(s) with JD wording")
    elif bullets_reordered:
        highlights.append(f"Moved {bullets_reordered} most relevant experience bullet(s) higher")

    if not highlights:
        highlights.append("Base wording already aligned with the job — kept original phrasing intact")

    return {
        "headline_changed": headline_changed,
        "summary_changed": summary_changed,
        "skills_reordered": skills_reordered,
        "promoted_skills": promoted_skills,
        "skill_moves": skill_moves,
        "bullets_rewritten": bullets_rewritten,
        "bullets_reordered": bullets_reordered,
        "role_bullet_changes": role_bullet_changes,
        "highlights": highlights,
    }


class _CoverLetterLLMOutput(BaseModel):
    greeting: str = Field(default="Dear Hiring Team,")
    opening_paragraph: str
    impact_paragraph: str
    closing_paragraph: str


def build_deterministic_cover_letter(
    job: JobPosting,
    tailored: TailoredResume,
    ledger: FactLedger,
) -> str:
    """Build a crisp, truth-grounded fallback cover letter without unverified metrics."""
    top_skills = ", ".join(tailored.skills_ordered[:5]) or ", ".join(ledger.core_skills[:5])
    top_bullets = [b for exp in tailored.experiences[:2] for b in exp.bullets[:2]]
    highlight_lines = " ".join(top_bullets[:2]) if top_bullets else tailored.summary
    latest_role = (
        f"{tailored.experiences[0].title} at {tailored.experiences[0].company}"
        if tailored.experiences
        else (tailored.headline or ledger.headline or "a seasoned practitioner")
    )

    paragraphs = [
        "Dear Hiring Team,",
        (
            f"I am applying for the {job.title} role at {job.company}. "
            f"As {latest_role}, I bring hands-on depth across {top_skills or 'core engineering delivery'} "
            f"and a track record directly aligned with your team's priorities."
        ),
        highlight_lines,
        (
            f"I would welcome the opportunity to discuss how my experience can support {job.company}'s goals. "
            "Thank you for your time and consideration."
        ),
        f"Sincerely,\n{ledger.full_name}",
    ]
    return "\n\n".join(p.strip() for p in paragraphs if p and p.strip())


def render_cover_letter_html(tailored: TailoredResume, ledger: FactLedger) -> str:
    """Render an executive single-page cover letter HTML document matching ATS styling."""
    contact_parts = [
        html.escape(p)
        for p in [ledger.email, ledger.phone, ledger.location, ledger.linkedin_url]
        if p
    ]
    body_text = tailored.cover_letter_text or ""
    para_html = "".join(
        f"<p style='margin:0 0 12px 0;'>{html.escape(block).replace(chr(10), '<br>')}</p>"
        for block in body_text.split("\n\n")
        if block.strip()
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<style>
  @page {{ size: letter; margin: 0.75in; }}
  body {{
    font-family: Arial, Calibri, Helvetica, sans-serif;
    font-size: 10.5pt;
    line-height: 1.5;
    color: #111827;
    margin: 0;
  }}
  .header {{
    border-bottom: 1.5px solid #1F2937;
    padding-bottom: 8px;
    margin-bottom: 18px;
  }}
  .name {{ font-size: 17pt; font-weight: 700; margin: 0 0 2px 0; }}
  .headline {{ font-size: 10.5pt; font-weight: 600; color: #374151; margin: 0 0 4px 0; }}
  .contact {{ font-size: 9.5pt; color: #4B5563; }}
  .meta {{ font-size: 9.5pt; color: #4B5563; margin-bottom: 16px; }}
</style>
</head>
<body>
  <div class="header">
    <div class="name">{html.escape(ledger.full_name)}</div>
    <div class="headline">{html.escape(tailored.headline or ledger.headline)}</div>
    <div class="contact">{" | ".join(contact_parts)}</div>
  </div>
  <div class="meta"><strong>Re:</strong> {html.escape(tailored.target_title)} — {html.escape(tailored.target_company)}</div>
  {para_html}
</body>
</html>"""


def render_cover_letter_pdf(
    tailored: TailoredResume,
    ledger: FactLedger,
    output_path: Path,
    chrome_executable: str | None = None,
) -> Path:
    """Render the tailored cover letter to a clean PDF."""
    return _render_html_to_pdf(
        render_cover_letter_html(tailored, ledger),
        output_path,
        chrome_executable=chrome_executable,
    )


def render_cover_letter_docx(
    tailored: TailoredResume,
    ledger: FactLedger,
    output_path: Path,
) -> Path:
    """Render the tailored cover letter to a clean Calibri 10.5pt DOCX file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(0.75)
        section.bottom_margin = Inches(0.75)
        section.left_margin = Inches(0.75)
        section.right_margin = Inches(0.75)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(10.5)
    normal_style.font.color.rgb = RGBColor(0x11, 0x11, 0x11)

    name_p = doc.add_paragraph()
    name_p.paragraph_format.space_after = Pt(2)
    name_run = name_p.add_run(ledger.full_name)
    name_run.bold = True
    name_run.font.size = Pt(16)

    contact_parts = [
        item for item in [ledger.email, ledger.phone, ledger.location, ledger.linkedin_url] if item
    ]
    if contact_parts:
        c_p = doc.add_paragraph(" | ".join(contact_parts))
        c_p.paragraph_format.space_after = Pt(10)

    re_p = doc.add_paragraph()
    re_p.paragraph_format.space_after = Pt(10)
    re_run = re_p.add_run(f"Re: {tailored.target_title} — {tailored.target_company}")
    re_run.bold = True

    for block in (tailored.cover_letter_text or "").split("\n\n"):
        cleaned = block.strip()
        if cleaned:
            p = doc.add_paragraph(cleaned)
            p.paragraph_format.space_after = Pt(8)

    doc.save(str(output_path))
    return output_path


def generate_cover_letter(
    job: JobPosting,
    tailored: TailoredResume,
    ledger: FactLedger,
    config: AppConfig,
    client=None,
    render_files: bool = True,
) -> TailoredResume:
    """Generate a concise, truth-grounded cover letter tailored to the target job & persist files."""
    allowed_numbers = extract_numeric_tokens(
        " ".join(
            [
                ledger.summary,
                *ledger.verified_metrics,
                *(b for exp in ledger.experiences for b in exp.bullets),
                *(tailored.summary,),
                *(b for exp in tailored.experiences for b in exp.bullets),
            ]
        )
    )

    verified_bullets = [b for exp in tailored.experiences[:2] for b in exp.bullets[:3]]
    letter_text = ""
    try:
        gemini = client or get_gemini_client(config)
        prompt = f"""
Write a crisp, high-signal executive cover letter (under 240 words total) for {ledger.full_name} applying to {job.title} at {job.company}.

STRICT TRUTH RULES:
1. Use ONLY exact facts, companies, and numbers present in the Verified Fact Ledger below. Never invent percentages or timeframes.
2. NO AI-SLOP CLICHÉS (no delve, tapestry, synergy, game-changer, proven track record, passionate rockstar).
3. Ground the impact paragraph in 1-2 verified accomplishments and relevant keywords: {", ".join(tailored.keywords_matched[:8])}.

CANDIDATE:
- Name: {ledger.full_name}
- Headline: {tailored.headline}
- Summary: {tailored.summary}
- Verified Top Accomplishments: {verified_bullets}

JOB EXCERPT:
{job.description[:2500]}
"""
        response = generate_with_fallback(
            gemini,
            config.gemini_model,
            prompt,
            config={
                "response_mime_type": "application/json",
                "response_schema": _CoverLetterLLMOutput,
                "temperature": 0.2,
            },
        )
        out = (
            _CoverLetterLLMOutput.model_validate(response.parsed)
            if getattr(response, "parsed", None) is not None
            else _CoverLetterLLMOutput.model_validate_json(response.text)
        )
        candidate_text = "\n\n".join(
            [
                out.greeting.strip() or "Dear Hiring Team,",
                out.opening_paragraph.strip(),
                out.impact_paragraph.strip(),
                out.closing_paragraph.strip(),
                f"Sincerely,\n{ledger.full_name}",
            ]
        )
        lowered = candidate_text.lower()
        has_slop = any(phrase in lowered for phrase in _AI_SLOP_PHRASES)
        found_nums = extract_numeric_tokens(candidate_text)
        unverified_nums = [n for n in found_nums if n not in allowed_numbers]
        if not has_slop and not unverified_nums and len(candidate_text) >= 120:
            letter_text = candidate_text
    except Exception:
        letter_text = ""

    if not letter_text:
        letter_text = build_deterministic_cover_letter(job, tailored, ledger)

    tailored.cover_letter_text = letter_text

    if render_files:
        safe_slug = re.sub(
            r"[^a-zA-Z0-9_-]+",
            "_",
            f"{tailored.target_company}_{tailored.target_title}_{tailored.target_job_id}_cover_letter",
        ).strip("_").lower()
        cl_docx = config.resumes_dir / f"{safe_slug}.docx"
        cl_pdf = config.resumes_dir / f"{safe_slug}.pdf"

        render_cover_letter_docx(tailored, ledger, cl_docx)
        tailored.cover_letter_docx_path = str(cl_docx)

        try:
            render_cover_letter_pdf(
                tailored,
                ledger,
                cl_pdf,
                chrome_executable=config.chrome_paths.executable_path,
            )
            tailored.cover_letter_pdf_path = str(cl_pdf)
        except Exception:
            tailored.cover_letter_pdf_path = ""

        meta_path = config.resumes_dir / f"{tailored.target_job_id}.json"
        meta_path.write_text(tailored.model_dump_json(indent=2), encoding="utf-8")

    return tailored
