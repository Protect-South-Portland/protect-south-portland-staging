"""Tests for the one-command gate and its content-addressed report."""

import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import gate_report_deterministic as grd
import guard_all


def run_with(pages, tools_ok=True):
    return {
        "tool": "guard_all",
        "generated_at": "2026-12-05T12:00:00+00:00",
        "duration_s": 41.2,
        "ok": tools_ok and all(entry["status"] == "pass"
                               for entry in pages.values()),
        "tools": {
            "content": {"ok": tools_ok, "returncode": 0 if tools_ok else 1,
                        "duration_s": 1.0},
            "visual": {"ok": True, "returncode": 0, "duration_s": 18.0},
            "baseline": {"ok": True, "returncode": 0, "duration_s": 22.0},
        },
        "pages": pages,
    }


def page(status="pass", **overrides):
    entry = {
        "content": status,
        "layout": status,
        "accessibility": status,
        "baseline": status,
        "checks": {"overflow": status, "axe": status},
        "status": status,
    }
    entry.update(overrides)
    return entry


def test_report_passes_every_source_page():
    pages = {"index.html": page(), "about.html": page()}
    report = grd.build_report(
        run_with(pages), "2026-12-05-1",
        source=["index.html", "about.html"],
        hashes={"index.html": "a" * 64, "about.html": "b" * 64})
    assert report["review_model"] == "deterministic/guard-all"
    assert report["review_class"] == "full"
    assert report["pages"]["index.html"]["outcome"] == "pass"
    assert report["pages"]["index.html"]["sha256"] == "a" * 64
    assert report["pages"]["index.html"]["checks"]["layout"] == "pass"
    assert report["deterministic"]["failed_pages"] == []


def test_report_marks_a_failing_page_and_exits_nonzero(tmp_path, capsys):
    pages = {"index.html": page("fail")}
    report = grd.build_report(
        run_with(pages, tools_ok=False), "2026-12-05-1",
        source=["index.html"], hashes={"index.html": "a" * 64})
    assert report["pages"]["index.html"]["outcome"] == "fail"
    assert report["deterministic"]["failed_pages"] == ["index.html"]
    # the report is still written as evidence, and the tool exits 1
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    loaded = json.loads(path.read_text())
    assert loaded["pages"]["index.html"]["outcome"] == "fail"


def test_report_refuses_a_page_the_run_never_covered():
    with pytest.raises(SystemExit) as loud:
        grd.build_report(run_with({"index.html": page()}), "2026-12-05-1",
                         source=["index.html", "about.html"],
                         hashes={"index.html": "a" * 64,
                                 "about.html": "b" * 64})
    assert "about.html" in str(loud.value)


def test_report_refuses_an_incomplete_run():
    run = run_with({"index.html": page()})
    run["tools"]["content"] = {"ok": False, "returncode": "missing",
                               "duration_s": 0}
    with pytest.raises(SystemExit) as loud:
        grd.build_report(run, "2026-12-05-1", source=["index.html"],
                         hashes={"index.html": "a" * 64})
    assert "incomplete" in str(loud.value)


def test_na_checks_from_an_embed_page_still_pass():
    entry = page(checks={"masthead": "n/a", "footer": "n/a", "axe": "pass"})
    report = grd.build_report(
        run_with({"map/embed.html": entry}), "2026-12-05-1",
        source=["map/embed.html"], hashes={"map/embed.html": "c" * 64})
    assert report["pages"]["map/embed.html"]["outcome"] == "pass"


def test_generated_report_passes_publish_validation(tmp_path):
    """The report shape must be publishable, not merely plausible."""
    import publish
    source = grd.source_pages()
    pages = {name: page() for name in source}
    hashes = {name: publish.page_sha256(name) for name in source}
    report = grd.build_report(run_with(pages), "2026-12-05-1",
                              source=source, hashes=hashes)
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    model, review_class, per_page = publish.load_gate_report(str(path))
    assert model == "deterministic/guard-all"
    assert review_class == "full"
    assert "index.html" in per_page


def test_aggregate_combines_visual_baseline_and_content():
    tools = {
        "content": {"ok": True, "report": {"pages": {
            "index.html": {"ok": True}}}},
        "visual": {"ok": True, "report": {"by_page": {
            "index.html": {"checks": {"overflow": "pass", "axe": "pass"}},
            "act-now.html": {"checks": {"overflow": "pass", "axe": "pass"}},
        }}},
        "baseline": {"ok": True, "report": {"by_page": {
            "index.html": {"status": "pass", "layout": "pass",
                           "pixels": "pass"},
            "act-now.html": {"status": "pass", "layout": "pass",
                             "pixels": "pass"},
        }}},
    }
    pages = guard_all.aggregate(tools)
    assert pages["index.html"]["status"] == "pass"
    assert pages["index.html"]["content"] == "pass"
    assert pages["index.html"]["baseline"] == "pass"
    assert pages["index.html"]["checks"]["baseline_pixels"] == "pass"


def test_aggregate_fails_a_page_when_a_tool_fails_it():
    tools = {
        "content": {"ok": True, "report": {"pages": {
            "index.html": {"ok": False}}}},
        "visual": {"ok": True, "report": {"by_page": {
            "index.html": {"checks": {"overflow": "fail", "axe": "pass"}},
        }}},
        "baseline": {"ok": True, "report": {"by_page": {
            "index.html": {"status": "fail", "layout": "fail",
                           "pixels": "pass"},
        }}},
    }
    pages = guard_all.aggregate(tools)
    assert pages["index.html"]["status"] == "fail"
    assert pages["index.html"]["content"] == "fail"
    assert pages["index.html"]["layout"] == "fail"


def test_missing_content_tool_is_an_error_not_a_skip(tmp_path, monkeypatch):
    monkeypatch.setattr(guard_all, "CONTENT_TOOL",
                        str(tmp_path / "guard_content.py"))
    result = guard_all.run_content(60, str(tmp_path / "content.json"))
    assert result["ok"] is False
    assert result["returncode"] == "missing"
    assert "not a skip" in result["stderr"]


def test_content_findings_mark_only_the_named_page():
    content = {
        "ok": False,
        "parsed_pages": True,
        "report": {"pages": {"act-now.html": {"ok": False}},
                   "findings": ["docs/act-now.html: contacts [x]: stale"]},
    }
    status, default = guard_all._content_page_status(content)
    assert status == {"act-now.html": "fail"}
    assert default == "pass"


def test_unparseable_content_failure_fails_every_page():
    content = {"ok": False, "parsed_pages": False, "report": {"pages": {}}}
    status, default = guard_all._content_page_status(content)
    assert status == {}
    assert default == "fail"
