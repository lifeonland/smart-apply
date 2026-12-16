"""Pillar 1: Zero-Config Universal Onboarding & Persistent Q&A Memory."""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Iterable

from docx import Document
from pypdf import PdfReader

from core.config import AppConfig, generate_with_fallback, get_gemini_client
from core.models import (
    FactLedger,
    QAEntry,
    QAMemory,
    utc_now_iso,
)
from core.storage import load_qa_memory, save_fact_ledger, save_qa_memory

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "do", "for", "from",
    "have", "how", "i", "if", "in", "is", "it", "of", "on", "or", "please",
    "that", "the", "this", "to", "what", "when", "where", "which", "who",
    "will", "with", "would", "you", "your",
}

_METRIC_PATTERN = re.compile(
    r"(?:[$€£₹]\s?\d+(?:[.,]\d+)?\s?[KMBkmbLlCr]?|\d+(?:[.,]\d+)?\s?%|\d+(?:[.,]\d+)?\s?[xX]\b|\b\d+(?:,\d{3})+(?:\.\d+)?\+?\b|\b\d+(?:\.\d+)?[KMBkmb]\+?\b|\b\d+\+)"
)


def extract_numeric_tokens(text: str) -> list[str]:
    """Extract quantitative metrics and numeric impact tokens from resume text."""
    seen: set[str] = set()
    ordered: list[str] = []
    for match in _METRIC_PATTERN.findall(text or ""):
        cleaned = re.sub(r"\s+", "", match) if match[0] in "$€£₹" else match.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            ordered.append(cleaned)
    return ordered


def extract_text_from_resume(source: bytes | Path | str, filename: str | None = None) -> str:
    """Extract clean plain text from a `.pdf` or `.docx` resume file."""
    if isinstance(source, (str, Path)):
        path = Path(source)
        data = path.read_bytes()
        resolved_name = filename or path.name
    else:
        data = source
        resolved_name = filename or "resume.pdf"

    suffix = Path(resolved_name).suffix.lower()
    if suffix == ".pdf":
        reader = PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
        text = "\n".join(pages)
    elif suffix == ".docx":
        doc = Document(io.BytesIO(data))
        chunks: list[str] = []
        for para in doc.paragraphs:
            if para.text.strip():
                chunks.append(para.text.strip())
        for table in doc.tables:
            for row in table.rows:
                row_vals = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if row_vals:
                    chunks.append(" | ".join(dict.fromkeys(row_vals)))
        text = "\n".join(chunks)
    else:
        raise ValueError(f"Unsupported resume format '{suffix}'. Please upload a .pdf or .docx file.")

    # Normalize excessive blank lines while preserving bullet structure
    lines = [line.rstrip() for line in text.splitlines()]
    normalized = "\n".join(line for line in lines if line.strip())
    if not normalized.strip():
        raise ValueError("Could not extract any readable text from the uploaded resume.")
    return normalized


def extract_fact_ledger(
    raw_text: str,
    source_filename: str,
    config: AppConfig,
    client=None,
) -> FactLedger:
    """Use Gemini 2.5 Flash structured output to extract a universal Verified Fact Ledger."""
    gemini = client or get_gemini_client(config)

    prompt = f"""
You are an expert executive career archivist and structured data extractor.
Parse the candidate resume below into a strictly truth-grounded Verified Fact Ledger.
This candidate may work in ANY profession (Software/Tech, Finance, Healthcare, Operations, Design, Executive, Legal, Sales, etc.).

STRICT GROUNDING RULES:
1. Extract EVERY employer, exact job title, start_date, end_date, location, and bullet point faithfully from the resume. NEVER invent employers, dates, degrees, or numbers.
2. In `verified_metrics`, list every exact quantitative number, percentage, currency figure, headcount, latency, revenue, or scale metric present in the resume (e.g., "42%", "$240K", "1.8M", "99.95%", "120 beds").
3. Infer sensible defaults for `preferences.target_roles` (3-6 realistic titles matching their seniority & domain), `preferences.target_locations` (include their current city/country + "Remote" if appropriate), and `preferences.compensation` so non-technical users have zero-config defaults ready immediately.
4. Populate `domain_tags` with 2-5 industry/function tags (e.g., ["Healthcare Operations", "Hospital Administration"] or ["FinTech", "Backend Engineering"]).

RESUME FILENAME: {source_filename}
RESUME TEXT:
\"\"\"
{raw_text}
\"\"\"
"""

    response = generate_with_fallback(
        gemini,
        config.gemini_model,
        prompt,
        config={
            "response_mime_type": "application/json",
            "response_schema": FactLedger,
            "temperature": 0.1,
        },
    )

    if getattr(response, "parsed", None) is not None:
        ledger = FactLedger.model_validate(response.parsed)
    else:
        ledger = FactLedger.model_validate_json(response.text)

    # Augment verified_metrics deterministically from raw text and bullets
    deterministic_metrics = set(extract_numeric_tokens(raw_text))
    for exp in ledger.experiences:
        for bullet in exp.bullets:
            deterministic_metrics.update(extract_numeric_tokens(bullet))
        for m in exp.metrics:
            if m.strip():
                deterministic_metrics.add(m.strip())

    merged_metrics = list(dict.fromkeys([*ledger.verified_metrics, *sorted(deterministic_metrics)]))
    ledger.verified_metrics = merged_metrics
    ledger.raw_resume_text = raw_text
    ledger.source_filename = source_filename
    ledger.updated_at = utc_now_iso()
    return ledger


