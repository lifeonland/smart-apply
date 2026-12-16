"""Configuration, environment loading, and cross-platform Chrome detection."""

from __future__ import annotations

import os
import platform
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: str | None, default: int) -> int:
    if value is None or value == "":
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


@dataclass(frozen=True)
class ChromePaths:
    """Resolved local Chrome executable and user-data directory."""

    os_name: str
    executable_path: str | None
    user_data_dir: str | None
    profile_dir: str = "Default"

    @property
    def is_available(self) -> bool:
        return bool(self.executable_path and self.user_data_dir)


def detect_chrome_paths(
    system_name: str | None = None,
    home_dir: Path | None = None,
    env: Mapping[str, str] | None = None,
    check_exists: bool = True,
) -> ChromePaths:
    """Auto-detect Chrome executable and persistent user profile across macOS, Linux, and Windows.

    Respects ``CHROME_EXECUTABLE_PATH``, ``CHROME_USER_DATA_DIR``, and ``CHROME_PROFILE_DIR``
    environment overrides when provided.
    """
    os_name = system_name or platform.system()
    home = home_dir or Path.home()
    environ = env if env is not None else os.environ

    override_exec = (environ.get("CHROME_EXECUTABLE_PATH") or "").strip()
    override_user_data = (environ.get("CHROME_USER_DATA_DIR") or "").strip()
    profile_dir = (environ.get("CHROME_PROFILE_DIR") or "Default").strip() or "Default"

    if os_name == "Darwin":
        exec_candidates = [
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            home / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
        ]
        user_data_candidates = [
            home / "Library/Application Support/Google/Chrome",
            home / "Library/Application Support/Chromium",
        ]
    elif os_name == "Windows":
        local_app_data = Path(
            environ.get("LOCALAPPDATA") or str(home / "AppData" / "Local")
        )
        program_files = Path(environ.get("PROGRAMFILES") or r"C:\Program Files")
        program_files_x86 = Path(
            environ.get("PROGRAMFILES(X86)") or r"C:\Program Files (x86)"
        )
        exec_candidates = [
            program_files / "Google/Chrome/Application/chrome.exe",
            program_files_x86 / "Google/Chrome/Application/chrome.exe",
            local_app_data / "Google/Chrome/Application/chrome.exe",
        ]
        user_data_candidates = [
            local_app_data / "Google/Chrome/User Data",
        ]
    else:
        # Linux / BSD
        exec_candidates = [
            Path("/usr/bin/google-chrome"),
            Path("/usr/bin/google-chrome-stable"),
            Path("/usr/bin/chromium"),
            Path("/usr/bin/chromium-browser"),
            Path("/snap/bin/chromium"),
        ]
        user_data_candidates = [
            home / ".config/google-chrome",
            home / ".config/chromium",
        ]

    def _pick(candidates: list[Path], override: str) -> str | None:
        if override:
            return override
        if not check_exists:
            return str(candidates[0]) if candidates else None
        for candidate in candidates:
            try:
                if candidate.exists():
                    return str(candidate)
            except OSError:
                continue
        return str(candidates[0]) if candidates else None

    return ChromePaths(
        os_name=os_name,
        executable_path=_pick(exec_candidates, override_exec),
        user_data_dir=_pick(user_data_candidates, override_user_data),
        profile_dir=profile_dir,
    )


@dataclass
class AppConfig:
    """Central runtime configuration for Smart Apply."""

    root_dir: Path = field(default_factory=lambda: ROOT_DIR)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    copilot_mode: bool = True
    max_daily_applications: int = 60
    human_delay_min_sec: int = 8
    human_delay_max_sec: int = 20
    discovery_hours_old: int = 4
    min_fit_score: int = 70
    min_ats_score: int = 85
    default_max_jobs: int = 25
    search_include_jobspy: bool = True
    search_include_remote: bool = True
    search_include_xray: bool = True
    log_level: str = "INFO"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from_email: str = ""
    chrome_paths: ChromePaths = field(default_factory=detect_chrome_paths)

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_user and self.smtp_password)

    @property
    def profiles_dir(self) -> Path:
        return self.root_dir / "profiles"

    @property
    def output_dir(self) -> Path:
        return self.root_dir / "output"

    @property
    def resumes_dir(self) -> Path:
        return self.output_dir / "resumes"

    @property
    def screenshots_dir(self) -> Path:
        return self.output_dir / "screenshots"

    @property
    def fact_ledger_path(self) -> Path:
        return self.profiles_dir / "fact_ledger.json"

    @property
    def qa_memory_path(self) -> Path:
        return self.profiles_dir / "qa_memory.json"

    @property
    def applications_log_path(self) -> Path:
        return self.output_dir / "applications_log.csv"

    @property
    def outreach_queue_path(self) -> Path:
        return self.output_dir / "outreach_queue.json"

    @property
    def events_log_path(self) -> Path:
        return self.output_dir / "pipeline_events.jsonl"

    @property
    def discovered_jobs_path(self) -> Path:
        return self.output_dir / "discovered_jobs.json"

    @property
    def last_search_stats_path(self) -> Path:
        return self.output_dir / "last_search_stats.json"

    def ensure_directories(self) -> None:
        """Create local runtime directories if they do not exist."""
        for path in (
            self.profiles_dir,
            self.output_dir,
            self.resumes_dir,
            self.screenshots_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)


