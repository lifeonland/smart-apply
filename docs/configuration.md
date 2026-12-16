# Configuration

Settings can be entered in **Home → Settings & Automation** or stored in a project-local `.env` file. Start from `.env.example`; environment variables take precedence after being loaded by the app. Never commit `.env` or real profile data.

## AI and job-search settings

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | unset | Required for real AI workflows; obtain from Google AI Studio. |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Primary model; the app has a fallback list for selected transient/model errors. |
| `DISCOVERY_HOURS_OLD` | `4` | Requested job freshness window in hours. Missing/unparseable dates may not be filtered as old. |
| `MIN_FIT_SCORE` | `70` | Minimum overall fit score for a job to pass the fit gate. |
| `MIN_ATS_SCORE` | `85` | Target keyword coverage that can trigger one additional tailoring pass; not a hard acceptance gate. |
| `DEFAULT_MAX_JOBS` | `25` | Search screen's default scan limit. The CLI `run` default is 60. |
| `SEARCH_INCLUDE_JOBSPY` | `true` | Enable major-board searches via `python-jobspy`. |
| `SEARCH_INCLUDE_REMOTE` | `true` | Enable remote feeds. |
| `SEARCH_INCLUDE_XRAY` | `true` | Enable direct ATS/niche search. |
| `MAX_DAILY_APPLICATIONS` | `60` | Daily submission cap (the UI permits 1–300). |
| `HUMAN_DELAY_MIN_SEC` | `8` | Lower bound for pacing between batch applications. |
| `HUMAN_DELAY_MAX_SEC` | `20` | Upper bound for pacing between batch applications. |
| `LOG_LEVEL` | `INFO` | Application log verbosity. |

## Chrome

Chrome paths are detected on macOS, Linux, and Windows. These overrides are optional:

| Variable | Purpose |
| --- | --- |
| `CHROME_EXECUTABLE_PATH` | Explicit Chrome/Chromium executable path. |
| `CHROME_USER_DATA_DIR` | Override the detected Chrome user-data directory. |
| `CHROME_PROFILE_DIR` | Chrome profile name; defaults to `Default`. |
| `CHROME_BROWSER_MODE` | Browser session mode: `dedicated` (default, Smart Apply's `output/chrome_profile`), `attach`, or `copy_profile`. |

Use the Home screen's **Open Smart Apply Chrome (Sign In Once)** button to sign into portals in the dedicated profile. That profile contains session cookies and should be treated as sensitive. Do not use a browser profile you are not authorized to access.

## Optional SMTP

To send a recruiter email directly instead of opening a prefilled mail compose window, configure:

```dotenv
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=you@example.com
SMTP_PASSWORD=your-provider-app-password
SMTP_FROM_EMAIL=you@example.com
```

Use a provider-approved app password or credential. `SMTP_PASSWORD` is a secret; do not paste it into issue reports or commit it. SMTP sending is direct and not held for a final confirmation inside Smart Apply once you press **Send Direct (SMTP)**.

## Daily scheduling

The Home settings include optional daily schedules on macOS (LaunchAgent or crontab) and POSIX systems with `crontab`. Windows scheduling is not implemented by this screen. Available modes are safe dry-run (discover, score, tailor/draft; no browser application), Co-Pilot (fill and wait for your submission), and Auto-Pilot (hands-free where allowed). See [CLI & scheduling](cli-and-scheduling.md) before enabling recurring runs.

[Guide home](README.md) · [Privacy & safety](privacy.md)
