#!/usr/bin/env python3
"""Before/after captures for the arms-length public-figure copy leg.

Usage:
  capture.py <docs_dir> <outdir> <label>

Captures full pages for tank-farms.html and past-work.html at the five
standing evidence widths, plus section clips around the changed copy.
"""
import hashlib
import http.server
import json
import os
import socketserver
import sys
import threading

from playwright.sync_api import sync_playwright

WIDTHS = (412, 768, 1024, 1100, 1440)
VIEWPORT_HEIGHT = 900


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, directory, **kwargs):
        super().__init__(*args, directory=directory, **kwargs)

    def log_message(self, *args):
        pass


def serve(docs):
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(
        ("127.0.0.1", 0), lambda *a, **k: Handler(*a, directory=docs, **k))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{httpd.server_address[1]}"


def heading_top(page, needle):
    return page.evaluate(
        """(needle) => {
          const h = [...document.querySelectorAll('h2')]
            .find((el) => el.textContent.includes(needle));
          if (!h) throw new Error('heading not found: ' + needle);
          return h.getBoundingClientRect().top + window.scrollY;
        }""", needle)


def capture_page(browser, base, outdir, label, name):
    rows = []
    page = browser.new_page(viewport={"width": 412, "height": VIEWPORT_HEIGHT})
    page.goto(f"{base}/{name}", wait_until="networkidle")
    page.evaluate("document.fonts.ready")
    page.close()
    for width in WIDTHS:
        page = browser.new_page(viewport={"width": width, "height": VIEWPORT_HEIGHT})
        page.goto(f"{base}/{name}", wait_until="networkidle")
        page.evaluate("document.fonts.ready")
        path = os.path.join(outdir, f"{label}-{name.removesuffix('.html')}-{width}.png")
        page.screenshot(path=path, full_page=True)
        rows.append({
            "file": os.path.basename(path),
            "width": width,
            "bytes": os.path.getsize(path),
            "sha256": hashlib.sha256(open(path, "rb").read()).hexdigest(),
        })
        page.close()
    return rows


def capture_clip(browser, base, outdir, label, name, tag, start_text, end_text):
    rows = []
    for width in WIDTHS:
        page = browser.new_page(viewport={"width": width, "height": VIEWPORT_HEIGHT})
        page.goto(f"{base}/{name}", wait_until="networkidle")
        page.evaluate("document.fonts.ready")
        top = heading_top(page, start_text)
        bottom = heading_top(page, end_text)
        path = os.path.join(outdir, f"{label}-{tag}-{width}.png")
        page.screenshot(
            path=path,
            full_page=True,
            clip={"x": 0, "y": max(0, top - 16), "width": width,
                  "height": bottom - top + 8},
        )
        rows.append({
            "file": os.path.basename(path),
            "width": width,
            "bytes": os.path.getsize(path),
            "sha256": hashlib.sha256(open(path, "rb").read()).hexdigest(),
        })
        page.close()
    return rows


def main():
    docs = os.path.abspath(sys.argv[1])
    outdir = os.path.abspath(sys.argv[2])
    label = sys.argv[3]
    os.makedirs(outdir, exist_ok=True)
    base = serve(docs)
    result = {"label": label, "docs": docs, "captures": [], "clips": []}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name in ("tank-farms.html", "past-work.html"):
            result["captures"].extend(capture_page(browser, base, outdir, label, name))
        result["clips"].extend(capture_clip(
            browser, base, outdir, label, "tank-farms.html", "ld163",
            "2021", "Rulemaking"))
        result["clips"].extend(capture_clip(
            browser, base, outdir, label, "tank-farms.html", "ld71",
            "Great news", "PSP will keep working"))
        result["clips"].extend(capture_clip(
            browser, base, outdir, label, "past-work.html", "comp-plan",
            "The Comprehensive Plan for South Portland", "Local concern arose"))
        browser.close()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    sys.exit(main())
