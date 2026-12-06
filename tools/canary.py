#!/usr/bin/env python3
"""Production canary: fetch the live site and check what a reviewer would.

Every HTML page in the committed docs/ tree is fetched from production. Each
page must answer HTTP 200, carry the committed <title>, and pass the
retired-phrase and dated-claim rules. A failure alerts the operator through
ntfy, because a bad deploy is exactly the moment no reviewer is watching.

The canary is read-only and stdlib only. Run with --dry-run to fetch and
report without sending a notification.

ntfy contract (global convention): POST JSON to the base URL with the topic
in the body. A missing NTFY_TOPIC is a loud config error, not a silent pass,
and a failed send exits non-zero.
"""
import argparse
import datetime
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

import guard_content

PRODUCTION_BASE = "https://protectsouthportland.org"
USER_AGENT = "PSP-production-canary/1.0 (+https://protectsouthportland.org)"
TITLE_RE = re.compile(r"<title>(?P<title>.*?)</title>", re.IGNORECASE | re.DOTALL)
CANARY_RULESETS = ("retired_phrases", "dated_claims")


def page_title(body):
    """The page's title text, or None when the page carries no <title>."""
    match = TITLE_RE.search(body)
    if match is None:
        return None
    return " ".join(html.unescape(match.group("title")).split())


def expected_pages(tree_dir):
    """(relative path, committed title) for every page in the built tree."""
    pages = []
    for path, text in guard_content.iter_pages(tree_dir):
        title = page_title(text)
        if title is None:
            raise guard_content.ConfigError(f"{path}: no <title> to expect")
        pages.append((path, title))
    return pages


def evaluate_page(path, body, status, expected_title, rules, today, error=None):
    """Findings for one fetched page, without touching the network."""
    if error is not None:
        return [guard_content.Finding(
            path, "fetch", "fetch", path,
            f"could not fetch the live page: {error}")]
    if status != 200:
        return [guard_content.Finding(
            path, "http", "status", str(status),
            f"expected HTTP 200, got {status}")]
    findings = []
    actual_title = page_title(body)
    if actual_title is None:
        findings.append(guard_content.Finding(
            path, "title", "title", "(missing)",
            f"expected the committed title {json.dumps(expected_title)}"))
    elif actual_title != expected_title:
        findings.append(guard_content.Finding(
            path, "title", "title", actual_title,
            f"expected the committed title {json.dumps(expected_title)}"))
    findings.extend(guard_content.check_text(
        body, path, rules, today, rulesets=CANARY_RULESETS))
    return findings


