"""UAT pin: no large empty vertical spans inside a multi-column block.

Operator directive (2026-12-08, verbatim): "This should never have passed a
visual review, there are huge gaps in the vertical tree on the right. Add an
automated UAT check for this kind of problem and fix this page specifically."

Ported to the staging fork on 2026-12-26 from production release branch
commit 34ee662 (PR #226). The staging page carries its own content the
production branch lacks: the arms-length copy and the event calendar's Next
up widget inside the Come to City Council meetings step. The audit logic is
the production one, with two staging adaptations recorded in the evidence
manifest (tests/evidence/act-now-vertical-gaps-2026-12-26/):

- AUDIT_WIDTHS adds 768 to the production 412 and 1440. The staging-only
  Next up widget fills the right column's first stretched row enough that the
  defect's remaining paragraph-to-paragraph hole measures 80px at 1440, under
  the 120px threshold, while it measures 187px at 768 (the gate's tablet
  width). Auditing 768 catches the staging defect red-first at the width
  where it is visible.
- A grid whose visible children all carry an EXPLICIT grid-row placement
  compares fragments only within the same row band. The staging homepage's
  .campaign__body is such a grid (the 2026-12-22 homepage alignment layout:
  a figure/prose/map column beside a 280px sidebar row that is taller than
  the prose by design). Comparing across its explicit rows would call that
  intended asymmetric sidebar band a hole between the prose and the map
  note even though the sidebar occupies the band. Auto-placed grids like
  .ask-steps keep the production comparison across rows, which is what
  catches the stretched-row defect.

The defect (measured on production c9426dc and on the staging base
a0e928e, headless Chromium, act-now.html): the featured `.callout--ask`
panel's `.ask-steps` grid is 1fr 1fr at >= 720px with
`.ask-steps .ask-step:first-child { grid-row: 1 / 3; }` spanning the tall
email step over both rows. Row sizing distributed the tall step's height
across both rows, so the right column's two short asks were pushed to the top
of stretched rows. On production the hole between the ask paragraphs measured
240px at 1440; on staging the Next up widget fills most of the first row, so
the hole measured 187px at 768 and 80px at 1440.

The fix (ported to staging): the two short asks live in one
`.ask-steps__side` wrapper that stacks them at the top of the right column on
an 18px rhythm, so the grid has one content-sized row and nothing stretches.
Each button stays directly beneath its own ask paragraph (row 129); the 64px
gutter, the mobile stacked shape and the visual-brand tokens are untouched.

What the audit measures: for every element whose used layout is a grid with
two or more column tracks (or a row-direction flex with two or more visible
children), it groups the children into columns by left edge, collects the
CONTENT fragments of each column (text-line rects via Range, plus replaced
elements like img/iframe - never the stretched boxes), merges overlapping
fragments, and flags any empty span between consecutive fragments larger than
120px. Fragment unions, not element rects, are what catch this defect class:
a stretched grid cell's box looks full while its text leaves a huge hole.

Threshold: 120px, calibrated against every built page at 412, 768 and 1440.
Healthy rhythm on this site is the 18px stack gap and the 64px column gutter,
both far below the threshold; the defect's measured holes were 187px at 768
on staging (240-450px on production). Two deliberate exemptions, both
calibrated against the full page set:

- A hole is not flagged when the band below it is the column's LAST content
  band, is an interactive control (a/button/summary/input family), and sits
  within 120px of the container's bottom edge. That is the site's shared
  bottom-axis pattern: the campaign cards stretch `p { flex: 1 }` so each
  LEARN MORE link pins to its card's bottom (measured 175px hole on
  our-campaigns.html at 1440), and row 152 pins the ask controls to a shared
  bottom axis by operator ruling. Content holes BETWEEN text bands stay
  flagged, which is what catches this defect (act-now's 187px
  paragraph-to-paragraph hole at 768).
- A meta-refresh redirect stub (get-involved.html, press.html -> act-now.html)
  reports the redirect instead of findings; the target page is audited under
  its own name, so a stub never doubles a defect under a wrong page name.

Deliberately NOT flagged either: trailing empty space below a shorter
column's last fragment (a right column that ends above a taller neighbor is
a normal asymmetric-column shape); the flag is for empty spans BETWEEN a
column's content. Explicitly row-placed grids are compared within each row
band for the same reason (see the staging adaptation above).

The check runs live against a fresh build on every suite run, so it needs no
sha-locked recording: unlike the wrap-dependent orphan pin, an empty-span
measurement is deterministic for given bytes and the build it measures is the
build under test. Recorded before/after evidence for this staging port lives
in tests/evidence/act-now-vertical-gaps-2026-12-26/ (red audit on the unfixed
staging base, green audit after the fix, panel screenshots at both states).

The browser pins run through the same headless-Chrome mechanism
tools/uat_snapshots.py uses (bb browser-automation) and are skipped, with the
reason named, only where the bb CLI itself is absent.
"""

import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import uat_snapshots as us

BUILD = os.path.join(ROOT, "tools", "build.py")

