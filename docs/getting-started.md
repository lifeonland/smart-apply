# Getting started

## Requirements

- Python **3.11–3.13** (`pyproject.toml` requires `>=3.11,<3.14`)
- [`uv`](https://docs.astral.sh/uv/) for dependency management
- Google Chrome for browser application workflows (Smart Apply detects common installations)
- A Google Gemini API key for real AI-assisted onboarding, scoring, tailoring, and outreach

The interface and CLI run locally. Gemini API calls and job-board/network requests require an internet connection. Chrome is not required just to open the interface or explore Demo Mode.

## Install and launch

From the repository directory:

```bash
uv sync
uv run streamlit run app.py --server.port 8502
```

Open <http://localhost:8502>. To stop the local server, press `Ctrl+C` in its terminal.

## Try Demo Mode first

Demo Mode uses a separate sample workspace and does not require your resume or API key. Start it with either:

- The **Try Interactive Demo** button on Home, or
- <http://localhost:8502/?demo=1>

It is an interface preview, not a live job search. Application and batch actions are disabled in demo mode.

## Set up a real profile

1. Get a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).
2. Either enter it in **Home → Settings & Automation**, or create a local `.env` from the sample:
   ```bash
   cp .env.example .env
   ```
   Set `GEMINI_API_KEY` in `.env`; do not commit that file.
3. Upload a text-readable `.pdf` or `.docx` resume on **Home** and choose **Read My Resume**. Scanned/image-only PDFs may not yield extractable text.
4. Review the extracted profile and edit your name, history, skills, locations, exclusions, authorization, and compensation preferences under **Profile & Q&A**. Do not assume extraction is perfect.
5. Keep **Ask me first (Recommended)** selected under **Settings & Automation** for initial use.

Smart Apply extracts resume text and asks Gemini to structure it into a local Verified Fact Ledger. The ledger contains personal details and the source resume text. Treat `profiles/fact_ledger.json` as sensitive.

## Start a search

In **Search & Apply**, enter a role and location (or leave them blank to use profile preferences), choose search sources under **Options**, then select **Find Jobs**. This only discovers and scores roles; review the queue before tailoring or applying. The [workflow guide](workflow.md) describes the next steps.

## Common first-run issues

- **No matches:** broaden titles/locations, increase the freshness window, enable more search source groups, or lower the minimum fit score. Results depend on public feeds and job-board availability.
- **No resume text extracted:** use a text-based PDF or DOCX rather than a scanned image.
- **Gemini key error:** check that `GEMINI_API_KEY` is set and that the key is active; restart the app after editing `.env`.
- **Chrome not found:** install Google Chrome or configure `CHROME_EXECUTABLE_PATH`; browser-fill actions need a working local browser.

[Guide home](README.md) · [Configuration](configuration.md) · [Privacy & safety](privacy.md)
