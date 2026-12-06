#!/usr/bin/env python3
"""Daily guard on timed alert banners — non-blocking by contract.

Operator instruction to the website lane (2026-12-05, verbatim): "timed alert
banners should be removed after their time has passed. Also warrants a daily
automation."

tools/build.py renders the alert strip only inside its window and the shipped
script removes an expired strip in the browser. Neither covers one case: Pages
serves the COMMITTED docs/ bytes, so a tree built while a banner was live keeps
serving that banner until someone rebuilds it, and a reader with JavaScript off
never sees the runtime sunset at all. This tool reads that committed tree, the
bytes Pages actually serves, and says what is still there.

Zero network, stdlib only, modeled on tools/staging_audit.py's digest pattern:

1. Walk the committed docs/ tree (every .html, subdirectories included).
2. For each page, find the alert-strip elements. Findings:
   - a banner whose data-ends is before today (expired and still served),
   - a banner with no readable data-ends (unwindowed: it cannot sunset),
   - more than one banner on a page.
3. One digest issue per run on the site repo, labeled banner-sunset.
4. A CLEAN run (zero findings) closes its own digest and every other still-open
   banner-sunset digest, each with a one-line comment naming the clean run
   (operator directive, 2026-11-27: "on github repos, clean audits and runs
   should be auto-closed as issues").

Non-blocking contract (the audit's, unchanged): a banner-shaped problem is a
FINDING and the run still exits 0, so the guard never blocks a deploy through
its own exit code. It exits non-zero ONLY when the environment is broken (the
docs tree is missing or unreadable, gh fails): those fail loud.

Usage:
  python3 tools/banner_sunset.py                        # audit docs/, file the digest
  python3 tools/banner_sunset.py --skip-issue           # audit and print only
  python3 tools/banner_sunset.py --today 2026-12-05 --skip-issue
"""
import argparse
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from staging_audit import (AuditInfraError, Finding, close_clean_digests,
                           create_issue, decide_exit, delta, ensure_labels,
                           extract_previous_findings, issue_number_from_url,
                           last_digest_issue)

SITE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DOCS = os.path.join(SITE_ROOT, "docs")
DEFAULT_REPO = "Protect-South-Portland/protect-south-portland-site"

LABEL = "banner-sunset"
BANNER_LABELS = (
    (LABEL, "b5310e", "Automated timed-banner sunset digest (one per run)"),
)

# The strip's root element in the served bytes. The class match is bounded so
# the inner <p class="alert-strip__text"> is not counted as a second banner,
# and only real tags are read: the strip's own script mentions the id in code.
ALERT_TAG_RE = re.compile(
    r"<[a-z][^>]*\bclass=\"[^\"]*(?<![\w-])alert-strip(?![\w-])[^\"]*\"[^>]*>",
    re.I)
DATA_ENDS_RE = re.compile(r"\bdata-ends=\"(?P<ends>[^\"]*)\"", re.I)


def served_pages(docs_root):
    """Every .html file in the served tree, relative and sorted. The walk is
    recursive on purpose: a banner inside the map subtree or on a redirect
    stub is still a banner Pages serves."""
    if not os.path.isdir(docs_root):
        raise AuditInfraError(
            f"the served tree {docs_root!r} does not exist — nothing to read, "
            "so no clean bill can be filed")
    pages = []
    for base, _dirs, files in os.walk(docs_root):
        for name in files:
            if name.endswith(".html"):
                pages.append(os.path.relpath(os.path.join(base, name), docs_root))
    return sorted(pages)


def _days_past(ends, today):
    return (today - ends).days


def audit_page(page, markup, today):
    """Findings for one page's served markup, in a stable order."""
    tags = ALERT_TAG_RE.findall(markup)
    if not tags:
        return []
    findings = []
    if len(tags) > 1:
        findings.append(Finding(
            f"banner-multiple:{page}",
            f"{len(tags)} alert-strip elements on one page — a page carries "
            f"at most one",
            f"{len(tags)} banners"))
    for index, tag in enumerate(tags, start=1):
        suffix = "" if len(tags) == 1 else f"#{index}"
        match = DATA_ENDS_RE.search(tag)
        if not match:
            findings.append(Finding(
                f"banner-undated:{page}{suffix}",
                "banner without data-ends — it cannot sunset, so it would "
                "ship forever",
                "no data-ends"))
            continue
        raw = match.group("ends").strip()
        try:
            ends = datetime.date.fromisoformat(raw)
        except ValueError:
            findings.append(Finding(
                f"banner-undated:{page}{suffix}",
                f"banner with unreadable data-ends {raw!r} — the runtime "
                "compare cannot sunset it",
                f"data-ends {raw!r}"))
            continue
        if ends < today:
            findings.append(Finding(
                f"banner-expired:{page}{suffix}",
                f"expired banner still served: data-ends {ends} is before "
                f"today ({today}), {_days_past(ends, today)} days past",
                f"data-ends {ends}"))
    return findings


def audit_tree(docs_root, today):
    """Every finding in the served tree for `today`, ordered by page."""
    findings = []
    for page in served_pages(docs_root):
        try:
            with open(os.path.join(docs_root, page), encoding="utf-8",
                      errors="replace") as handle:
                markup = handle.read()
        except OSError as exc:
            raise AuditInfraError(f"cannot read {page}: {exc}") from exc
        findings.extend(audit_page(page, markup, today))
    return findings


