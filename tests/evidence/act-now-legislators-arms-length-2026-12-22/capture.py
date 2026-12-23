#!/usr/bin/env python3
"""Act now evidence for a copy change: orphan measurement and page captures.

Usage:
  act_now_evidence.py measure <docs_dir>            # last-line word counts at 412 and 1440
  act_now_evidence.py capture <docs_dir> <outdir> <label>   # full-page PNGs at the evidence widths

Method for `measure` (the one tests/evidence/act-now-orphan-words-*/orphan-measure.json
records): headless Chromium over http, document.fonts.ready awaited, per-word Range
rects grouped by line-top, for every .callout--ask .ask-step .lede paragraph.
"""
import hashlib
import http.server
import json
import os
import socketserver
import sys
import threading

from playwright.sync_api import sync_playwright

PAGE = "act-now.html"
MEASURE_WIDTHS = (412, 1440)
CAPTURE_WIDTHS = (412, 768, 1024, 1100, 1440)
VIEWPORT_HEIGHT = 900

MEASURE_JS = """
() => {
  const paras = [...document.querySelectorAll('.callout--ask .ask-step .lede')];
  return paras.map((p) => {
    const text = p.textContent;
    const words = [];
    const walker = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const n = walker.currentNode;
      const value = n.nodeValue;
      let start = 0;
      for (let i = 0; i < value.length; i++) {
        if (/\\s/.test(value[i]) && start < i) {
          words.push([n, start, i, value.slice(start, i)]);
          start = i;
        } else if (/\\s/.test(value[i])) {
          start = i;
        }
      }
      if (start < value.length) words.push([n, start, value.length, value.slice(start)]);
    }
    const lines = new Map();
    for (const [n, s, e, word] of words) {
      const r = document.createRange();
      r.setStart(n, s); r.setEnd(n, e);
      const rect = r.getBoundingClientRect();
      if (rect.width === 0 && rect.height === 0) continue;
      const top = Math.round(rect.top);
      if (!lines.has(top)) lines.set(top, []);
      lines.get(top).push(word);
    }
    const tops = [...lines.keys()].sort((a, b) => a - b);
    const last = tops.length ? lines.get(tops[tops.length - 1]) : [];
    return {
      opening: text.trim().slice(0, 20),
      last_line: last.join(' '),
      last_line_word_count: last.length,
      line_count: tops.length,
    };
  });
}
"""


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, directory, **kwargs):
        super().__init__(*args, directory=directory, **kwargs)

    def log_message(self, *args):
        pass


def serve(docs):
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", 0), lambda *a, **k: Handler(*a, directory=docs, **k))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{httpd.server_address[1]}/{PAGE}"


def measure(docs):
    url = serve(docs)
    out = {"widths": {}}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width in MEASURE_WIDTHS:
            page = browser.new_page(viewport={"width": width, "height": VIEWPORT_HEIGHT})
            page.goto(url, wait_until="networkidle")
            page.evaluate("document.fonts.ready")
            out["widths"][str(width)] = page.evaluate(MEASURE_JS)
            page.close()
        browser.close()
    out["page_sha256"] = hashlib.sha256(open(os.path.join(docs, PAGE), "rb").read()).hexdigest()
    return out


def capture(docs, outdir, label, widths=CAPTURE_WIDTHS, ext="png"):
    url = serve(docs)
    rows = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width in widths:
            page = browser.new_page(viewport={"width": width, "height": VIEWPORT_HEIGHT})
            page.goto(url, wait_until="networkidle")
            page.evaluate("document.fonts.ready")
            path = os.path.join(outdir, f"{label}-{width}.{ext}")
            page.screenshot(path=path, full_page=True, type=ext)
            rows.append({"width": width, "path": path, "bytes": os.path.getsize(path),
                         "sha256": hashlib.sha256(open(path, "rb").read()).hexdigest()})
            page.close()
        browser.close()
    return rows


def section(docs, outdir, label, ext="png"):
    """Clip from the state legislators heading to the next heading, every width."""
    url = serve(docs)
    rows = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width in CAPTURE_WIDTHS:
            page = browser.new_page(viewport={"width": width, "height": VIEWPORT_HEIGHT})
            page.goto(url, wait_until="networkidle")
            page.evaluate("document.fonts.ready")
            heading = page.locator("h2", has_text="Write to Maine state legislators")
            following = page.locator("h2", has_text="Writing a letter to the editor")
            top = heading.bounding_box()["y"]
            bottom = following.bounding_box()["y"]
            path = os.path.join(outdir, f"{label}-section-{width}.{ext}")
            page.screenshot(path=path, full_page=True, type=ext,
                            clip={"x": 0, "y": max(0, top - 16), "width": width,
                                  "height": bottom - top + 16})
            rows.append({"width": width, "path": path, "bytes": os.path.getsize(path)})
            page.close()
        browser.close()
    return rows


def main():
    mode = sys.argv[1]
    docs = os.path.abspath(sys.argv[2])
    if mode == "measure":
        print(json.dumps(measure(docs), indent=2))
    elif mode == "capture":
        print(json.dumps(capture(docs, os.path.abspath(sys.argv[3]), sys.argv[4]), indent=2))
    elif mode == "section":
        print(json.dumps(section(docs, os.path.abspath(sys.argv[3]), sys.argv[4]), indent=2))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main())
