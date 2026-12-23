#!/usr/bin/env python3
"""One command for the deterministic release gate.

The gate is a suite, not a single check: the content/date/contact guard, the
rendered-layout guard, and the layout/pixel baseline. This entrypoint runs all
three, aggregates their verdicts per page, and exits non-zero if any tool
reports a finding or fails to run.

The content guard is the sibling lane's tool at tools/guard_content.py. It is
required: a missing tool is an infrastructure failure with a clear message,
never a silent skip. It is called with no arguments (it checks docs/ by
default) and its exit status is its verdict. When it reports findings, its
`<path>: <rule> [...]` lines name the failing pages; those pages are marked
content=fail and the rest pass, because the tool checks every page. If its
output cannot be parsed, a non-zero exit fails every page rather than guessing.

The combined JSON is the input to tools/gate_report_deterministic.py, which
turns it into the content-addressed release report.

Usage:
  python3 tools/guard_all.py
  python3 tools/guard_all.py --json /tmp/guard-all.json
  python3 tools/guard_all.py --pages index.html,act-now.html --widths 412,1440
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "docs")
CONTENT_TOOL = os.path.join(ROOT, "tools", "guard_content.py")
VISUAL_TOOL = os.path.join(ROOT, "tools", "guard_visual.py")
BASELINE_TOOL = os.path.join(ROOT, "tools", "guard_baseline.py")

LAYOUT_CHECKS = ("overflow", "offscreen", "masthead", "footer", "targets",
                 "paint", "grids", "alignment")

# A guard_content finding line: "  docs/index.html: retired_phrases [id]: ..."
FINDING_RE = re.compile(r"^\s{2}(?P<path>[^\s:][^:]*): (?P<rule>[a-z_]+) "
                        r"\[(?P<entry>[^\]]+)\]")


def _run(command, timeout, json_out=None):
    started = time.time()
    try:
        proc = subprocess.run(command, cwd=ROOT, capture_output=True,
                              text=True, timeout=timeout)
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "duration_s": round(time.time() - started, 2),
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "json": json_out,
        }
    except subprocess.TimeoutExpired as error:
        return {
            "ok": False,
            "returncode": "timeout",
            "duration_s": round(time.time() - started, 2),
            "stdout": error.stdout or "",
            "stderr": f"timed out after {timeout}s",
            "json": json_out,
        }
    except OSError as error:
        return {
            "ok": False,
            "returncode": "exec-error",
            "duration_s": round(time.time() - started, 2),
            "stdout": "",
            "stderr": str(error),
            "json": json_out,
        }


def _load_report(path):
    if not path or not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def run_content(timeout, json_path):
    if not os.path.exists(CONTENT_TOOL):
        return {
            "ok": False,
            "returncode": "missing",
            "duration_s": 0.0,
            "stdout": "",
            "stderr": (
                f"{os.path.relpath(CONTENT_TOOL, ROOT)} is missing. The "
                "deterministic gate requires the content guard; this is not a "
                "skip. The content lane owns that tool."),
            "json": None,
            "report": None,
            "parsed_pages": False,
        }
    result = _run([sys.executable, CONTENT_TOOL], timeout)
    pages = {}
    findings = []
    for line in result["stdout"].splitlines():
        match = FINDING_RE.match(line)
        if not match:
            continue
        page = match.group("path")
        pages[page] = {"ok": False,
                       "checks": {"content": "fail", "dates": "fail",
                                  "contacts": "fail"}}
        findings.append(line.strip())
    result["report"] = {"ok": result["ok"], "pages": pages,
                        "findings": findings}
    result["parsed_pages"] = bool(pages)
    return result


def run_visual(timeout, pages, widths, json_path):
    command = [sys.executable, VISUAL_TOOL, "--json", json_path]
    if pages:
        command += ["--pages", pages]
    if widths:
        command += ["--widths", widths]
    result = _run(command, timeout, json_out=json_path)
    result["report"] = _load_report(json_path)
    return result


def run_baseline(timeout, pages, widths, json_path):
    command = [sys.executable, BASELINE_TOOL, "--json", json_path]
    if pages:
        command += ["--pages", pages]
    if widths:
        command += ["--widths", widths]
    result = _run(command, timeout, json_out=json_path)
    result["report"] = _load_report(json_path)
    return result


def _content_page_status(content):
    """({page: "pass"|"fail"}, default) from the content tool's output.

    The tool prints one finding line per failing page. A clean run names no
    pages, so its exit status is the default for every page. A non-zero run
    whose output could not be parsed is a default fail: the gate never guesses
    that an unreadable failure was someone else's page.
    """
    report = content.get("report") or {}
    pages = report.get("pages")
    if isinstance(pages, dict) and pages:
        status = {}
        for page, entry in pages.items():
            if isinstance(entry, dict):
                status[page] = "pass" if entry.get("ok", True) else "fail"
            else:
                status[page] = "pass" if entry else "fail"
        return status, "pass"
    if content.get("ok"):
        return {}, "pass"
    if content.get("parsed_pages"):
        return {}, "pass"
    return {}, "fail"


def aggregate(tools):
    """Per-page check map from the three tool reports."""
    pages = {}
    visual_report = tools["visual"].get("report") or {}
    for page, entry in (visual_report.get("by_page") or {}).items():
        checks = entry.get("checks") or {}
        layout_ok = all(checks.get(name, "pass") in ("pass", "n/a")
                        for name in LAYOUT_CHECKS)
        pages[page] = {
            "content": "unknown",
            "layout": "pass" if layout_ok else "fail",
            "accessibility": checks.get("axe", "pass"),
            "baseline": "unknown",
            "checks": dict(checks),
        }
    baseline_report = tools["baseline"].get("report") or {}
    for page, entry in (baseline_report.get("by_page") or {}).items():
        target = pages.setdefault(page, {
            "content": "unknown", "layout": "unknown",
            "accessibility": "unknown", "baseline": "unknown", "checks": {}})
        target["baseline"] = "pass" if entry.get("status") == "pass" else "fail"
        target["checks"].update({
            "baseline_layout": entry.get("layout", "unknown"),
            "baseline_pixels": entry.get("pixels", "n/a"),
        })
    content_pages, content_default = _content_page_status(tools["content"])
    for page, target in pages.items():
        target["content"] = content_pages.get(page, content_default)
        target["status"] = "pass" if all(
            target[key] == "pass"
            for key in ("content", "layout", "accessibility", "baseline")
        ) else "fail"
    for page, status in content_pages.items():
        if page not in pages:
            pages[page] = {
                "content": status,
                "layout": "unknown",
                "accessibility": "unknown",
                "baseline": "unknown",
                "checks": {},
                "status": "fail",
            }
    return pages


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Run the deterministic release gate (content + layout + "
                    "accessibility + baselines).")
    parser.add_argument("--pages", default=None,
                        help="comma-separated page paths for the rendered guards")
    parser.add_argument("--widths", default=None,
                        help="comma-separated widths for the rendered guards")
    parser.add_argument("--timeout", type=int, default=1200,
                        help="per-tool timeout in seconds (default: 1200)")
    parser.add_argument("--json", default=None,
                        help="write the combined report JSON here")
    args = parser.parse_args(argv)

    started = time.time()
    tmp = tempfile.mkdtemp(prefix="psp-guard-all-")

    def run_and_show(name, runner, *args):
        result = runner(*args)
        print(f"--- {name} (exit {result['returncode']}, "
              f"{result['duration_s']}s) ---", flush=True)
        if result["stdout"]:
            print(result["stdout"].rstrip(), flush=True)
        if result["stderr"]:
            print(result["stderr"].rstrip(), file=sys.stderr, flush=True)
        return result

    try:
        tools = {
            "content": run_and_show(
                "content", run_content, args.timeout,
                os.path.join(tmp, "content.json")),
            "visual": run_and_show(
                "visual", run_visual, args.timeout, args.pages, args.widths,
                os.path.join(tmp, "visual.json")),
            "baseline": run_and_show(
                "baseline", run_baseline, args.timeout, args.pages,
                args.widths, os.path.join(tmp, "baseline.json")),
        }
        pages = aggregate(tools)
    finally:
        for name in ("content.json", "visual.json", "baseline.json"):
            path = os.path.join(tmp, name)
            if os.path.exists(path):
                os.remove(path)
        os.rmdir(tmp)

    failed = sorted(page for page, entry in pages.items()
                    if entry["status"] != "pass")
    report = {
        "tool": "guard_all",
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(
            timespec="seconds"),
        "duration_s": round(time.time() - started, 2),
        "ok": all(tool["ok"] for tool in tools.values()) and not failed,
        "tools": {
            name: {
                "ok": tool["ok"],
                "returncode": tool["returncode"],
                "duration_s": tool["duration_s"],
                "json": tool.get("json"),
                "report_ok": (tool.get("report") or {}).get("ok"),
            }
            for name, tool in tools.items()
        },
        "pages": pages,
    }
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
            fh.write("\n")
    if report["ok"]:
        print(f"guard_all: PASS — content, layout, accessibility and baselines "
              f"green across {len(pages)} page(s), {report['duration_s']}s")
        return 0
    print(f"guard_all: FAIL — {len(failed)} page(s) with findings; "
          f"{', '.join(name for name, tool in tools.items() if not tool['ok'])} "
          "tool(s) did not pass", file=sys.stderr)
    for page in failed[:20]:
        entry = pages[page]
        print(f"  {page}: content={entry['content']} layout={entry['layout']} "
              f"accessibility={entry['accessibility']} "
              f"baseline={entry['baseline']}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
