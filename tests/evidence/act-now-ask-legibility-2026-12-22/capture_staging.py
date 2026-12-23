#!/usr/bin/env python3
"""Capture the Act now ask box and shared event widgets at evidence widths.

Reads the staging passphrase from the workspace .env (never printed), sets the
psp_staging cookie, and screenshots act-now.html plus the shared homepage
compact next-up card and calendar page list so the leg proves those scopes did
not move. Usage: capture_staging.py <outdir> <base-url> <label>
"""
import hashlib
import json
import os
import sys

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
WORKSPACE_ENV = os.path.abspath(os.path.join(ROOT, "..", "..", "..", ".env"))
WIDTHS = [1440, 1280, 1024, 768, 412, 360]
# Element screenshots over a tall ask box would otherwise stitch under the
# sticky masthead and staging bar; make the capture-only chrome static.
UNSTICK_CSS = ".masthead, .staging-bar, .alert-strip { position: static !important; }"


def passphrase():
    value = os.environ.get("PSP_STAGING_PASSPHRASE", "").strip()
    if value:
        return value
    if os.path.exists(WORKSPACE_ENV):
        for line in open(WORKSPACE_ENV, encoding="utf-8"):
            if line.strip().startswith("PSP_STAGING_PASSPHRASE="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("PSP_STAGING_PASSPHRASE missing")


def main():
    outdir = sys.argv[1]
    base = sys.argv[2].rstrip("/") + "/"
    label = sys.argv[3] if len(sys.argv) > 3 else "before"
    os.makedirs(outdir, exist_ok=True)
    digest = hashlib.sha256(passphrase().encode()).hexdigest()
    manifest = {"base": base, "label": label, "widths": WIDTHS, "shots": []}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width in WIDTHS:
            ctx = browser.new_context(viewport={"width": width, "height": 900})
            ctx.add_cookies([{
                "name": "psp_staging", "value": digest,
                "domain": "staging.protectsouthportland.org", "path": "/",
            }])
            page = ctx.new_page()
            page.goto(base + "act-now.html", wait_until="networkidle")
            page.evaluate("() => document.fonts.ready")
            page.wait_for_timeout(250)
            full = os.path.join(
                outdir, f"{label}-act-now-{width}.png")
            page.screenshot(path=full, full_page=True)
            box = os.path.join(outdir, f"{label}-ask-box-{width}.png")
            page.add_style_tag(content=UNSTICK_CSS)
            page.locator(".callout--ask").screenshot(path=box)
            metrics = page.evaluate("""() => {
                const q = s => document.querySelector(s);
                const box = q('.callout--ask');
                const next = q('.next-up');
                const ev = q('.next-up__event:not([hidden])');
                const r = el => el ? el.getBoundingClientRect() : null;
                return {
                    viewport: window.innerWidth,
                    askWidth: box ? r(box).width : null,
                    nextWidth: next ? r(next).width : null,
                    eventId: ev ? ev.getAttribute('data-event-id') : null,
                    linksInNextUp: next ? next.querySelectorAll('a').length : 0,
                    overflowX: document.documentElement.scrollWidth > window.innerWidth,
                };
            }""")
            page.goto(base + "index.html", wait_until="networkidle")
            page.evaluate("() => document.fonts.ready")
            page.add_style_tag(content=UNSTICK_CSS)
            compact = page.locator(".next-up--compact").first
            compact_path = os.path.join(
                outdir, f"{label}-next-up-compact-{width}.png")
            compact.screenshot(path=compact_path)
            page.goto(base + "calendar.html", wait_until="networkidle")
            page.evaluate("() => document.fonts.ready")
            page.add_style_tag(content=UNSTICK_CSS)
            cal_path = os.path.join(
                outdir, f"{label}-calendar-list-{width}.png")
            page.locator(".calendar-list").screenshot(path=cal_path)
            manifest["shots"].append({
                "width": width, "full": full, "box": box,
                "compact": compact_path, "calendar": cal_path,
                "metrics": metrics,
            })
            ctx.close()
        browser.close()
    with open(os.path.join(outdir, "manifest.json"), "w") as fh:
        json.dump(manifest, fh, indent=2)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