# The defect's holes measured 190-450px; healthy site rhythm tops out at the
# 64px gutter. 120px sits generously above the healthy ceiling and far below
# the smallest defect hole.
GAP_THRESHOLD_PX = 120

# Phone, tablet and desktop: 768 is the staging gate width where the Next up
# widget leaves the stretched-row defect's hole above the 120px threshold
# (187px measured on the unfixed staging base; 80px at 1440).
AUDIT_WIDTHS = (412, 768, 1440)


# Measures one built page at one width; returns the findings array.
# A finding carries: the container selector, the column's left edge, the gap
# size in px, and the content bands above/below the hole (relative to the
# container's top), so a failure message names page, width, selector, gap.
_AUDIT_JS = """const p = await browser.getPage('main');
await p.setViewport({width: WIDTH, height: 900});
await p.goto(PAGE, {waitUntil: 'load'});
await new Promise(r => setTimeout(r, 400));
return await p.evaluate(() => {
  const TH = THRESHOLD;
  const findings = [];
  const CONTROL = 'a,button,summary,label,input,select,textarea,[role="button"]';
  const selector = (el) => {
    let s = el.tagName.toLowerCase();
    if (el.id) return s + '#' + el.id;
    for (const c of el.classList) s += '.' + c;
    return s;
  };
  const fragments = (el) => {
    const rects = [];
    const push = (r, node) => {
      if (!(r && r.width > 1 && r.height > 1)) return;
      const host = node && node.parentElement
        ? node.parentElement.closest(CONTROL) : null;
      rects.push({top: r.top, bottom: r.bottom, control: !!host});
    };
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, {
      acceptNode: (n) => {
        const t = n.textContent;
        const parent = n.parentElement;
        if (!t || !t.trim() || !parent) return NodeFilter.FILTER_REJECT;
        const tag = parent.tagName;
        if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'NOSCRIPT' ||
            tag === 'HEAD' || tag === 'TEMPLATE') return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      },
    });
    let node;
    while ((node = walker.nextNode())) {
      const range = document.createRange();
      range.selectNodeContents(node);
      for (const r of range.getClientRects()) push(r, node);
    }
    for (const rep of el.querySelectorAll(
        'img,svg,video,iframe,canvas,object,embed,picture,input,textarea,select')) {
      push(rep.getBoundingClientRect(), rep);
    }
    return rects;
  };
  const containers = [...document.querySelectorAll('body *')].filter((el) => {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') return false;
    if (cs.display.includes('grid')) {
      const tracks = (cs.gridTemplateColumns || '').trim().split(/\\s+/)
        .filter((v) => v && v !== 'none' && parseFloat(v) > 0);
      return tracks.length >= 2;
    }
    if (cs.display === 'flex') {
      const dir = cs.flexDirection || 'row';
      if (!dir.startsWith('row')) return false;
      return [...el.children].some((ch) => ch.getBoundingClientRect().width > 1);
    }
    return false;
  });
  for (const c of containers) {
    const cb = c.getBoundingClientRect();
    const visibleKids = [...c.children].filter((child) => {
      const r = child.getBoundingClientRect();
      const cs = getComputedStyle(child);
      return !(r.width <= 1 && r.height <= 1) &&
        cs.display !== 'none' && cs.position !== 'fixed';
    });
    // Explicitly row-placed grids (staging .campaign__body) compare within
    // each row band only; auto-placed grids (.ask-steps) keep the cross-row
    // column comparison that catches the stretched-row defect.
    const explicitRows = getComputedStyle(c).display.includes('grid') &&
      visibleKids.length > 0 &&
      visibleKids.every((ch) => {
        const rs = getComputedStyle(ch).gridRowStart;
        return rs && rs !== 'auto';
      });
    const groups = new Map();
    for (const child of visibleKids) {
      const r = child.getBoundingClientRect();
      const key = (explicitRows
        ? getComputedStyle(child).gridRowStart + ':' : '') +
        String(Math.round(r.left));
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(child);
    }
    for (const [left, children] of groups) {
      const frags = [];
      for (const child of children) frags.push(...fragments(child));
      frags.sort((a, b) => a.top - b.top);
      const merged = [];
      for (const f of frags) {
        const last = merged[merged.length - 1];
        if (last && f.top <= last.bottom + 1) {
          last.bottom = Math.max(last.bottom, f.bottom);
          last.control = last.control || f.control;
        } else merged.push({top: f.top, bottom: f.bottom, control: f.control});
      }
      if (merged.length < 2) continue;
      for (let i = 1; i < merged.length; i++) {
        const gap = merged[i].top - merged[i - 1].bottom;
        if (gap <= TH) continue;
        const trailingControl = i === merged.length - 1 && merged[i].control &&
          (cb.bottom - merged[i].bottom) <= 120;
        if (trailingControl) continue;
        findings.push({
          container: selector(c),
          column_left_px: Number(left),
          gap_px: Math.round(gap),
          above_band: [Math.round(merged[i - 1].top - cb.top),
                       Math.round(merged[i - 1].bottom - cb.top)],
          below_band: [Math.round(merged[i].top - cb.top),
                       Math.round(merged[i].bottom - cb.top)],
        });
      }
    }
  }
  return {page: location.pathname.split('/').pop(), findings};
});"""


