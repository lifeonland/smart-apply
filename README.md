<p align="left">
  <img src="assets/smartapply_logo.svg" alt="Smart Apply Logo" width="56" height="56" />
</p>

# Smart Apply

**Stop spray-and-pray. Maximize callbacks with truth-grounded ATS resume tailoring, Co-Pilot Chrome auto-fill, and direct recruiter outreach — in a local-first workflow you control.**

[![Python 3.11 - 3.13](https://img.shields.io/badge/Python-3.11%20%7C%203.12%20%7C%203.13-18181B?style=flat-square&logo=python&logoColor=white)](pyproject.toml)
[![Managed with uv](https://img.shields.io/badge/Package%20Manager-uv-059669?style=flat-square)](https://docs.astral.sh/uv/)
[![Cross-Platform](https://img.shields.io/badge/OS-macOS%20%7C%20Linux%20%7C%20Windows-18181B?style=flat-square)](#quickstart-3-steps)
[![License: MIT](https://img.shields.io/badge/License-MIT-059669?style=flat-square)](LICENSE)
[![CI Workflow](https://img.shields.io/badge/CI-pytest%20verified-059669?style=flat-square)](.github/workflows/ci.yml)

Works for **any profession** (Tech, Finance, Healthcare, Operations, Design, Executive) and **any region**, with **zero monthly subscription** — powered by your own Google Gemini key and local Chrome. Candidate profiles and generated files are stored locally; AI features and job discovery communicate with external services.

---

## Why Smart Apply?

Most AI apply tools either blast the same PDF blindly or let an LLM invent fake job titles and inflated metrics. Smart Apply takes an **anti-AI-slop, callback-first** approach:

| Capability | Typical Auto-Apply Bots | Smart Apply |
| :--- | :--- | :--- |
| **Resume Integrity** | Generic AI rewrites or invented metrics | **Verified Fact Ledger + Hallucination Guard** checks employers, dates, titles & numbers |
| **Change Visibility** | Black-box PDF output | Side-by-side **Original vs. Tailored** diff + PDF, DOCX, Markdown, TXT, HTML exports |
| **Submission Safety** | Blind auto-submit / frequent bot blocks | **Co-Pilot Mode** fills in dedicated Chrome & pauses before Submit |
| **Job Quality** | Single board, stale/ghost listings | Scans LinkedIn, Indeed, Glassdoor, Naukri, remote feeds & direct ATS + filters closed roles |
| **After Applying** | Stops at "Submit" | **Recruiter Bypass** (notes capped at 280 characters + cold email) & **A/B Callback Analytics** |
| **Privacy & Cost** | SaaS hosting candidate data | **Local-first storage**, open-source MIT, and your own Gemini API key; AI and job-site requests still leave your device |

---

## Inside the App

<table>
  <tr>
    <td width="50%">
      <strong>Home & Daily Momentum</strong><br/>
      <img src="assets/demo_home.png" alt="Smart Apply Home Overview" />
    </td>
    <td width="50%">
      <strong>Search & Apply Queue</strong><br/>
      <img src="assets/demo_search_apply.png" alt="Smart Apply Search and Apply" />
    </td>
  </tr>
  <tr>
    <td width="50%">
      <strong>Resume Studio (Side-by-Side Diff)</strong><br/>
      <img src="assets/demo_resume_studio.png" alt="Smart Apply Resume Studio Diff" />
    </td>
    <td width="50%">
      <strong>Callback Analytics & A/B Angles</strong><br/>
      <img src="assets/demo_analytics.png" alt="Smart Apply Callback Analytics" />
    </td>
  </tr>
</table>

---

## How It Works

![Smart Apply Architecture Workflow](assets/workflow_diagram.png)

1. **Home** — Upload one `.pdf` or `.docx` resume, add your Gemini API key, manage screening Q&A memory, or configure an optional per-user schedule.
2. **Search & Apply** — Scan roles, review fit scores, inspect original vs. tailored resumes and cover letters, export files, and fill application forms in Chrome.
3. **Recruiter Bypass** — Review and edit concise LinkedIn notes and follow-up emails, then choose LinkedIn, Gmail, Mail, or optional SMTP sending.
4. **Callback Analytics** — Track the application funnel and compare outcomes by resume positioning angle.

---

## Quickstart (3 Steps)

### 1. Install dependencies
```bash
uv sync
```
> Uses local Google Chrome automatically for clean PDF generation — no extra system PDF libraries required.

### 2. Optional: configure `.env` (or enter in the UI)
```bash
cp .env.example .env
# Add your key from https://aistudio.google.com/apikey
```

### 3. Launch Smart Apply
```bash
uv run streamlit run app.py --server.port 8502
```
- **Try without an API key or resume:** Open **http://localhost:8502/?demo=1** (or click **🧪 Try Interactive Demo** on **Home**) to explore all 4 tabs with isolated sample data.
- **CLI / Headless Automation:** Run `uv run python cli.py status`, `uv run python cli.py discover`, or `uv run python cli.py run --dry-run`.

---

## Documentation

Start with the [documentation guide](docs/README.md) for setup, the end-to-end workflow, configuration, privacy, and CLI/scheduling details.

## Privacy, Tests & Contributing

- Your `.env`, candidate profile (`profiles/`), Chrome session, and logs/generated resumes (`output/`) are stored locally and excluded in [.gitignore](.gitignore). **This does not mean all processing is offline:** resume/profile details are sent to Google Gemini for AI features, while discovery and application steps contact job sites and other services. See the [privacy guide](docs/privacy.md).
- Run compilation and unit tests anytime:
  ```bash
  uv run python -m py_compile app.py cli.py core/*.py
  uv run pytest -v
  ```
- Contributions for new job portals, ATS form handlers, and tests are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

MIT License — see [LICENSE](LICENSE).
