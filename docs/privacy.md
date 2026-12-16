# Privacy and safety

Smart Apply is **local-first, not fully offline**. Your profile, generated files, logs, and Chrome session are stored on your machine by default, but AI and job-search/application workflows send requests to external services. Choose what to process and review provider policies before using personal data.

## What is stored locally

| Path | Typical contents |
| --- | --- |
| `.env` | Gemini key, optional SMTP credentials, and configuration. |
| `profiles/fact_ledger.json` | Extracted personal information, work history, verified metrics, preferences, and the raw resume text. |
| `profiles/qa_memory.json` | Saved or learned screening questions and answers. |
| `output/resumes/` | Tailored resumes, cover letters, and resume metadata. |
| `output/applications_log.csv` | Job/application status, scores, links, notes, and resume paths. |
| `output/discovered_jobs.json`, `output/outreach_queue.json`, `output/pipeline_events.jsonl` | Job records, outreach drafts, and run-event telemetry. |
| `output/chrome_profile/` | Dedicated browser profile and sign-in session data. |

The repository `.gitignore` excludes these personal files and common exports. Ignore rules are not encryption or a backup strategy. Keep local account access secure, and remove sensitive files or browser sessions when no longer needed.

## What leaves your device

Depending on which features you use:

- **Google Gemini:** resume text is sent for Fact Ledger extraction. Candidate details and job descriptions are included in fit-evaluation, resume-tailoring, and outreach prompts. AI-assisted browser tasks may also use the configured model.
- **Job discovery:** search terms/locations and network requests go to enabled job-board providers, public feeds, ATS endpoints, and the search provider used for X-Ray discovery.
- **Application and outreach:** Chrome communicates with the job/recruiter sites you use. SMTP sends the email and its contents through the configured mail provider. Gmail/Mail compose buttons open a prefilled draft in that service/client.

These exchanges are necessary for the corresponding features. Review the current privacy and retention terms of Google, job sites, and your mail provider; the repository cannot make claims about their handling after receipt.

## Safety controls and user responsibilities

- **Co-Pilot is the default:** the browser fills the form and stops before final submission. Read the populated form and submit it yourself; then update the app status.
- **Auto-Pilot is optional:** it can submit without a final click from you, subject to the app's checks. It must stop at CAPTCHA, Cloudflare, or login walls and does not attempt to bypass them.
- **Review claims:** the Hallucination Guard checks selected resume facts, but generated text, extracted ledgers, match scores, Q&A answers, and exports still require human verification.
- **Protect credentials:** use an app password for SMTP when required, keep `.env` private, and do not share the dedicated Chrome profile.
- **Check site terms:** use job-board and recruiter sites in ways allowed by their terms; Smart Apply cannot guarantee that automation is accepted by any site.
- **Back up deliberately:** if you back up `profiles/` or `output/`, those backups also contain sensitive personal data.

Demo Mode uses a separate sample workspace so you can explore the UI without uploading your own resume. For details on the AI and submission flow, see [Using Smart Apply](workflow.md).

[Guide home](README.md) · [Configuration](configuration.md) · [Getting started](getting-started.md)