DEFAULT_GEMINI_FALLBACK_MODELS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-flash-latest",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
)


def load_config(root_dir: Path | None = None, env_path: Path | None = None) -> AppConfig:
    """Load configuration from ``.env`` and process environment variables."""
    resolved_root = root_dir or ROOT_DIR
    dotenv_target = env_path or (resolved_root / ".env")
    if dotenv_target.exists():
        load_dotenv(dotenv_target, override=True)

    cfg = AppConfig(
        root_dir=resolved_root,
        gemini_api_key=(os.getenv("GEMINI_API_KEY") or "").strip(),
        gemini_model=(os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip(),
        copilot_mode=_parse_bool(os.getenv("COPILOT_MODE"), True),
        max_daily_applications=_parse_int(os.getenv("MAX_DAILY_APPLICATIONS"), 60),
        human_delay_min_sec=_parse_int(os.getenv("HUMAN_DELAY_MIN_SEC"), 8),
        human_delay_max_sec=_parse_int(os.getenv("HUMAN_DELAY_MAX_SEC"), 20),
        discovery_hours_old=_parse_int(os.getenv("DISCOVERY_HOURS_OLD"), 4),
        min_fit_score=_parse_int(os.getenv("MIN_FIT_SCORE"), 70),
        min_ats_score=_parse_int(os.getenv("MIN_ATS_SCORE"), 85),
        default_max_jobs=_parse_int(os.getenv("DEFAULT_MAX_JOBS"), 25),
        search_include_jobspy=_parse_bool(os.getenv("SEARCH_INCLUDE_JOBSPY"), True),
        search_include_remote=_parse_bool(os.getenv("SEARCH_INCLUDE_REMOTE"), True),
        search_include_xray=_parse_bool(os.getenv("SEARCH_INCLUDE_XRAY"), True),
        log_level=(os.getenv("LOG_LEVEL") or "INFO").strip().upper(),
        smtp_host=(os.getenv("SMTP_HOST") or "").strip(),
        smtp_port=_parse_int(os.getenv("SMTP_PORT"), 587),
        smtp_user=(os.getenv("SMTP_USER") or "").strip(),
        smtp_password=(os.getenv("SMTP_PASSWORD") or "").strip(),
        smtp_from_email=(os.getenv("SMTP_FROM_EMAIL") or "").strip(),
        chrome_paths=detect_chrome_paths(),
    )
    cfg.ensure_directories()
    return cfg


def get_gemini_client(config: AppConfig):
    """Construct a ``google.genai.Client`` instance for Gemini API calls."""
    if not config.gemini_api_key or config.gemini_api_key == "your_gemini_api_key_here":
        raise ValueError(
            "GEMINI_API_KEY is not configured. Set it in .env or the Setup tab before running AI steps."
        )
    from google import genai

    return genai.Client(api_key=config.gemini_api_key)


def _is_transient_model_error(exc: Exception) -> bool:
    msg = str(exc).upper()
    return any(
        tok in msg
        for tok in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "OVERLOADED", "NOT_FOUND", "404")
    )


def generate_with_fallback(
    client,
    primary_model: str,
    contents: str,
    config: dict | None = None,
    fallback_models: tuple[str, ...] = DEFAULT_GEMINI_FALLBACK_MODELS,
):
    """Call Gemini ``generate_content`` and automatically fall back on 503/429 model spikes."""
    candidates = [primary_model] + [m for m in fallback_models if m != primary_model]
    last_exc: Exception | None = None
    for model_name in candidates:
        try:
            return client.models.generate_content(
                model=model_name,
                contents=contents,
                config=config,
            )
        except Exception as exc:
            if _is_transient_model_error(exc):
                last_exc = exc
                continue
            raise
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("No Gemini models available for generate_content.")
