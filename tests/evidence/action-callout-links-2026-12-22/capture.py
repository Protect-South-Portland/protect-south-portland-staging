#!/usr/bin/env python3
"""Capture the homepage action callout at the five standing evidence widths.

Usage: /Users/cristos/.local/share/uv/tools/playwright/bin/python capture.py <docs_dir> <label>
Writes <label>-<width>.png and manifest-<label>.json beside this script.
"""
import hashlib
import http.server
import json
import os
import socketserver
import sys
import threading

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
WIDTHS = (412, 768, 1024, 1100, 1440)
VIEWPORT_HEIGHT = 900


def main():
    docs = os.path.abspath(sys.argv[1])
    label = sys.argv[2]
    socketserver.TCPServer.allow_reuse_address = True

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=docs, **kwargs)

        def log_message(self, *args):
            pass

    httpd = socketserver.TCPServer(("127.0.0.1", 0), Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}/index.html"
    captures = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width in WIDTHS:
            page = browser.new_page(viewport={"width": width, "height": VIEWPORT_HEIGHT})
            page.goto(url, wait_until="networkidle")
            page.evaluate("document.fonts.ready")
            page.wait_for_timeout(200)
            callout = page.locator("#tank-farms .callout")
            box = callout.bounding_box()
            clip = {
                "x": 0,
                "y": max(0, box["y"] + page.evaluate("window.scrollY") - 12),
                "width": width,
                "height": box["height"] + 24,
            }
            name = f"{label}-{width}.png"
            out = os.path.join(HERE, name)
            page.screenshot(path=out, clip=clip, full_page=True)
            captures.append({
                "label": label,
                "width": width,
                "file": name,
                "clip": clip,
                "horizontal_overflow_px": page.evaluate(
                    "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"),
                "sha256": hashlib.sha256(open(out, "rb").read()).hexdigest(),
            })
            page.close()
        browser.close()
    httpd.shutdown()
    with open(os.path.join(HERE, f"manifest-{label}.json"), "w", encoding="utf-8") as fh:
        json.dump({"docs": docs, "url": url, "captures": captures}, fh, indent=2)
        fh.write("\n")
    print(json.dumps(captures, indent=2))


if __name__ == "__main__":
    main()
