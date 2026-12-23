"""Tests for the deterministic rendered-layout guard.

Two layers:

1. Pure rule tests over the collector's JSON shape. These run everywhere,
   including the pytest-only CI leg that has no browser.
2. Rendered fixture tests. Six committed pages under
   tests/fixtures/guard-visual/ seed the defect classes the guard exists to
   catch: horizontal overflow, an invisible CTA, a low-contrast label, a
   masthead covering the h1, and an empty grid cell, plus one good control.
   Each bad fixture must fail its matching check and the good one must pass.

The rendered layer skips only when the pinned browser stack is absent. The
guard CI job sets GUARD_REQUIRE_BROWSER=1, which turns that skip into a
failure, so the proof cannot quietly disappear from the gate.
"""

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import guard_all as ga
import guard_visual as gv

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "guard-visual")
FIXTURE_PAGES = (
    "good.html",
    "overflow.html",
    "invisible-button.html",
    "low-contrast.html",
    "header-covers-h1.html",
    "empty-grid.html",
)


def capture(**overrides):
    """A capture dict with a clean baseline; tests override one region."""
    base = {
        "page": "fixture.html",
        "width": 412,
        "profile": "site",
        "doc": {
            "innerWidth": 412,
            "innerHeight": 900,
            "clientWidth": 412,
            "scrollWidth": 412,
            "scrollHeight": 1200,
            "bodyRect": {"x": 0, "y": 0, "w": 412, "h": 1200,
                         "right": 412, "bottom": 1200},
            "htmlRect": {"x": 0, "y": 0, "w": 412, "h": 1200,
                         "right": 412, "bottom": 1200},
        },
        "header": {
            "selector": "header.masthead",
            "rect": {"x": 0, "y": 0, "w": 412, "h": 70,
                     "right": 412, "bottom": 70},
            "position": "sticky",
            "h1": {"selector": "main#content > h1",
                   "rect": {"x": 20, "y": 100, "w": 300, "h": 40,
                            "right": 320, "bottom": 140}},
        },
        "main": {"selector": "main#content",
                 "rect": {"x": 0, "y": 70, "w": 412, "h": 1000,
                          "right": 412, "bottom": 1070}},
        "mapShell": None,
        "footer": {
            "selector": "footer.footer",
            "rect": {"x": 0, "y": 1070, "w": 412, "h": 130,
                     "right": 412, "bottom": 1200},
            "background": "rgb(10, 30, 30)",
            "gapBelow": 0,
            "shortPage": False,
            "reachesBottom": True,
        },
        "offscreen": [],
        "interactive": [],
        "zeroArea": [],
        "brokenImages": [],
        "grids": [],
        "seeds": [],
        "boxes": [],
        "type": [],
        "textLength": 200,
        "painted": True,
        "axe": {"violations": []},
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------- pure rules

def test_overflow_rule_allows_one_pixel_and_fails_beyond():
    assert gv.check_overflow(capture()) == []
    wide = capture()
    wide["doc"]["scrollWidth"] = 413
    assert gv.check_overflow(wide) == []

    broken = capture()
    broken["doc"]["scrollWidth"] = 420
    findings = gv.check_overflow(broken)
    assert [finding.check for finding in findings] == ["overflow"]
    assert "scrollWidth 420" in findings[0].message


def test_offscreen_rule_and_committed_exception():
    item = {"selector": "div.wide", "tag": "div", "side": "right",
            "rect": {"x": 0, "y": 0, "w": 900, "h": 20,
                     "right": 900, "bottom": 20},
            "position": "static", "exceptions": []}
    broken = capture(offscreen=[item])
    assert [finding.check for finding in gv.check_offscreen(broken, {})] == [
        "offscreen"]

    exceptions = {"offscreen": [{
        "selector": "div.wide", "scope": "all",
        "reason": "intentional bleed tested on purpose"}]}
    exempt = capture(offscreen=[dict(item, exceptions=["div.wide"])])
    assert gv.check_offscreen(exempt, exceptions) == []


def test_masthead_rule_names_the_covered_heading():
    assert gv.check_masthead(capture()) == []
    covered = capture()
    covered["header"]["h1"]["rect"]["y"] = 20
    findings = gv.check_masthead(covered)
    assert [finding.check for finding in findings] == ["masthead"]
    assert "covers the first heading" in findings[0].message


def test_masthead_rule_fails_a_page_without_h1():
    broken = capture()
    broken["header"]["h1"] = None
    findings = gv.check_masthead(broken)
    assert findings and findings[0].check == "masthead"
    assert "no h1" in findings[0].message


def test_footer_white_band_and_short_page_rules():
    assert gv.check_footer(capture()) == []

    low = capture()
    low["doc"]["innerHeight"] = 1200
    low["doc"]["scrollHeight"] = 700
    low["footer"]["shortPage"] = True
    low["footer"]["reachesBottom"] = False
    low["footer"]["gapBelow"] = 0
    findings = gv.check_footer(low)
    assert [finding.check for finding in findings] == ["footer"]
    assert "viewport bottom" in findings[0].message

    band = capture()
    band["footer"]["gapBelow"] = 26.6
    findings = gv.check_footer(band)
    assert any("white band" in finding.message for finding in findings)


def test_target_size_rule_and_inline_text_exception():
    small = {"selector": "button.small", "tag": "button",
             "rect": {"x": 0, "y": 0, "w": 40, "h": 20,
                      "right": 40, "bottom": 20},
             "inlineText": False, "controlRect": None, "exceptions": []}
    broken = capture(interactive=[small])
    findings = gv.check_targets(broken, {})
    assert [finding.check for finding in findings] == ["targets"]
    assert "40x20" in findings[0].message

    inline = {"selector": "p > a", "tag": "a",
              "rect": {"x": 0, "y": 0, "w": 80, "h": 22,
                       "right": 80, "bottom": 22},
              "inlineText": True, "controlRect": None, "exceptions": ["a[href]"]}
    exceptions = {"target_size": [{
        "selector": "a[href]", "scope": "inline-text",
        "reason": "WCAG 2.5.8 inline prose exception"}]}
    assert gv.check_targets(capture(interactive=[inline]), exceptions) == []


def test_label_is_a_proxy_for_a_passing_control():
    label = {"selector": "label[for=x]", "tag": "label",
             "rect": {"x": 0, "y": 0, "w": 200, "h": 18,
                      "right": 200, "bottom": 18},
             "inlineText": False,
             "controlRect": {"x": 0, "y": 20, "w": 200, "h": 44,
                             "right": 200, "bottom": 64},
             "exceptions": []}
    assert gv.check_targets(capture(interactive=[label]), {}) == []


def test_paint_rule_catches_a_hidden_seed():
    seed = {"selector": ".btn--cta", "elements": [{
        "selector": "a.btn", "visible": False, "display": "inline-flex",
        "visibility": "hidden", "opacity": "1", "rect": {},
        "exceptions": []}]}
    findings = gv.check_paint(capture(seeds=[seed]), {})
    assert [finding.check for finding in findings] == ["paint"]
    assert "present but not visible" in findings[0].message

    zero = {"selector": "div.card", "tag": "div",
            "rect": {"x": 0, "y": 0, "w": 0, "h": 0,
                     "right": 0, "bottom": 0}, "exceptions": []}
    findings = gv.check_paint(capture(zeroArea=[zero]), {})
    assert findings and findings[0].check == "paint"


def test_grid_rule_reports_empty_cells():
    grid = {"selector": "ul.card-grid", "columns": 2, "rows": 2,
            "children": 3, "spans": [1, 1, 1], "cells": 4, "filled": 3,
            "holes": 1, "rect": {}, "exceptions": []}
    findings = gv.check_grids(capture(grids=[grid]), {})
    assert [finding.check for finding in findings] == ["grids"]
    assert "leaves 1 of 4 cells empty" in findings[0].message

    exceptions = {"grid_ragged": [{
        "selector": "ul.card-grid", "reason": "intentional ragged row"}]}
    exempt = capture(grids=[dict(grid, exceptions=["ul.card-grid"])])
    assert gv.check_grids(exempt, exceptions) == []


def _campaign_boxes(*, capped_status=False, left_cta=False):
    boxes = []
    for selector in gv.CAMPAIGN_HEAD_SELECTORS:
        rect = {"x": 190, "y": 200, "w": 1060, "h": 200,
                "right": 1250, "bottom": 400}
        if selector == ".campaign-status" and capped_status:
            rect.update({"w": 621, "right": 811})
        boxes.append({
            "selector": selector,
            "index": 0,
            "rect": rect,
            "justifyContent": (
                "flex-start" if left_cta else "center")
                if selector == ".campaign-status + .cta-row" else "flex-start",
        })
    return boxes


def test_alignment_rule_requires_one_campaign_content_column():
    assert gv.check_alignment(capture(boxes=_campaign_boxes())) == []

    broken = capture(boxes=_campaign_boxes(capped_status=True, left_cta=True))
    findings = gv.check_alignment(broken)
    assert len(findings) == 2
    assert {finding.selector for finding in findings} == {
        ".campaign-status", ".campaign-status + .cta-row"}
    status = findings[0]
    assert status.detail["left_delta"] == 0
    assert status.detail["right_delta"] == -439
    assert "justify-content" in findings[1].message


def test_alignment_rule_rejects_a_missing_campaign_region():
    boxes = [item for item in _campaign_boxes()
             if item["selector"] != ".campaign-asks"]
    findings = gv.check_alignment(capture(boxes=boxes))
    assert [finding.selector for finding in findings] == [".campaign-asks"]
    assert "missing" in findings[0].message


def test_alignment_rule_ignores_pages_without_the_campaign_head():
    assert gv.check_alignment(capture(boxes=[{
        "selector": ".callout", "index": 0,
        "rect": {"x": 190, "y": 200, "w": 500, "h": 200,
                 "right": 690, "bottom": 400},
        "justifyContent": "flex-start",
    }])) == []


def test_guard_all_marks_an_alignment_failure_on_its_page():
    tools = {
        "content": {"ok": True, "report": {"pages": {}}},
        "visual": {"report": {"by_page": {"tank-farms.html": {
            "checks": {"alignment": "fail"}}}}},
        "baseline": {"report": {"by_page": {"tank-farms.html": {
            "status": "pass", "layout": "pass", "pixels": "pass"}}}},
    }
    pages = ga.aggregate(tools)
    assert pages["tank-farms.html"]["layout"] == "fail"
    assert pages["tank-farms.html"]["status"] == "fail"


def test_axe_rule_keeps_serious_and_critical_only():
    good = capture(axe={"violations": []})
    assert gv.check_axe(good) == []
    axe = {"violations": [{
        "id": "color-contrast", "impact": "serious",
        "help": "Elements must meet minimum color contrast ratio thresholds",
        "nodeCount": 2, "nodes": [{"target": ["p.pale"]}]}]}
    findings = gv.check_axe(capture(axe=axe))
    assert [finding.check for finding in findings] == ["axe"]
    assert "color-contrast" in findings[0].message


def test_exception_list_refuses_a_missing_reason(tmp_path):
    path = tmp_path / "exceptions.json"
    path.write_text('{"target_size": [{"selector": "a.x"}]}', encoding="utf-8")
    with pytest.raises(gv.GuardInfraError) as loud:
        gv.load_exceptions(str(path))
    assert "missing reason" in str(loud.value)


def test_exception_page_scope_is_enforced():
    entry = {"selector": ".card-grid", "pages": ["past-work.html"],
             "reason": "intentional on that page"}
    assert gv._exception_applies(entry, "past-work.html", 768, False) is True
    assert gv._exception_applies(entry, "index.html", 768, False) is False


def test_page_discovery_excludes_redirect_stubs_and_marks_embeds():
    pages = gv.discover_pages(gv.DOCS)
    paths = [page["path"] for page in pages]
    assert "index.html" in paths
    assert "oil-tank-emissions.html" not in paths
    assert "vocs.html" not in paths
    map_page = next(page for page in pages if page["path"] == "map/embed.html")
    assert map_page["profile"] == "embed"


def test_widths_are_the_five_standing_evidence_widths():
    assert gv.WIDTHS == (412, 768, 1024, 1100, 1440)


# ------------------------------------------------------------ rendered proof

def _browser_or_skip():
    try:
        node = gv.node_binary()
        gv.require_playwright(node)
    except gv.GuardInfraError as error:
        if os.environ.get("GUARD_REQUIRE_BROWSER") == "1":
            pytest.fail(f"GUARD_REQUIRE_BROWSER=1 but the browser is missing: {error}")
        pytest.skip(f"browser stack unavailable: {error}")


@pytest.fixture(scope="module")
def fixture_report():
    _browser_or_skip()
    return gv.guard(FIXTURES, pages=list(FIXTURE_PAGES), widths=(412, 768),
                    workers=2)


def _checks(report, page):
    return {finding["check"] for finding in report["findings"]
            if finding["page"] == page}


def test_good_fixture_passes_every_check(fixture_report):
    assert _checks(fixture_report, "good.html") == set()
    assert fixture_report["by_page"]["good.html"]["status"] == "pass"


@pytest.mark.parametrize("page,check", [
    ("overflow.html", "overflow"),
    ("invisible-button.html", "paint"),
    ("low-contrast.html", "axe"),
    ("header-covers-h1.html", "masthead"),
    ("empty-grid.html", "grids"),
])
def test_seeded_bad_fixture_fails_its_matching_check(fixture_report, page, check):
    assert check in _checks(fixture_report, page), (
        f"{page} did not fail {check}; findings were {_checks(fixture_report, page)}")