def _page_of(finding):
    return finding.id.split(":", 1)[1].split("#", 1)[0]


def build_digest_body(stamp, docs_root, pages_read, findings, delta_info,
                      today=None):
    """The digest markdown, ending with the machine block the next run reads
    its delta from — the audit digest's contract."""
    lines = [f"# Banner sunset — {stamp}", "",
             f"Read: `{docs_root}` (the committed bytes Pages serves; no "
             f"network).", f"Pages read: {pages_read}" +
             (f". Today: {today}." if today else "."), ""]
    if findings:
        lines.append(f"**Verdict: {len(findings)} finding(s)** (non-blocking: "
                     "exit 0. This tool exits non-zero only on infrastructure "
                     "errors.)")
        lines += ["", "## Findings", "",
                  "| Page | Banner | Problem |", "|---|---|---|"]
        for found in findings:
            lines.append(f"| {_page_of(found)} | {found.detail} | "
                         f"{found.title} |")
        lines.append("")
        lines.append("An expired banner leaves the served tree on the next "
                     "rebuild: `python3 tools/build.py`, then commit `docs/`.")
        lines.append("")
    else:
        lines.append("**Verdict: clean run — no findings.** Every banner in "
                     "the served tree is inside its window.")
        lines.append("")
    lines.append("## Delta vs previous digest")
    if delta_info is None:
        lines.append("First run — no previous digest to compare against.")
    else:
        for key in ("added", "resolved", "persisting"):
            lines.append(f"- {key.capitalize()}: " +
                         (", ".join('`%s`' % i for i in delta_info[key])
                          or "none"))
    lines += ["", "<!-- machine block: the next run reads its delta from this -->",
              "```json"]
    machine = {
        "version": 1,
        "date": stamp,
        "today": today.isoformat() if today else None,
        "docs": docs_root,
        "pages_read": pages_read,
        "findings": [found.as_machine() for found in findings],
    }
    lines.append(json.dumps(machine, sort_keys=True))
    lines.append("```")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Daily timed-banner guard over the served tree "
                    "(findings exit 0; only a broken environment exits 1).")
    parser.add_argument("--docs", default=DEFAULT_DOCS,
                        help="served tree to read (default: docs/)")
    parser.add_argument("--repo", default=DEFAULT_REPO,
                        help="owner/name of the repo that receives the digest issue")
    parser.add_argument("--today", default=None, metavar="YYYY-MM-DD",
                        help="date to compare data-ends against "
                             "(default: the real date)")
    parser.add_argument("--skip-issue", action="store_true",
                        help="audit and print, but do not file the digest issue")
    args = parser.parse_args(argv)
    if args.today is None:
        today = datetime.date.today()
    else:
        try:
            today = datetime.date.fromisoformat(args.today)
        except ValueError:
            parser.error(f"--today expects YYYY-MM-DD, got {args.today!r}")
    now = datetime.datetime.now(datetime.timezone.utc)
    stamp = now.strftime("%Y-%m-%d %H:%M UTC")
    if args.today is not None:
        # A pinned run names the date it audited, not the wall-clock date,
        # so the digest and its close comments agree (the suite's clean-run
        # test pins --today and broke when UTC crossed midnight).
        stamp = f"{today.isoformat()} {now.strftime('%H:%M')} UTC"

    try:
        pages = served_pages(args.docs)
        findings = audit_tree(args.docs, today)
    except AuditInfraError as exc:
        print(f"INFRASTRUCTURE FAILURE — {exc}", file=sys.stderr)
        print("Findings are non-blocking by contract; a broken environment is "
              "not a finding. Exiting 1 so the failure is loud.", file=sys.stderr)
        return 1

    previous_body = None
    if not args.skip_issue:
        previous = last_digest_issue(args.repo, label=LABEL)
        previous_body = (previous or {}).get("body")
    previous_map = None
    if previous_body:
        previous_map, _ = extract_previous_findings(previous_body)
    body = build_digest_body(stamp, args.docs, len(pages), findings,
                             delta(previous_map, findings), today)

    if not args.skip_issue:
        ensure_labels(args.repo, BANNER_LABELS)
        issue_url = create_issue(args.repo, f"Banner sunset {stamp}", body,
                                 labels=(LABEL,))
        print(f"digest issue: {issue_url}")
        if not findings:
            try:
                closed = close_clean_digests(
                    args.repo, LABEL, issue_number_from_url(issue_url), stamp,
                    tool="banner sunset")
            except AuditInfraError as exc:
                print(f"INFRASTRUCTURE FAILURE — the digest was filed but "
                      f"closing the digest issues failed — {exc}",
                      file=sys.stderr)
                print("The close step fails loud so the digest stream is "
                      "never silently left open.", file=sys.stderr)
                return 1
            print("clean run: closed digest issue(s) "
                  + ", ".join(f"#{n}" for n in closed))

    verdict = "CLEAN" if not findings else f"{len(findings)} FINDING(S) (non-blocking)"
    print(f"banner sunset {stamp} — {args.docs}: {verdict}")
    print(f"banner sunset: {len(pages)} pages read, {len(findings)} findings")
    for found in findings:
        print(f"  - {found.id}: {found.title}")
    return decide_exit(findings, infra=False)


if __name__ == "__main__":
    sys.exit(main())
