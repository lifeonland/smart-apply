# Contributing to Smart Apply

Thanks for helping improve **Smart Apply**! Pull requests for new job portals, ATS form handlers, regional discovery adapters, and UI/accessibility fixes are very welcome.

## Local Setup

1. Clone the repo and install dependencies with `uv`:
   ```bash
   uv sync
   ```
2. Launch the app in **Demo Sandbox** (no API key or personal resume needed):
   ```bash
   uv run streamlit run app.py --server.port 8502
   ```
   Then click **Try Interactive Demo** on the Home tab (or open `http://localhost:8502/?demo=1`).

## Running Checks Before Submitting

Run compilation and unit tests before opening a PR:

```bash
uv run python -m py_compile app.py cli.py core/*.py
uv run pytest -v
```

## Good Areas to Contribute

- **Job Portals & ATS Sources (`core/discovery.py`)**: Add clean extractors or regional remote feeds with closed-job detection.
- **Form Handling (`core/applier.py`)**: Improve field mapping for common ATS portals (Greenhouse, Lever, Ashby, Workable) while preserving **Co-Pilot Mode** safeguards.
- **Hallucination Guard Rules (`core/tailor.py`)**: Expand deterministic verification checks and regression tests in `tests/test_hallucination_guard.py`.
- **Tests (`tests/`)**: Add unit tests for any new helper or parser.

## Privacy Reminder

Never commit `.env`, `profiles/fact_ledger.json`, `profiles/qa_memory.json`, or `output/` files. Keep example fixtures strictly synthetic.