def _probe_js(width, url):
    return (_AUDIT_JS
            .replace("THRESHOLD", str(GAP_THRESHOLD_PX))
            .replace("WIDTH", str(width))
            .replace("PAGE", repr(url)))


def _suite_path():
    """The UAT suite's start_pages file.

    us.DEFAULT_SUITE is relative to uat_snapshots.py's own checkout, so from
    a .worktrees/ checkout it points inside .worktrees and misses. Resolve
    from the main checkout's .git instead (the common dir), whose parent
    chain carries the workspace .bb/ tree; fail loud with the searched paths
    if it is nowhere.
    """
    candidates = [us.DEFAULT_SUITE]
    common = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    site_root = os.path.dirname(common)
    candidates.append(os.path.join(
        os.path.dirname(site_root), ".bb", "skills", "uat", "suites",
        "uat-suite.json"))
    for path in candidates:
        if os.path.exists(path):
            return path
    raise AssertionError(
        "uat-suite.json not found; searched: " + ", ".join(candidates))


def _page_set():
    """The suite's start_pages minus the redirect stubs and robots.txt, the
    same capture plan tools/uat_snapshots.py audits."""
    with open(_suite_path(), encoding="utf-8") as fh:
        return us.snapshot_pages(fh.read())


@pytest.fixture(scope="module")
def docs(tmp_path_factory):
    out = tmp_path_factory.mktemp("gap-audit-build")
    subprocess.run([sys.executable, BUILD, "--today", "2026-11-30", str(out)],
                   check=True, capture_output=True)
    return out


@pytest.fixture(scope="module")
def session():
    sess = us.bb_open()
    try:
        yield sess
    finally:
        us.bb_close(sess)


def run_gap_audit(session, docs, widths=AUDIT_WIDTHS, pages=None):
    """Audit every built page at every width; returns {page: {width: ...}}.

    Each width entry is either a findings list, {"skipped": reason} for a
    page the fixture build did not produce (the map pages come from the map
    repo via tools/build.py's refresh_map_dir and are absent when that source
    is not wired up; a fixture-environment fact, not a layout result), or
    {"redirected_to": page} for a meta-refresh stub: the target is audited
    under its own name, so a stub never doubles a defect under a wrong name.
    """
    results = {}
    base = docs.as_uri().rstrip("/") + "/"
    for page in (pages or _page_set()):
        if not os.path.exists(os.path.join(docs, page)):
            results[page] = {"skipped": "not in the fixture build"}
            continue
        results[page] = {}
        for width in widths:
            data = us.run_script(session, _probe_js(width, base + page),
                                 timeout_ms=90000)
            try:
                out = json.loads(data.get("text") or "{}")
            except ValueError as exc:
                raise AssertionError(
                    f"gap audit unreadable for {page}@{width}: {data}") from exc
            served = out.get("page", page)
            if served != page:
                results[page][width] = {"redirected_to": served}
            else:
                results[page][width] = out.get("findings", [])
    return results


def _format(findings_by_page):
    lines = []
    for page, widths in findings_by_page.items():
        if "skipped" in widths:
            continue
        for width, findings in widths.items():
            if not isinstance(findings, list):
                continue
            for f in findings:
                lines.append(
                    f"{page}@{width}: {f['container']} column at x="
                    f"{f['column_left_px']} has an empty vertical span of "
                    f"{f['gap_px']}px between content bands "
                    f"{f['above_band']} and {f['below_band']} "
                    f"(threshold {GAP_THRESHOLD_PX}px)")
    return lines


@pytest.mark.skipif(shutil.which("bb") is None,
                    reason="bb CLI not on PATH: the browser pins need the "
                           "bb browser-automation headless Chrome mechanism")
class TestNoLargeVerticalGapsInMultiColumnBlocks:
    """Every built page, at the audited widths, must have no empty vertical
    span larger than the threshold between a column's content fragments."""

    def test_every_page_has_no_large_vertical_gaps(self, docs, session):
        results = run_gap_audit(session, docs)
        problems = _format(results)
        assert not problems, (
            "large empty vertical spans found inside multi-column blocks "
            "(column content bands, measured headless):\n" + "\n".join(problems))

    def test_act_now_ask_columns_stack_without_holes(self, docs, session):
        """The page this leg fixes, named: both ask columns of the featured
        panel must read as one tight stack - no span over the threshold
        anywhere inside .callout--ask at either audited width."""
        base = docs.as_uri().rstrip("/") + "/"
        for width in AUDIT_WIDTHS:
            data = us.run_script(
                session, _probe_js(width, base + "act-now.html"),
                timeout_ms=90000)
            out = json.loads(data.get("text") or "{}")
            assert out.get("page") == "act-now.html", (
                f"act-now.html@{width} must serve itself, got a redirect to "
                f"{out.get('page')}")
            findings = [f for f in out.get("findings", [])
                        if "ask-steps" in f["container"]
                        or "callout--ask" in f["container"]]
            assert not findings, (
                f"act-now.html@{width}: the featured ask panel still has "
                f"large empty vertical spans: {findings}")
