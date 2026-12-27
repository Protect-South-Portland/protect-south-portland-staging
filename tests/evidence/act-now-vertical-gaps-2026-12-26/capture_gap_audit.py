"""Record the vertical-gap audit evidence for the staging act-now leg.

Runs the suite's gap audit (tests/test_vertical_gap_uat.py) over every built
page at 412, 768 and 1440 against a fresh `--today 2026-11-30` build, writes
the findings JSON, records the ask-panel geometry at 1440 and 768, and
captures the featured ask panel at both widths.

Usage (from the worktree root, bb on PATH):
  <repo .venv>/bin/python tests/evidence/act-now-vertical-gaps-2026-12-26/capture_gap_audit.py red
  <repo .venv>/bin/python tests/evidence/act-now-vertical-gaps-2026-12-26/capture_gap_audit.py green

The state name labels the outputs: gap-audit-<state>.json,
ask-panel-metrics-<state>.json, and ask-panel-<state>-<width>.png.

Red measured the unfixed staging base a0e928e: act-now.html@768 carried a
196px empty span in div.ask-steps (column x=416) between the Next up widget's
last text band and the Report an odor paragraph; at 1440 the staging-only
Next up widget fills the first stretched row enough that the same hole
measures 80px, under the 120px threshold.
"""
import json
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
TESTS = HERE.parents[1]
ROOT = TESTS.parent
sys.path.insert(0, str(TESTS))
sys.path.insert(0, str(ROOT / "tools"))

import uat_snapshots as us
import test_vertical_gap_uat as tvgu

UNSTICK_CSS = ".masthead, .staging-bar, .alert-strip { position: static !important; }"
SHOT_WIDTHS = (1440, 768)

METRICS_JS = """const p = await browser.getPage('main');
await p.setViewport({width: WIDTH, height: 900});
await p.goto(PAGE, {waitUntil: 'load'});
await new Promise(r => setTimeout(r, 400));
return await p.evaluate(() => {
  const grid = document.querySelector('.ask-steps');
  const cs = getComputedStyle(grid);
  const steps = [...document.querySelectorAll('.callout--ask .ask-step')].map((s) => {
    const r = s.getBoundingClientRect();
    return {top: Math.round(r.top), bottom: Math.round(r.bottom),
            height: Math.round(r.height), left: Math.round(r.left)};
  });
  const next = document.querySelector('.next-up');
  const nr = next ? next.getBoundingClientRect() : null;
  const rep = [...document.querySelectorAll('.callout--ask .ask-step')][2]
    .querySelector('p').getBoundingClientRect();
  const side = document.querySelector('.ask-steps__side');
  return {
    width: window.innerWidth,
    gridTemplateColumns: cs.gridTemplateColumns,
    gridTemplateRows: cs.gridTemplateRows,
    sideWrapper: !!side,
    steps,
    nextUpHeight: nr ? Math.round(nr.height) : null,
    nextUpBottom: nr ? Math.round(nr.bottom) : null,
    reportParagraphTop: Math.round(rep.top),
    gapNextUpToReportParagraph: nr ? Math.round(rep.top - nr.bottom) : null,
  };
});"""


def main(state: str) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([sys.executable, tvgu.BUILD, "--today", "2026-11-30", tmp],
                       check=True, capture_output=True)
        docs = pathlib.Path(tmp)
        session = us.bb_open()
        try:
            results = tvgu.run_gap_audit(session, docs)
            base = docs.as_uri().rstrip("/") + "/"
            metrics = {}
            for width in SHOT_WIDTHS:
                data = us.run_script(
                    session,
                    METRICS_JS.replace("WIDTH", str(width))
                             .replace("PAGE", repr(base + "act-now.html")),
                    timeout_ms=90000)
                metrics[str(width)] = json.loads(data.get("text") or "{}")
                shot_js = f"""const p = await browser.getPage('main');
await p.setViewport({{width: {width}, height: 900}});
await p.goto('{base}act-now.html', {{waitUntil: 'load'}});
await new Promise(r => setTimeout(r, 400));
await p.addStyleTag({{content: {json.dumps(UNSTICK_CSS)}}});
const panel = await p.$('.callout--ask');
await panel.screenshot({{path: {json.dumps(str(HERE / f"ask-panel-{state}-{width}.png"))}}});
return 'ok';"""
                us.run_script(session, shot_js, timeout_ms=90000)
        finally:
            us.bb_close(session)

    out = HERE / f"gap-audit-{state}.json"
    out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    mout = HERE / f"ask-panel-metrics-{state}.json"
    mout.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    flagged = [(page, width, f) for page, widths in results.items()
               for width, findings in widths.items()
               if isinstance(findings, list)
               for f in findings]
    print(f"wrote {out.relative_to(ROOT)}: {len(flagged)} findings")
    for page, width, f in flagged:
        print(f"  {page}@{width}: {f['container']} x={f['column_left_px']} "
              f"gap={f['gap_px']}px bands {f['above_band']}->{f['below_band']}")
    for width, m in metrics.items():
        print(f"  metrics@{width}: {json.dumps(m)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else "red"))
