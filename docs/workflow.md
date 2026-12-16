# Using Smart Apply

Smart Apply separates finding opportunities, preparing materials, filling forms, and recording outcomes. Treat the scores and generated text as decision support; the candidate remains responsible for final review and submission.

## The flow

```mermaid
flowchart LR
    A[Resume PDF or DOCX] --> B[Extract text and build Fact Ledger]
    B --> C[Discover jobs across selected sources]
    C --> D[Deduplicate and check posting availability]
    D --> E[Apply exclusions and score fit]
    E -->|Passes fit gate| F[Analyze keywords and tailor resume]
    F --> G[Verify employers, titles, dates, metrics]
    G --> H[Review diff and export]
    H --> I[Fill application in Chrome]
    I --> J{Submission mode}
    J -->|Co-Pilot| K[You review and click Submit]
    J -->|Auto-Pilot| L[May submit when no CAPTCHA or login wall]
    K --> M[Record application and outcome]
    L --> M
    M --> N[Outreach and callback analytics]
```

## 1. Search and review jobs

The Search & Apply screen searches enabled source groups:

- **Major boards:** LinkedIn, Indeed, Glassdoor, and (where appropriate) Naukri through `python-jobspy`.
- **Remote feeds:** Remotive, Himalayas, RemoteOK, and Jobicy.
- **Startup/direct ATS discovery:** search-based X-Ray results that include Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Workday, and other listed niche boards.

Discovery runs sources concurrently, deduplicates results, ranks/interleaves matches, enriches some missing descriptions, and checks whether selected listings appear live. These checks are best-effort: a posting can still be stale, inaccessible, or inaccurate. Search providers and sites can change their behavior or availability.

Review the search receipt and the **Ready / Applied / Skipped** queue. A job that fails hard exclusions (excluded company/keyword or a remote-only conflict) is blocked before model scoring. Other fit scores combine role relevance, location, compensation, work authorization, and work-life signals. A score is a heuristic/AI assessment, not an employment or eligibility guarantee.

## 2. Tailor and check the resume

Choose **Tailor & Preview** on a role to open Resume Studio. Smart Apply analyzes job-description keywords, drafts a targeted resume, and checks that employer names, job titles, dates, and quantitative metrics match the Fact Ledger. It can retry the draft once after a detected issue; always inspect the report and side-by-side diff yourself.

The displayed ATS coverage is a local keyword-coverage estimate. It is not a score from the employer's ATS and does not guarantee ranking or passage through screening. The configured minimum can trigger one additional tailoring pass; it is not a promise that every final document reaches that score.

Review the summary, reordered skills and bullets, dates, and every numeric claim. Export formats include PDF, DOCX, Markdown, plain text, and HTML; available cover-letter exports include PDF and DOCX. The job description can select PDF or DOCX as the preferred resume format.

## 3. Fill and submit applications

Select **Apply in Chrome** to fill an application with the tailored resume and profile details. Smart Apply keeps a local Chrome profile under `output/chrome_profile` by default; sign in to relevant job portals in that profile first.

- **Co-Pilot (recommended):** fills fields and stops before the final Submit/Send action. Review the form in Chrome, make corrections, submit it yourself, then mark it submitted in the app. A pending application is not yet a submitted application.
- **Auto-Pilot:** can click the final application Submit button only when no CAPTCHA or login wall is encountered. It does not solve or bypass CAPTCHA, Cloudflare, or anti-bot checks. Use only if you explicitly accept hands-free submissions and understand the site policies.
- A configurable daily cap limits counted submissions. Review each answer, especially work authorization, sponsorship, compensation, and legal attestations.

## 4. Review recruiter outreach

The Recruiter Bypass tab stores editable drafts: a LinkedIn connection note capped at 280 characters and a follow-up email. Find/edit the recipient and content before sending. You can open a prefilled Gmail or local Mail compose window, configure optional SMTP, or use LinkedIn through Chrome. Sending an email via SMTP is a direct send action; verify the address and message first. LinkedIn Co-Pilot stops before Send; Auto-Pilot may send when enabled.

## 5. Track outcomes

In **Callback Analytics**, update application/outreach outcomes as replies and interviews arrive. The funnel and resume-angle reply rates depend on accurate status updates and recorded applications. They are descriptive summaries, not statistically controlled A/B experiments; compare similar roles and avoid treating small samples as proof.

[Guide home](README.md) · [Settings](configuration.md) · [CLI and scheduling](cli-and-scheduling.md)
