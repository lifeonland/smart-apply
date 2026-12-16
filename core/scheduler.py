"""Automated Daily Schedule helper supporting macOS LaunchAgents and POSIX crontab."""

from __future__ import annotations

import getpass
import platform
import plistlib
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any, Literal

from core.config import AppConfig

LAUNCH_AGENT_LABEL = "com.smartapply.daily"
CRON_MARKER = "# SmartApplyDaily"


def _resolve_python_executable(config: AppConfig) -> str:
    venv_unix = config.root_dir / ".venv" / "bin" / "python"
    if venv_unix.exists():
        return str(venv_unix)
    venv_win = config.root_dir / ".venv" / "Scripts" / "python.exe"
    if venv_win.exists():
        return str(venv_win)
    return sys.executable


def build_schedule_spec(
    config: AppConfig,
    hour: int = 8,
    minute: int = 30,
    max_jobs: int = 60,
    hours_old: int = 24,
    mode: Literal["dry-run", "copilot", "autopilot"] = "dry-run",
) -> dict[str, Any]:
    """Build deterministic CLI arguments, cron expression, and log path for scheduled runs."""
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Schedule time must use 0-23 hour and 0-59 minute.")

    python_exe = _resolve_python_executable(config)
    log_path = config.output_dir / "scheduled_run.log"
    cli_args = [
        str(config.root_dir / "cli.py"),
        "run",
        "--hours-old",
        str(int(hours_old)),
        "--max-jobs",
        str(int(max_jobs)),
    ]
    if mode == "dry-run":
        cli_args.append("--dry-run")
    elif mode == "autopilot":
        cli_args.append("--autopilot")

    cmd_parts = [python_exe, *cli_args]
    shell_cmd = (
        f"cd {shlex.quote(str(config.root_dir))} && "
        f"{' '.join(shlex.quote(p) for p in cmd_parts)} >> {shlex.quote(str(log_path))} 2>&1"
    )
    cron_expr = f"{minute} {hour} * * *"
    cron_line = f"{cron_expr} {shell_cmd} {CRON_MARKER}"

    return {
        "hour": hour,
        "minute": minute,
        "max_jobs": int(max_jobs),
        "hours_old": int(hours_old),
        "mode": mode,
        "python_executable": python_exe,
        "cli_args": cli_args,
        "program_arguments": cmd_parts,
        "log_path": str(log_path),
        "cron_expression": cron_expr,
        "shell_command": shell_cmd,
        "cron_line": cron_line,
    }


def build_launchd_plist_bytes(
    config: AppConfig,
    hour: int = 8,
    minute: int = 30,
    max_jobs: int = 60,
    hours_old: int = 24,
    mode: Literal["dry-run", "copilot", "autopilot"] = "dry-run",
) -> bytes:
    """Serialize a macOS LaunchAgent XML plist for daily Smart Apply runs."""
    spec = build_schedule_spec(
        config=config,
        hour=hour,
        minute=minute,
        max_jobs=max_jobs,
        hours_old=hours_old,
        mode=mode,
    )
    payload = {
        "Label": LAUNCH_AGENT_LABEL,
        "ProgramArguments": spec["program_arguments"],
        "WorkingDirectory": str(config.root_dir),
        "StartCalendarInterval": {"Hour": int(hour), "Minute": int(minute)},
        "StandardOutPath": spec["log_path"],
        "StandardErrorPath": spec["log_path"],
        "RunAtLoad": False,
    }
    return plistlib.dumps(payload)


def get_launch_agent_path(launch_agents_dir: Path | None = None) -> Path:
    base_dir = launch_agents_dir or (Path.home() / "Library" / "LaunchAgents")
    return base_dir / f"{LAUNCH_AGENT_LABEL}.plist"


