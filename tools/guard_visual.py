#!/usr/bin/env python3
"""Deterministic rendered-layout and accessibility guard.

The vision review used to be the visual gate. A model's verdict cannot prove
the absence of a regression: it is non-deterministic, it cannot be replayed,
and it does not say which invariant failed. This tool renders every committed
page in docs/ through one pinned headless Chromium and asserts the invariants a
reviewer used to catch by eye.

Rendered at 412, 768, 1024, 1100 and 1440 CSS px, full page, against a local
server over docs/ (the five standing evidence widths). Per page and width:

- overflow: document.scrollingElement.scrollWidth <= innerWidth + 1.
- edges: no visible element extends past the viewport's right edge, and none
  sits at a negative left offset. Committed exceptions carry a reason each.
- masthead: the first h1's top is at or below the masthead's bottom, so fixed
  or sticky chrome never covers the page title.
- footer: no gap below the footer (a white band), and on a page shorter than
  the viewport the footer reaches the viewport bottom.
- targets: every visible interactive element has a 44x44 CSS px hit box.
  Inline prose links carry the WCAG 2.5.8 exception, declared with its reason
  in tools/guard_exceptions.json; every other exception is listed there too.
- paint: the seeded components that have failed before (hero card and photo,
  CTA buttons, cards, the ask panel, the alert strip, footer grid) exist, are
  visible at each width, and paint a non-zero area. Broken images fail too.
- grids: a CSS grid that declares columns fills whole rows. The occupied cell
  count (summing column spans, so a full-width first card counts as a full
  row) must be a multiple of the used column count, or the grid is listed as
  an intentional ragged row with a reason.
- accessibility: axe-core reports zero serious or critical violations,
  color-contrast included.

Fail loud, never quiet: a capture that never painted is an infrastructure
failure, not a pass, and it is raised with the measured text length and body
rect. A missing optional seed selector is not a failure by itself (pages carry
different components); a present seed that stops painting is.

Every rule is a pure function over the collector's JSON (tools/guard_collect.mjs)
so tests can drive the same rules with recorded facts, and the browser tests
render seeded bad pages to prove each rule bites. External requests are blocked
during capture, so the map pages render their committed shell rather than a
remote Leaflet/OSM widget; that makes a run independent of unpkg and OSM.

Usage:
  python3 tools/guard_visual.py
  python3 tools/guard_visual.py --json /tmp/guard-visual.json
  python3 tools/guard_visual.py --docs tests/fixtures/guard-visual --pages good.html
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "docs")
COLLECTOR = os.path.join(ROOT, "tools", "guard_collect.mjs")
EXCEPTIONS_PATH = os.path.join(ROOT, "tools", "guard_exceptions.json")
WIDTHS = (412, 768, 1024, 1100, 1440)
MIN_TARGET = 44
EPS = 1

# The components that have failed before. A page that carries one of these in
# its DOM must paint it at every width, unless tools/guard_exceptions.json
# names that seed, that width and the reason. A page that does not carry it is
# not judged on it.
SEEDS = (
    ".alert-strip",
    ".masthead",
    ".hero__card",
    ".hero__photo",
    ".hero__headline",
    ".btn--cta",
    ".card",
    ".callout--ask",
    ".ask-panel",
    ".ask-steps",
    ".ask-step",
    ".footer__grid",
    ".signup",
    ".action-band",
)
TYPE_SELECTORS = ("h1", "h2", "p", ".btn--cta")
EXCEPTION_CHECKS = ("target_size", "offscreen", "paint", "grid_ragged")

# The campaign head is one composition: its photograph, status, action row and
# divider must share the content column's outer edges. These selectors are
# measured on every guard run so a capped child cannot silently break the grid.
CAMPAIGN_HEAD_SELECTORS = (
    ".campaign-hero",
    ".campaign-status",
    ".campaign-status + .cta-row",
    ".campaign-asks",
)

CHECKS = ("overflow", "offscreen", "masthead", "footer", "targets", "paint", "grids", "alignment", "axe")
EMBED_CHECKS = ("overflow", "offscreen", "targets", "paint", "grids", "axe")


class GuardInfraError(RuntimeError):
    """The browser stack or the capture server failed: loudly, not a finding."""


@dataclass
class Finding:
    check: str
    page: str
    width: int
    message: str
    selector: str | None = None
    detail: dict = field(default_factory=dict)


# ---------------------------------------------------------------- exceptions

def load_exceptions(path=EXCEPTIONS_PATH):
    """Load and validate the committed exception list.

    Every entry names a CSS selector, a check bucket, an optional scope
    ("all" or "inline-text"), optional widths, and a non-empty reason. The
    list is committed with the guard so a new exception is a reviewable diff,
    never a quiet skip in code.
    """
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    if not isinstance(raw, dict):
        raise GuardInfraError(f"{path}: the exception list must be a JSON object")
    allowed = set(EXCEPTION_CHECKS)
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise GuardInfraError(
            f"{path}: unknown exception buckets {unknown}; known buckets are "
            f"{sorted(allowed)}")
    for bucket, entries in raw.items():
        if not isinstance(entries, list):
            raise GuardInfraError(f"{path}: {bucket} must be a list")
        for index, entry in enumerate(entries):
            where = f"{path}: {bucket}[{index}]"
            if not isinstance(entry, dict):
                raise GuardInfraError(f"{where}: each exception must be an object")
            if not str(entry.get("selector") or "").strip():
                raise GuardInfraError(f"{where}: missing selector")
            reason = str(entry.get("reason") or "").strip()
            if not reason:
                raise GuardInfraError(
                    f"{where}: missing reason — a committed exception without a "
                    "reason is an unexplained skip")
            scope = entry.get("scope", "all")
            if scope not in ("all", "inline-text"):
                raise GuardInfraError(
                    f"{where}: scope {scope!r} is not all or inline-text")
            widths = entry.get("widths")
            if widths is not None and not all(
                    isinstance(value, int) for value in widths):
                raise GuardInfraError(f"{where}: widths must be integers")
            pages = entry.get("pages")
            if pages is not None and (not isinstance(pages, list) or not all(
                    isinstance(value, str) for value in pages)):
                raise GuardInfraError(f"{where}: pages must be a list of page paths")
    return raw


def _exception_applies(entry, page, width, inline_text):
    if entry.get("pages") and page not in entry["pages"]:
        return False
    if entry.get("widths") and width not in entry["widths"]:
        return False
    scope = entry.get("scope", "all")
    if scope == "inline-text" and not inline_text:
        return False
    return True


def exception_reason(exceptions, bucket, item, page, width, inline_text=False):
    """The reason this item is excepted from `bucket`, or None.

    The collector attaches every exception selector an element matches. The
    reason, the page/width scope and the scope live in the committed list, so
    an element cannot except itself and a scope cannot leak between checks.
    """
    matched = set(item.get("exceptions") or [])
    if not matched:
        return None
    for entry in exceptions.get(bucket, []):
        if entry["selector"] in matched and _exception_applies(
                entry, page, width, inline_text):
            return entry["reason"]
    return None


# ------------------------------------------------------------------- checks

def check_overflow(capture):
    doc = capture["doc"]
    limit = doc["innerWidth"] + EPS
    if doc["scrollWidth"] > limit:
        return [Finding(
            "overflow", capture["page"], capture["width"],
            f"horizontal overflow: scrollWidth {doc['scrollWidth']} > "
            f"innerWidth {doc['innerWidth']} + {EPS}",
            detail={"scrollWidth": doc["scrollWidth"],
                    "innerWidth": doc["innerWidth"]})]
    return []


def check_offscreen(capture, exceptions):
    findings = []
    offenders = capture["offscreen"]
    shown = 0
    for item in offenders:
        if exception_reason(exceptions, "offscreen", item, capture["page"],
                                         capture["width"]):
            continue
        if shown >= 8:
            continue
        shown += 1
        edge = item["rect"]["right"] if item["side"] == "right" else item["rect"]["x"]
        findings.append(Finding(
            "offscreen", capture["page"], capture["width"],
            f"{item['tag']} extends past the viewport's {item['side']} edge "
            f"({edge:g}px, viewport {capture['doc']['innerWidth']}px)",
            selector=item["selector"],
            detail={"rect": item["rect"], "side": item["side"]}))
    hidden = sum(1 for item in offenders
                 if not exception_reason(exceptions, "offscreen", item,
                                         capture["page"], capture["width"]))
    if hidden > shown:
        findings.append(Finding(
            "offscreen", capture["page"], capture["width"],
            f"{hidden - shown} further element(s) extend past the viewport "
            f"edge; first {shown} named",
            detail={"offenders": hidden}))
    return findings


def check_masthead(capture):
    """The title is never covered by the masthead, and every page has one."""
    if capture.get("profile") == "embed":
        return []
    findings = []
    header = capture.get("header") or {}
    h1 = header.get("h1")
    if not header.get("rect"):
        findings.append(Finding(
            "masthead", capture["page"], capture["width"],
            "page has no masthead (header) — the shared shell is missing"))
    if not h1 or not h1.get("rect"):
        findings.append(Finding(
            "masthead", capture["page"], capture["width"],
            "page has no h1 — the page title is the masthead's offset target"))
        return findings
    rect = h1["rect"]
    if rect["w"] < 1 or rect["h"] < 1:
        findings.append(Finding(
            "masthead", capture["page"], capture["width"],
            "h1 has no painted area",
            selector=h1.get("selector"),
            detail={"rect": rect}))
    elif header.get("rect") and rect["y"] < header["rect"]["bottom"] - EPS:
        findings.append(Finding(
            "masthead", capture["page"], capture["width"],
            f"masthead covers the first heading: h1 top {rect['y']:g} is above "
            f"header bottom {header['rect']['bottom']:g}",
            selector=h1.get("selector"),
            detail={"h1": rect, "header": header["rect"]}))
    return findings


def check_footer(capture):
    if capture.get("profile") == "embed":
        return []
    footer = capture.get("footer")
    if not footer:
        return [Finding(
            "footer", capture["page"], capture["width"],
            "page has no footer — the shared shell is missing")]
    findings = []
    if footer["gapBelow"] > 1.5:
        findings.append(Finding(
            "footer", capture["page"], capture["width"],
            f"{footer['gapBelow']:g}px of page sits below the footer "
            f"(a white band under the shell)",
            detail={"footer": footer["rect"],
                    "scrollHeight": capture["doc"]["scrollHeight"]}))
    if footer["shortPage"] and not footer["reachesBottom"]:
        findings.append(Finding(
            "footer", capture["page"], capture["width"],
            f"short page does not close at the viewport bottom: footer bottom "
            f"{footer['rect']['bottom']:g} < innerHeight "
            f"{capture['doc']['innerHeight']}",
            detail={"footer": footer["rect"],
                    "innerHeight": capture["doc"]["innerHeight"]}))
    return findings


def check_targets(capture, exceptions):
    findings = []
    checked = 0
    for item in capture["interactive"]:
        inline = bool(item.get("inlineText"))
        if exception_reason(exceptions, "target_size", item, capture["page"],
                            capture["width"], inline_text=inline):
            continue
        checked += 1
        if item["tag"] == "label" and item.get("controlRect"):
            control = item["controlRect"]
            if control["w"] >= MIN_TARGET and control["h"] >= MIN_TARGET:
                continue
        rect = item["rect"]
        if rect["w"] < MIN_TARGET or rect["h"] < MIN_TARGET:
            findings.append(Finding(
                "targets", capture["page"], capture["width"],
                f"{item['tag']} hit box {rect['w']:g}x{rect['h']:g} is under "
                f"{MIN_TARGET}x{MIN_TARGET} CSS px",
                selector=item["selector"],
                detail={"rect": rect, "inline_text": inline}))
    return findings


def check_paint(capture, exceptions):
    findings = []
    for item in capture.get("zeroArea", []):
        if exception_reason(exceptions, "paint", item, capture["page"],
                                      capture["width"]):
            continue
        findings.append(Finding(
            "paint", capture["page"], capture["width"],
            f"{item['tag']} is visible but paints no area",
            selector=item["selector"],
            detail={"rect": item["rect"]}))
    for seed in capture.get("seeds", []):
        for element in seed["elements"]:
            reason = exception_reason(exceptions, "paint", element, capture["page"],
                                      capture["width"])
            if element["visible"]:
                rect = element["rect"]
                if rect["w"] < 1 or rect["h"] < 1:
                    findings.append(Finding(
                        "paint", capture["page"], capture["width"],
                        f"seed {seed['selector']} is visible but paints no "
                        f"area ({rect['w']:g}x{rect['h']:g})",
                        selector=element["selector"],
                        detail={"seed": seed["selector"], "rect": rect}))
            elif not reason:
                findings.append(Finding(
                    "paint", capture["page"], capture["width"],
                    f"seed {seed['selector']} is present but not visible "
                    f"(display:{element['display']}, "
                    f"visibility:{element['visibility']}, "
                    f"opacity:{element['opacity']}); a component that stopped "
                    f"painting is the defect this seed exists to catch",
                    selector=element["selector"],
                    detail={"seed": seed["selector"]}))
    for item in capture.get("brokenImages", []):
        findings.append(Finding(
            "paint", capture["page"], capture["width"],
            f"image has no decoded pixels (naturalWidth 0): {item['src']}",
            selector=item["selector"],
            detail={"src": item["src"]}))
    return findings


def check_grids(capture, exceptions):
    findings = []
    for grid in capture.get("grids", []):
        if grid["columns"] < 2 or grid.get("holes", 0) <= 0:
            continue
        if exception_reason(exceptions, "grid_ragged", grid, capture["page"],
                            capture["width"]):
            continue
        findings.append(Finding(
            "grids", capture["page"], capture["width"],
            f"grid declares {grid['columns']} columns x {grid['rows']} rows and "
            f"leaves {grid['holes']} of {grid['cells']} cells empty "
            f"(children {grid['children']}, column spans {grid['spans']})",
            selector=grid["selector"],
            detail={"columns": grid["columns"], "rows": grid["rows"],
                    "children": grid["children"], "spans": grid["spans"],
                    "cells": grid["cells"], "filled": grid["filled"],
                    "holes": grid["holes"], "rect": grid["rect"]}))
    return findings


def check_alignment(capture):
    """The tank-farms head shares one content column and the CTA house rule."""
    grouped = {}
    for item in capture.get("boxes", []):
        grouped.setdefault(item["selector"], []).append(item)
    if ".campaign-hero" not in grouped:
        return []
    findings = []
    reference = grouped[".campaign-hero"][0]["rect"]
    for selector in CAMPAIGN_HEAD_SELECTORS[1:]:
        items = grouped.get(selector) or []
        if not items:
            findings.append(Finding(
                "alignment", capture["page"], capture["width"],
                f"campaign head is missing its {selector} region",
                selector=selector))
            continue
        rect = items[0]["rect"]
        left_delta = rect["x"] - reference["x"]
        right_delta = rect["right"] - reference["right"]
        if abs(left_delta) > EPS or abs(right_delta) > EPS:
            findings.append(Finding(
                "alignment", capture["page"], capture["width"],
                f"{selector} leaves the campaign content column: "
                f"left {left_delta:+g}px, right {right_delta:+g}px "
                "relative to the hero",
                selector=selector,
                detail={"left_delta": left_delta, "right_delta": right_delta,
                        "reference": reference, "rect": rect}))
    cta = (grouped.get(".campaign-status + .cta-row") or [None])[0]
    if cta is not None and cta.get("justifyContent") != "center":
        findings.append(Finding(
            "alignment", capture["page"], capture["width"],
            "campaign button-only row does not use the site's centered "
            f"button rule (justify-content: {cta.get('justifyContent')!r})",
            selector=".campaign-status + .cta-row",
            detail={"justifyContent": cta.get("justifyContent")}))
    return findings


def check_axe(capture):
    findings = []
    axe = capture.get("axe") or {}
    for violation in axe.get("violations", []):
        first = (violation.get("nodes") or [{}])[0]
        target = first.get("target") or []
        target_text = target[0] if target else "document"
        findings.append(Finding(
            "axe", capture["page"], capture["width"],
            f"axe {violation['impact']} {violation['id']}: "
            f"{violation['help']} — {violation.get('nodeCount', 1)} node(s), "
            f"first at {target_text}",
            selector=str(target_text),
            detail={"id": violation["id"], "impact": violation["impact"],
                    "nodes": violation.get("nodes", [])}))
    return findings


def run_checks(capture, exceptions):
    findings = []
    findings += check_overflow(capture)
    findings += check_offscreen(capture, exceptions)
    findings += check_masthead(capture)
    findings += check_footer(capture)
    findings += check_targets(capture, exceptions)
    findings += check_paint(capture, exceptions)
    findings += check_grids(capture, exceptions)
    findings += check_alignment(capture)
    findings += check_axe(capture)
    return findings


# ------------------------------------------------------------------ capture

def discover_pages(docs_dir, explicit=None):
    """Every committed page in docs/, minus redirect stubs and non-pages.

    Redirect stubs navigate away on load (a capture would duplicate their
    target), so they are excluded and recorded at reporting time. The map
    pages are embeds: their own committed shell is checked, but the
    third-party Leaflet internals are out of scope for this repo's gate.
    """
    if explicit:
        return [{"path": page, "profile": "embed" if page.startswith("map/")
                 else "site"} for page in explicit]
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import build
        redirects = set(build.REDIRECTS)
    except Exception:  # the fixture tree has no build module on its path
        redirects = set()
    pages = []
    for dirpath, dirnames, filenames in os.walk(docs_dir):
        dirnames.sort()
        for filename in sorted(filenames):
            if not filename.endswith(".html"):
                continue
            rel = os.path.relpath(os.path.join(dirpath, filename), docs_dir)
            rel = rel.replace(os.sep, "/")
            if rel in redirects:
                continue
            pages.append({"path": rel,
                          "profile": "embed" if rel.startswith("map/")
                          else "site"})
    return sorted(pages, key=lambda item: item["path"])


class _QuietHandler(SimpleHTTPRequestHandler):
    # HTTP/1.1 keep-alive: the guard opens ~11k local requests in one run and
    # the HTTP/1.0 default (a fresh connection per file) is what dropped image
    # loads under four parallel pages. SimpleHTTPRequestHandler sends
    # Content-Length, so keep-alive is safe here.
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # the guard's own output is the log
        pass


class _GuardServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 256


@contextmanager
def serve_docs(docs_dir):
    """A local HTTP server over docs/, bound to a free loopback port."""
    handler = partial(_QuietHandler, directory=docs_dir)
    server = _GuardServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}/"
    try:
        deadline = time.time() + 10
        while True:
            try:
                with socket.create_connection(
                        ("127.0.0.1", server.server_address[1]), timeout=0.5):
                    break
            except OSError:
                if time.time() > deadline:
                    raise GuardInfraError(
                        f"capture server on {base} never accepted a connection")
                time.sleep(0.05)
        yield base
    finally:
        server.shutdown()
        server.server_close()


def node_binary():
    node = shutil.which("node")
    if not node:
        raise GuardInfraError(
            "node is not on PATH; the guard needs the pinned Playwright stack "
            "in package.json (node 20+). Install Node and run npm ci.")
    return node


def require_playwright(node):
    probe = subprocess.run(
        [node, "-e", "require.resolve('playwright')"],
        cwd=ROOT, capture_output=True, text=True)
    if probe.returncode != 0:
        raise GuardInfraError(
            "playwright is not installed in this checkout; run `npm ci` and "
            "`npx playwright install chromium` (package.json pins the stack).\n"
            + (probe.stderr or probe.stdout).strip())


def collect(docs_dir, pages, widths, *, shots=None, workers=4, settle_ms=150,
            timeout=900, exceptions=None, box_selectors=None,
            device_scale=1.0):
    """Render every page/width once and return the collector payload."""
    node = node_binary()
    require_playwright(node)
    exceptions = exceptions or load_exceptions()
    selector_list = sorted({
        entry["selector"]
        for bucket in EXCEPTION_CHECKS
        for entry in exceptions.get(bucket, [])
    })
    plan = {
        "base": None,
        "pages": pages,
        "widths": list(widths),
        "seeds": list(SEEDS),
        "typeSelectors": list(TYPE_SELECTORS),
        "exceptionSelectors": selector_list,
        "boxSelectors": list(CAMPAIGN_HEAD_SELECTORS if box_selectors is None
                             else box_selectors),
        "axe": True,
        "requireStylesheet": os.path.abspath(docs_dir) == os.path.abspath(DOCS),
        "deviceScaleFactor": device_scale,
        "settleMs": settle_ms,
        "viewportHeight": 900,
        "shots": shots or [],
    }
    with tempfile.TemporaryDirectory(prefix="psp-guard-") as tmp:
        plan_path = os.path.join(tmp, "plan.json")
        out_path = os.path.join(tmp, "measurements.json")
        with serve_docs(docs_dir) as base:
            plan["base"] = base
            with open(plan_path, "w", encoding="utf-8") as fh:
                json.dump(plan, fh)
            proc = subprocess.run(
                [node, COLLECTOR, "--plan", plan_path, "--out", out_path,
                 "--workers", str(workers)],
                cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        if not os.path.exists(out_path):
            raise GuardInfraError(
                "the browser collector produced no measurements: "
                f"exit {proc.returncode}\n{proc.stderr[-2000:]}")
        with open(out_path, encoding="utf-8") as fh:
            payload = json.load(fh)
    if proc.returncode not in (0, 2):
        raise GuardInfraError(
            f"the browser collector failed with exit {proc.returncode}:\n"
            f"{proc.stderr[-2000:]}")
    return payload


def normalize_pages(docs_dir, pages=None):
    """A page plan from strings, page dicts, or discovery."""
    if not pages:
        return discover_pages(docs_dir)
    if isinstance(pages[0], str):
        return discover_pages(docs_dir, explicit=list(pages))
    return list(pages)


def guard(docs_dir=DOCS, pages=None, widths=WIDTHS, *, workers=4,
          settle_ms=150, timeout=900, exceptions_path=EXCEPTIONS_PATH,
          shots=None):
    """Collect, check, and return the full report dict."""
    started = time.time()
    exceptions = load_exceptions(exceptions_path)
    plan_pages = normalize_pages(docs_dir, pages)
    payload = collect(docs_dir, plan_pages, widths, shots=shots,
                      workers=workers, settle_ms=settle_ms, timeout=timeout,
                      exceptions=exceptions)

    findings = []
    for error in payload.get("errors", []):
        findings.append(Finding(
            "capture", error["page"], error["width"],
            f"capture failed: {error['error']}",
            detail={"error": error["error"]}))
    for capture in payload.get("captures", []):
        findings += run_checks(capture, exceptions)

    by_page = {}
    for page in plan_pages:
        wanted = EMBED_CHECKS if page["profile"] == "embed" else CHECKS
        by_page[page["path"]] = {
            "profile": page["profile"],
            "checks": {name: "pass" for name in wanted},
            "findings": 0,
        }
    for name, entry in by_page.items():
        if entry["profile"] == "embed":
            for check in ("masthead", "footer"):
                entry["checks"][check] = "n/a"
    for finding in findings:
        entry = by_page.setdefault(finding.page, {
            "profile": "site", "checks": {}, "findings": 0})
        entry["findings"] += 1
        entry["checks"][finding.check] = "fail"
        entry.setdefault("status", "fail")
    for page, entry in by_page.items():
        if "status" not in entry:
            entry["status"] = "fail" if entry["findings"] else "pass"

    report = {
        "tool": "guard_visual",
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(
            timespec="seconds"),
        "docs": os.path.relpath(docs_dir, ROOT)
        if os.path.abspath(docs_dir).startswith(ROOT) else docs_dir,
        "widths": list(widths),
        "pages": plan_pages,
        "captures": len(payload.get("captures", [])),
        "duration_s": round(time.time() - started, 2),
        "checks": list(CHECKS),
        "findings": [asdict(finding) for finding in findings],
        "by_page": by_page,
        "ok": not findings,
    }
    return report


def print_report(report):
    print(f"guard_visual: {report['captures']} captures, "
          f"{len(report['pages'])} pages x {len(report['widths'])} widths, "
          f"{report['duration_s']}s")
    for finding in report["findings"]:
        location = f"{finding['page']}@{finding['width']}"
        selector = f" [{finding['selector']}]" if finding["selector"] else ""
        print(f"FAIL {location} {finding['check']}: {finding['message']}{selector}")
    failed = sum(1 for page in report["by_page"].values()
                 if page["status"] != "pass")
    if report["ok"]:
        print(f"guard_visual: PASS — {len(report['pages'])} pages, "
              f"{len(report['findings'])} findings")
    else:
        print(f"guard_visual: FAIL — {failed} page(s), "
              f"{len(report['findings'])} finding(s)")


def build_parser():
    parser = argparse.ArgumentParser(
        description="Deterministic rendered-layout and accessibility guard.")
    parser.add_argument("--docs", default=DOCS,
                        help="the tree to serve and render (default: docs/)")
    parser.add_argument("--pages", default=None,
                        help="comma-separated page paths, relative to --docs "
                             "(default: every real page discovered in docs/)")
    parser.add_argument("--widths", default=None,
                        help="comma-separated CSS widths (default: "
                             "412,768,1024,1100,1440)")
    parser.add_argument("--workers", type=int, default=4,
                        help="parallel browser pages (default: 4)")
    parser.add_argument("--settle-ms", type=int, default=150,
                        help="settle pause after load (default: 150)")
    parser.add_argument("--timeout", type=int, default=900,
                        help="collector timeout in seconds (default: 900)")
    parser.add_argument("--exceptions", default=EXCEPTIONS_PATH,
                        help="committed exception list")
    parser.add_argument("--json", default=None,
                        help="write the full report JSON here")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    pages = [page.strip() for page in args.pages.split(",")] if args.pages else None
    widths = tuple(int(value) for value in args.widths.split(",")) \
        if args.widths else WIDTHS
    try:
        report = guard(args.docs, pages=pages, widths=widths,
                       workers=args.workers, settle_ms=args.settle_ms,
                       timeout=args.timeout, exceptions_path=args.exceptions)
    except GuardInfraError as error:
        print(f"guard_visual: INFRASTRUCTURE FAILURE — {error}", file=sys.stderr)
        return 2
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
            fh.write("\n")
    print_report(report)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