def fetch(url, timeout):
    """(status, body) or (None, error text). Redirects are followed."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", None) or exc
        return None, str(reason)


def build_payload(findings, base_url, today):
    """The ntfy JSON body. The topic is added by send_ntfy, not the caller."""
    lines = [f"{len(findings)} finding(s) on {today.isoformat()} at {base_url}."]
    for found in findings[:10]:
        lines.append(str(found))
    if len(findings) > 10:
        lines.append(f"{len(findings) - 10} more finding(s) in the workflow log.")
    return {
        "title": "PSP production canary failed",
        "message": "\n".join(lines),
        "priority": 4,
        "tags": ["rotating_light"],
    }


def check_server(server):
    """Refuse a topic URL: ntfy parses JSON only at the base URL."""
    parts = urllib.parse.urlsplit(server)
    if not parts.scheme or not parts.netloc:
        raise guard_content.ConfigError(
            f"NTFY_SERVER is not an http(s) base URL: {server!r}")
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise guard_content.ConfigError(
            "NTFY_SERVER must be the base URL, with the topic in the JSON "
            f"body, got {server!r}")
    return server.rstrip("/")


def send_ntfy(topic, payload, server, token=None, timeout=30):
    """POST the payload to the ntfy base URL. Any failure is a ConfigError."""
    url = check_server(server)
    body = dict(payload, topic=topic)
    data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"})
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if not 200 <= response.status < 300:
                raise guard_content.ConfigError(
                    f"ntfy refused the alert: HTTP {response.status}")
    except urllib.error.HTTPError as exc:
        raise guard_content.ConfigError(
            f"ntfy refused the alert: HTTP {exc.code} {exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", None) or exc
        raise guard_content.ConfigError(
            f"ntfy alert failed: {reason}") from exc


def _parse_today(parser, value):
    if value is None:
        return datetime.date.today()
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        parser.error(f"--today expects YYYY-MM-DD, got {value!r}")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Fetch production and check every committed page for a "
                    "200, its committed title, retired copy, and expired claims.")
    parser.add_argument("--base-url", default=PRODUCTION_BASE,
                        help=f"production origin (default: {PRODUCTION_BASE})")
    parser.add_argument("--tree", default=guard_content.DEFAULT_TREE,
                        help="committed built tree to read titles from "
                             "(default: docs/)")
    parser.add_argument("--data", default=guard_content.DEFAULT_DATA,
                        help="rule data directory (default: tools/guard_data/)")
    parser.add_argument("--today", default=None, metavar="YYYY-MM-DD",
                        help="date used for expiry checks (default: today)")
    parser.add_argument("--page", action="append", default=None,
                        metavar="PAGE",
                        help="check only this tree-relative page (repeatable)")
    parser.add_argument("--timeout", type=float, default=20.0,
                        help="per-request timeout in seconds (default: 20)")
    parser.add_argument("--dry-run", action="store_true",
                        help="fetch and report, but never send a notification")
    args = parser.parse_args(argv)
    today = _parse_today(parser, args.today)
    base_url = args.base_url.rstrip("/")

    try:
        rules = guard_content.load_rules(args.data)
        pages = expected_pages(args.tree)
        if args.page:
            wanted = set(args.page)
            known = {path for path, _ in pages}
            missing = sorted(wanted - known)
            if missing:
                raise guard_content.ConfigError(
                    "--page names pages not in the tree: " + ", ".join(missing))
            pages = [page for page in pages if page[0] in wanted]
        if not args.dry_run and not os.environ.get("NTFY_TOPIC", "").strip():
            raise guard_content.ConfigError(
                "NTFY_TOPIC is not set, so a failure could not alert anyone. "
                "Set the repository secret or use --dry-run.")
    except guard_content.ConfigError as exc:
        print(f"canary: config error: {exc}", file=sys.stderr)
        return 2

    findings = []
    for path, title in pages:
        url = f"{base_url}/{urllib.parse.quote(path, safe='/')}"
        status, body = fetch(url, args.timeout)
        if status is None:
            findings.extend(evaluate_page(
                path, "", None, title, rules, today, error=body))
        else:
            findings.extend(evaluate_page(
                path, body, status, title, rules, today))

    print(f"canary: {len(pages)} page(s) from {base_url} at {today.isoformat()}")
    for found in findings:
        print(f"  {found}")

    if not findings:
        print("canary: clean")
        return 0

    payload = build_payload(findings, base_url, today)
    server = os.environ.get("NTFY_SERVER", "https://ntfy.sh")
    if args.dry_run:
        try:
            server = check_server(server)
        except guard_content.ConfigError as exc:
            print(f"canary: config error: {exc}", file=sys.stderr)
            return 2
        print("canary: dry run, no notification sent. Would POST this JSON to "
              f"{server}:")
        print(json.dumps(dict(payload, topic=os.environ.get(
            "NTFY_TOPIC", "<NTFY_TOPIC>")), indent=2))
        return 1

    try:
        send_ntfy(os.environ["NTFY_TOPIC"].strip(), payload, server,
                  os.environ.get("NTFY_TOKEN"))
    except guard_content.ConfigError as exc:
        print(f"canary: config error: {exc}", file=sys.stderr)
        return 2
    print("canary: alert sent")
    return 1


if __name__ == "__main__":
    sys.exit(main())