def onboard_resume(
    source: bytes | Path | str,
    filename: str,
    config: AppConfig,
    client=None,
) -> FactLedger:
    """End-to-end onboarding: parse .pdf/.docx, extract Fact Ledger, and save locally."""
    raw_text = extract_text_from_resume(source, filename=filename)
    ledger = extract_fact_ledger(raw_text, source_filename=filename, config=config, client=client)
    save_fact_ledger(ledger, config)
    return ledger


def normalize_question(question: str) -> str:
    """Normalize an ATS/HR screening question for deterministic similarity lookup."""
    tokens = re.findall(r"[a-z0-9]+", (question or "").lower())
    filtered = [t for t in tokens if t not in _STOPWORDS]
    return " ".join(filtered) if filtered else " ".join(tokens)


def _jaccard_similarity(a: Iterable[str], b: Iterable[str]) -> float:
    set_a = set(a)
    set_b = set(b)
    if not set_a or not set_b:
        return 0.0
    return len(set_a & set_b) / len(set_a | set_b)


class QAMemoryManager:
    """Persistent screening-question memory that learns and reuses HR/ATS answers."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.memory: QAMemory = load_qa_memory(config)

    def reload(self) -> None:
        self.memory = load_qa_memory(self.config)

    def save(self) -> Path:
        return save_qa_memory(self.memory, self.config)

    def lookup(self, question: str, min_similarity: float = 0.55) -> QAEntry | None:
        """Find the highest-scoring stored answer for a screening question."""
        norm = normalize_question(question)
        q_tokens = norm.split()
        if not q_tokens:
            return None

        best_entry: QAEntry | None = None
        best_score = 0.0
        for entry in self.memory.entries:
            e_tokens = (entry.normalized_question or normalize_question(entry.question_pattern)).split()
            if norm == " ".join(e_tokens):
                score = 1.0
            else:
                score = _jaccard_similarity(q_tokens, e_tokens)
                # Boost substring containment for concise ATS prompts
                e_norm = " ".join(e_tokens)
                if e_norm and (e_norm in norm or norm in e_norm):
                    score = max(score, 0.78)
            if score >= min_similarity and score > best_score:
                best_score = score
                best_entry = entry

        if best_entry is not None:
            best_entry.usage_count += 1
            best_entry.last_used_at = utc_now_iso()
            self.save()
        return best_entry

    def learn_answer(
        self,
        question: str,
        answer: str,
        category: str = "general",
        auto_learned: bool = True,
    ) -> QAEntry:
        """Persist a newly answered screening question into profiles/qa_memory.json."""
        norm = normalize_question(question)
        for existing in self.memory.entries:
            if existing.normalized_question == norm:
                existing.answer = answer.strip()
                existing.category = category
                existing.usage_count += 1
                existing.last_used_at = utc_now_iso()
                existing.auto_learned = auto_learned
                self.save()
                return existing

        entry = QAEntry(
            question_pattern=question.strip(),
            normalized_question=norm,
            answer=answer.strip(),
            category=category,
            usage_count=1,
            last_used_at=utc_now_iso(),
            auto_learned=auto_learned,
        )
        self.memory.entries.append(entry)
        self.save()
        return entry

    def answer_question(
        self,
        question: str,
        ledger: FactLedger,
        client=None,
    ) -> tuple[str, bool]:
        """Return ``(answer, learned_new)`` using QA memory first, then Gemini grounded in FactLedger."""
        cached = self.lookup(question)
        if cached is not None:
            return cached.answer, False

        gemini = client or get_gemini_client(self.config)
        prompt = f"""
Answer this job application screening question concisely and truthfully based ONLY on the candidate's Fact Ledger.
Do NOT invent degrees, years of experience, visa statuses, or metrics not present in the Fact Ledger.
If the question asks for a brief text answer, keep it to 1-2 clear sentences. If it asks for a number (e.g. years or notice period), include the exact number clearly.

Candidate Fact Ledger:
- Name: {ledger.full_name}
- Location: {ledger.location}
- Headline: {ledger.headline}
- Core Skills: {", ".join(ledger.core_skills[:15])}
- Work Authorizations: {", ".join(ledger.preferences.work_authorizations)}
- Visa Sponsorship Required: {ledger.preferences.visa_sponsorship_required}
- Notice Period (days): {ledger.preferences.notice_period_days}
- Accepts B2B/EOR: {ledger.preferences.compensation.accepts_b2b_eor}
- Target Compensation: {ledger.preferences.compensation.currency} {ledger.preferences.compensation.target_annual}

Screening Question: {question}
"""
        response = generate_with_fallback(
            gemini,
            self.config.gemini_model,
            prompt,
            config={"temperature": 0.1},
        )
        answer_text = (response.text or "").strip()
        if answer_text:
            self.learn_answer(question, answer_text, category="ats_screening", auto_learned=True)
            return answer_text, True
        return "", False
