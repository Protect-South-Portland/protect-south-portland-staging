#!/usr/bin/env python3
"""Turn one deterministic guard run into the content-addressed release report.

The release report used to be written from a vision model's per-page verdict.
The vision review is advisory now: the report the release PR carries is
generated from tools/guard_all.py's run, one entry per page, with the checks
that actually ran, their pass/fail states, and the sha256 of the committed
docs/<page>.html the run saw.

The report keeps the shape publish.load_gate_report already validates:
review_model, review_class "full", and pages with rounds/outcome/sha256. The
model field says "deterministic/guard-all" because that is what issued the
verdict, and every source page under site/pages/ must be present: a page the
run never covered cannot pass.

An incomplete run is refused. If tools/guard_content.py was missing, or a
guard failed to produce its JSON, the run is not a gate and no report is
written. A complete run with failing pages DOES write the report, with those
pages marked "fail", and exits non-zero: the artifact is the record, and it
must not hide a red page.

Usage:
  python3 tools/guard_all.py --json /tmp/guard-all.json
  python3 tools/gate_report_deterministic.py \
      --run /tmp/guard-all.json --date 2026-12-05-1 \
      --out gate-reports/2026-12-05-1.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import publish

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REVIEW_MODEL = "deterministic/guard-all"
REVIEW_CLASS = "full"


def source_pages():
    pages_dir = os.path.join(ROOT, "site", "pages")
    return sorted(name for name in os.listdir(pages_dir)
                  if name.endswith(".html"))


def normalize_status(value):
    value = str(value or "").strip().lower()
    if value in ("pass", "fail", "n/a"):
        return value
    return "fail"


def page_checks(entry):
    checks = {
        key: normalize_status(entry.get(key))
        for key in ("content", "layout", "accessibility", "baseline")
    }
    for key, value in (entry.get("checks") or {}).items():
        checks[key] = normalize_status(value)
    return checks


def build_report(run, date, source=None, hashes=None, scope_note=None):
    """The report dict, or SystemExit naming the pages the run never covered."""
    source = source if source is not None else source_pages()
    pages = run.get("pages")
    if not isinstance(pages, dict) or not pages:
        raise SystemExit(
            "the guard run carries no per-page results; refusing to write a "
            "release report from an empty run")
    covered = set(pages)
    missing = [page for page in source if page not in covered]
    if missing:
        raise SystemExit(
            "the guard run did not cover every source page, so it cannot "
            "issue a release report:\n  " + "\n  ".join(missing))
    tools = run.get("tools") or {}
    incomplete = [name for name, tool in tools.items()
                  if isinstance(tool, dict)
                  and tool.get("returncode") in ("missing", "exec-error",
                                                 "timeout")]
    if incomplete:
        raise SystemExit(
            "the guard run is incomplete: " + ", ".join(incomplete)
            + " did not run; no report is written")
    if run.get("ok") is False and not any(
            entry.get("status") != "pass" for entry in pages.values()):
        raise SystemExit(
            "the guard run reports ok=false but no page carries a failure; "
            "the run is inconsistent, refusing to guess")

    report_pages = {}
    for page in sorted(pages):
        entry = pages[page]
        checks = page_checks(entry)
        outcome = "pass" if (
            entry.get("status") == "pass"
            and all(value in ("pass", "n/a") for value in checks.values())
        ) else "fail"
        digest = (hashes or {}).get(page)
        if digest is None:
            digest = publish.page_sha256(page)
        report_pages[page] = {
            "rounds": 0,
            "outcome": outcome,
            "sha256": digest,
            "checks": checks,
        }

    failed = [page for page, entry in report_pages.items()
              if entry["outcome"] != "pass"]
    if scope_note is None:
        scope_note = (
            f"Deterministic gate run {run.get('generated_at', 'unknown')} "
            f"({run.get('duration_s', '?')}s): content/date/contact guard, "
            f"rendered layout and accessibility at five widths, and the "
            f"layout/pixel baseline. The vision review is advisory and does "
            f"not gate. {len(report_pages)} pages hashed; "
            + (f"{len(failed)} failed: {', '.join(failed)}."
               if failed else "every page passed.")
        )
    return {
        "date": date,
        "review_model": REVIEW_MODEL,
        "review_class": REVIEW_CLASS,
        "pages": report_pages,
        "scope_note": scope_note,
        "deterministic": {
            "run_generated_at": run.get("generated_at"),
            "run_duration_s": run.get("duration_s"),
            "tools": {
                name: {"ok": tool.get("ok"),
                       "returncode": tool.get("returncode"),
                       "duration_s": tool.get("duration_s")}
                for name, tool in tools.items()
            },
            "failed_pages": failed,
            "vision_review": "advisory; it is not the blocking gate",
        },
    }


def build_parser():
    parser = argparse.ArgumentParser(
        description="Write a content-addressed release report from one "
                    "deterministic guard run.")
    parser.add_argument("--run", required=True,
                        help="tools/guard_all.py --json output")
    parser.add_argument("--date", required=True,
                        help="report label, normally YYYY-MM-DD-<n>")
    parser.add_argument("--out", required=True,
                        help="report path, normally gate-reports/<date>.json")
    parser.add_argument("--scope-note", default=None,
                        help="override the generated scope note")
    parser.add_argument("--force", action="store_true",
                        help="overwrite an existing report")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if os.path.exists(args.out) and not args.force:
        raise SystemExit(
            f"{args.out}: already exists — gate reports are evidence; pass "
            "--force only to replace a report you wrote yourself")
    try:
        with open(args.run, encoding="utf-8") as fh:
            run = json.load(fh)
    except OSError as error:
        raise SystemExit(f"{args.run}: cannot read the guard run — {error}")
    except json.JSONDecodeError as error:
        raise SystemExit(f"{args.run}: not JSON — {error}")
    report = build_report(run, args.date, scope_note=args.scope_note)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
        fh.write("\n")
    passed = sum(1 for entry in report["pages"].values()
                 if entry["outcome"] == "pass")
    failed = len(report["pages"]) - passed
    print(f"wrote {args.out}: {passed}/{len(report['pages'])} pages pass"
          + (f", {failed} fail" if failed else ""))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