def get_schedule_status(launch_agents_dir: Path | None = None) -> dict[str, Any]:
    """Inspect whether a Smart Apply LaunchAgent or crontab entry is currently configured."""
    os_name = platform.system()
    plist_path = get_launch_agent_path(launch_agents_dir)
    plist_installed = plist_path.exists()
    plist_details: dict[str, Any] = {}
    if plist_installed:
        try:
            raw = plistlib.loads(plist_path.read_bytes())
            cal = raw.get("StartCalendarInterval") or {}
            plist_details = {
                "hour": cal.get("Hour"),
                "minute": cal.get("Minute"),
                "program_arguments": raw.get("ProgramArguments", []),
            }
        except Exception:
            plist_details = {}

    cron_installed = False
    cron_line = ""
    user_cron_lines: list[str] = []
    if os_name != "Windows" and launch_agents_dir is None:
        try:
            res = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=5)
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    stripped = line.strip()
                    if stripped and not stripped.startswith("#"):
                        user_cron_lines.append(stripped)
                    if CRON_MARKER in line:
                        cron_installed = True
                        cron_line = stripped
        except Exception:
            pass

    return {
        "os_name": os_name,
        "current_user": getpass.getuser(),
        "launch_agent_path": str(plist_path),
        "launch_agent_installed": plist_installed,
        "launch_agent_details": plist_details,
        "cron_installed": cron_installed,
        "cron_line": cron_line,
        "user_cron_count": len(user_cron_lines),
    }


def install_macos_launch_agent(
    config: AppConfig,
    hour: int = 8,
    minute: int = 30,
    max_jobs: int = 60,
    hours_old: int = 24,
    mode: Literal["dry-run", "copilot", "autopilot"] = "dry-run",
    launch_agents_dir: Path | None = None,
) -> Path:
    """Write ``com.smartapply.daily.plist`` and register it with launchctl on macOS."""
    plist_path = get_launch_agent_path(launch_agents_dir)
    plist_path.parent.mkdir(parents=True, exist_ok=True)
    plist_bytes = build_launchd_plist_bytes(
        config=config,
        hour=hour,
        minute=minute,
        max_jobs=max_jobs,
        hours_old=hours_old,
        mode=mode,
    )
    plist_path.write_bytes(plist_bytes)

    if platform.system() == "Darwin" and launch_agents_dir is None:
        subprocess.run(["launchctl", "unload", str(plist_path)], check=False, capture_output=True, timeout=5)
        subprocess.run(["launchctl", "load", str(plist_path)], check=False, capture_output=True, timeout=5)

    return plist_path


def remove_macos_launch_agent(launch_agents_dir: Path | None = None) -> bool:
    """Unload and remove ``com.smartapply.daily.plist`` if present."""
    plist_path = get_launch_agent_path(launch_agents_dir)
    if not plist_path.exists():
        return False
    if platform.system() == "Darwin" and launch_agents_dir is None:
        subprocess.run(["launchctl", "unload", str(plist_path)], check=False, capture_output=True, timeout=5)
    plist_path.unlink(missing_ok=True)
    return True


def upsert_crontab_line(existing_crontab: str, new_cron_line: str) -> str:
    """Pure helper returning updated crontab text with one Smart Apply entry."""
    lines = [line for line in (existing_crontab or "").splitlines() if CRON_MARKER not in line and line.strip()]
    if new_cron_line.strip():
        lines.append(new_cron_line.strip())
    return ("\n".join(lines) + "\n") if lines else ""


def install_crontab_entry(
    config: AppConfig,
    hour: int = 8,
    minute: int = 30,
    max_jobs: int = 60,
    hours_old: int = 24,
    mode: Literal["dry-run", "copilot", "autopilot"] = "dry-run",
) -> str:
    """Install or update the Smart Apply daily entry in the current user's crontab."""
    spec = build_schedule_spec(
        config=config,
        hour=hour,
        minute=minute,
        max_jobs=max_jobs,
        hours_old=hours_old,
        mode=mode,
    )
    existing = ""
    res = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=5)
    if res.returncode == 0:
        existing = res.stdout
    updated = upsert_crontab_line(existing, spec["cron_line"])
    subprocess.run(["crontab", "-"], input=updated, text=True, check=True, timeout=5)
    return spec["cron_line"]


def remove_crontab_entry() -> bool:
    """Remove any Smart Apply daily entry from the current user's crontab."""
    res = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=5)
    if res.returncode != 0 or CRON_MARKER not in res.stdout:
        return False
    updated = upsert_crontab_line(res.stdout, "")
    subprocess.run(["crontab", "-"], input=updated, text=True, check=True, timeout=5)
    return True
