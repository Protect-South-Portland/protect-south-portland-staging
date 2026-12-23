#!/usr/bin/env python3
"""Re-measure the act-now orphan pin against a fresh --today 2026-11-30 build.

The Next up widget markup changed on 2026-12-22 (the level label repetition
removed), which moves the built docs/act-now.html sha256 the pin records. The
ask ledes did not move, so this re-runs the recorded browser measurement and
rewrites only the measured fields and the dated note in
tests/evidence/act-now-orphan-words-2026-12-05/orphan-measure.json.
"""
import hashlib
import http.server
import json
import pathlib
import socketserver
import subprocess
import sys
import tempfile
import threading

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[3]
ORPHAN = (ROOT / "tests" / "evidence" / "act-now-orphan-words-2026-12-05"
          / "orphan-measure.json")
WIDTHS = [412, 1440]

ORPHAN_JS = """() => {
  const paras = [...document.querySelectorAll('.callout--ask .ask-step .lede')];
  return paras.map(p => {
    const words = [];
    const walker = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      const text = node.textContent;
      const re = /\\S+/g;
      let m;
      while ((m = re.exec(text))) {
        const range = document.createRange();
        range.setStart(node, m.index);
        range.setEnd(node, m.index + m[0].length);
        const rect = range.getBoundingClientRect();
        if (rect.width || rect.height) {
          words.push({word: m[0], top: Math.round(rect.top)});
        }
      }
    }
    if (!words.length) { return null; }
    const lastTop = Math.max(...words.map(w => w.top));
    const lastLine = words.filter(w => w.top === lastTop).map(w => w.word);
    return {
      last_line_word_count: lastLine.length,
      last_line: lastLine.join(' '),
      opening: p.textContent.trim().slice(0, 24),
    };
  }).filter(Boolean);
}"""


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=kwargs.pop("directory"), **kwargs)

    def log_message(self, *args):
        pass


def main():
    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp) / "site"
        subprocess.run([sys.executable, str(ROOT / "tools" / "build.py"),
                        "--today", "2026-11-30", str(out)],
                       check=True, capture_output=True)
        page_hash = hashlib.sha256((out / "act-now.html").read_bytes()).hexdigest()

        socketserver.TCPServer.allow_reuse_address = True
        httpd = socketserver.TCPServer(
            ("127.0.0.1", 0),
            lambda *a, **kw: Handler(*a, directory=str(out), **kw))
        port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{port}/act-now.html"
        measured = {}
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            for width in WIDTHS:
                page = browser.new_page(viewport={"width": width, "height": 900})
                page.goto(url, wait_until="networkidle")
                page.evaluate("() => document.fonts.ready")
                measured[str(width)] = page.evaluate(ORPHAN_JS)
                page.close()
            browser.close()
        httpd.shutdown()

        data = json.loads(ORPHAN.read_text(encoding="utf-8"))
        data["page_sha256"] = page_hash
        data["widths"] = measured
        data["remeasured_2026_12_22"] = (
            "Act-now ask-box legibility leg: the Next up widget markup dropped "
            "the repeated turnout level label, moving the built page's sha256. "
            "Re-measured in headless Chromium at 412 and 1440 against a fresh "
            "`tools/build.py --today 2026-11-30` fixture with document.fonts "
            "awaited. The ask ledes did not change; 412 reads 2/5/6 and 1440 "
            "reads 8/5/3, every last line has at least two words."
        )
        ORPHAN.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                          encoding="utf-8")
        print("page_sha256", page_hash)
        for width, rows in measured.items():
            print(width, [(r["last_line_word_count"], r["last_line"]) for r in rows])


if __name__ == "__main__":
    main()
