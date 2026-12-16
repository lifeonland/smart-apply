"""Generate a rich GitHub Actions Step Summary from pytest JUnit XML output."""

from __future__ import annotations

import os
import platform
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path


def _escape_md(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def build_summary_markdown(xml_path: Path, compile_ok: bool = True) -> str:
    """Format a Markdown test report suitable for $GITHUB_STEP_SUMMARY."""
    if not xml_path.exists():
        return (
            "## Smart Apply CI Summary\n\n"
            "> [!WARNING]\n"
            "> `pytest` JUnit XML report was not generated (the job may have failed before running tests).\n"
        )

    tree = ET.parse(xml_path)
    root = tree.getroot()
    suites = root.findall(".//testsuite") if root.tag == "testsuites" else [root]

    total = 0
    failures = 0
    errors = 0
    skipped = 0
    total_time = 0.0

    by_module: dict[str, dict[str, float | int]] = defaultdict(
        lambda: {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "time": 0.0}
    )
    case_rows: list[tuple[str, str, str, float, str]] = []
    failure_details: list[tuple[str, str]] = []

    for suite in suites:
        total_time += float(suite.attrib.get("time", "0") or 0.0)
        for tc in suite.findall("testcase"):
            total += 1
            classname = tc.attrib.get("classname", "tests")
            name = tc.attrib.get("name", "unknown")
            dur = float(tc.attrib.get("time", "0") or 0.0)
            parts = classname.split(".")
            if len(parts) >= 2 and parts[-1][:1].isupper():
                module_name = ".".join(parts[:-1])
            else:
                module_name = classname

            fail_el = tc.find("failure")
            err_el = tc.find("error")
            skip_el = tc.find("skipped")

            if fail_el is not None or err_el is not None:
                if fail_el is not None:
                    failures += 1
                    detail = (fail_el.text or fail_el.attrib.get("message", "")).strip()
                else:
                    errors += 1
                    detail = (err_el.text or err_el.attrib.get("message", "")).strip() if err_el is not None else ""
                status = "❌ FAILED"
                by_module[module_name]["failed"] += 1
                failure_details.append((f"{module_name}::{name}", detail))
            elif skip_el is not None:
                skipped += 1
                status = "⏭️ SKIPPED"
                by_module[module_name]["skipped"] += 1
            else:
                status = "✅ PASSED"
                by_module[module_name]["passed"] += 1

            by_module[module_name]["total"] += 1
            by_module[module_name]["time"] = float(by_module[module_name]["time"]) + dur
            case_rows.append((status, module_name, name, dur, ""))

    passed = total - failures - errors - skipped
    overall_ok = (failures + errors) == 0 and total > 0 and compile_ok
    badge = "✅ All Checks Passed" if overall_ok else "❌ CI Failures Detected"
    pass_rate = f"{(passed / total) * 100:.1f}%" if total else "0.0%"
    py_ver = platform.python_version()

    lines: list[str] = [
        f"## Smart Apply CI — {badge}",
        "",
        "| Metric | Value |",
        "| :--- | :--- |",
        f"| **Python** | `{py_ver}` (`{platform.system()}`) |",
        f"| **Syntax Check (`py_compile`)** | {'✅ Passed' if compile_ok else '❌ Failed'} |",
        f"| **Total Tests** | **{total}** |",
        f"| **Passed** | **{passed}** ({pass_rate}) |",
        f"| **Failed / Errors** | **{failures + errors}** |",
        f"| **Skipped** | **{skipped}** |",
        f"| **Duration** | **{total_time:.2f}s** |",
        "",
        "### Results by Test Suite",
        "",
        "| Test Suite | Total | Passed | Failed | Skipped | Time |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]

    for mod in sorted(by_module):
        st = by_module[mod]
        lines.append(
            f"| `{_escape_md(mod)}` | {st['total']} | {st['passed']} | {st['failed']} | {st['skipped']} | {float(st['time']):.2f}s |"
        )

    if failure_details:
        lines.extend(["", "### Failure Details", ""])
        for test_id, trace in failure_details:
            lines.extend(
                [
                    f"<details><summary>❌ <code>{_escape_md(test_id)}</code></summary>",
                    "",
                    "```text",
                    trace[:4000] if trace else "No traceback captured.",
                    "```",
                    "",
                    "</details>",
                ]
            )

    lines.extend(
        [
            "",
            f"<details><summary>📋 All {total} Test Cases</summary>",
            "",
            "| Status | Suite | Test Case | Duration |",
            "| :---: | :--- | :--- | :---: |",
        ]
    )
    for status, mod, name, dur, _ in case_rows:
        lines.append(f"| {status} | `{_escape_md(mod)}` | `{_escape_md(name)}` | {dur * 1000:.0f} ms |")
    lines.extend(["", "</details>", ""])
    return "\n".join(lines)


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: write_ci_summary.py <junit-xml-path> [compile-outcome]", file=sys.stderr)
        return 2

    xml_path = Path(sys.argv[1])
    compile_outcome = sys.argv[2].lower() if len(sys.argv) > 2 else "success"
    compile_ok = compile_outcome == "success"
    markdown = build_summary_markdown(xml_path, compile_ok=compile_ok)

    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(markdown + "\n")
    else:
        print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
