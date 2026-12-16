# CLI and daily scheduling

The CLI is useful for onboarding, diagnostics, repeatable dry-runs, and headless workflows. Run commands from the project directory with `uv run python cli.py`.

## Commands

### Onboard a resume

```bash
uv run python cli.py onboard /path/to/resume.pdf
```

Accepts `.pdf` or `.docx`, requires a configured Gemini key, and saves the extracted ledger to `profiles/fact_ledger.json`.

### Discover and score only

```bash
uv run python cli.py discover
uv run python cli.py discover --hours-old 24 --no-jobspy
```

Requires an existing Fact Ledger. Prints normalized job records as JSON; it does not tailor resumes or apply. Options include `--hours-old`, `--no-jobspy`, `--no-remote`, and `--no-xray`.

### Run the pipeline

```bash
uv run python cli.py run --dry-run
uv run python cli.py run --dry-run --max-jobs 25 --hours-old 24 --no-outreach
```

`run` defaults to up to 60 jobs, generates tailored resumes and outreach drafts, and normally proceeds to browser application. `--dry-run` disables browser application; it still performs discovery/scoring/tailoring and can send prompts to Gemini. `--no-outreach` skips outreach drafts. `--autopilot` forces `COPILOT_MODE=false` for unattended submission, so use it only if you intentionally accept that behavior and understand the safeguards described in [Privacy & safety](privacy.md).

### View funnel status

```bash
uv run python cli.py status
```

Prints application funnel and resume-angle metrics as JSON from the local application log.

## Schedule from the UI

Open **Home → Settings & Automation → Automated Daily Schedule**. Choose a time, job cap, freshness window, and one of:

- **Tailor & Draft Only (Safe Dry Run):** no browser submission.
- **Fill Forms & Wait (Co-Pilot):** fill forms and stop for your click.
- **Hands-Free Auto-Apply:** run in Auto-Pilot mode; applications may be submitted without per-job confirmation.

macOS offers a LaunchAgent and crontab; other POSIX systems offer crontab. The scheduling controls do not install a Windows task. Scheduled output is appended to `output/scheduled_run.log`. Keep the machine available at the scheduled time, and ensure the key, profile, Chrome session (for apply modes), and network access work in the scheduled user's environment.

Review an installed schedule and its generated command in the settings UI. Use **Disable** or **Remove Cron** there to remove Smart Apply's entry. A dry-run is the recommended first scheduled run.

## Return codes and data

The CLI emits structured progress messages for `run`; `discover` prints JSON and `status` prints JSON. Local profile, job, resume, outreach, and event files are stored under `profiles/` and `output/`. See the [configuration reference](configuration.md) for defaults and [privacy guide](privacy.md) for data flow.

[Guide home](README.md) · [Using Smart Apply](workflow.md)
