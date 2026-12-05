"""Tests for tools/banner_sunset.py — the daily guard on timed alert banners.

Operator instruction to the website lane (2026-12-05, verbatim): "timed alert
banners should be removed after their time has passed. Also warrants a daily
automation."

The build now renders a banner only inside its window, but Pages serves the
committed docs/ bytes, and a deployed page can sit un-rebuilt for weeks. This
tool reads that tree the way Pages serves it (no network) and reports:

- a banner whose data-ends is before today (expired and still served),
- a banner with no data-ends at all (unwindowed: it cannot sunset),
- more than one banner on a page.

These tests pin that pure logic with zero network, then the digest contract
(findings exit 0, infrastructure is the only non-zero exit, a clean run files
its digest and closes the digest stream) with gh faked at the module boundary,
the way tests/test_staging_audit.py fakes it.
"""

import datetime
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import banner_sunset as bs
import staging_audit as sa

TODAY = datetime.date(2026, 12, 5)


def banner(ends="2026-12-01", copy="Next event: the Dec. 1 meeting"):
    ends_attr = "" if ends is None else f' data-ends="{ends}"'
    return (
        f'<div class="alert-strip" id="alert-strip"{ends_attr}>\n'
        f'  <p class="alert-strip__text">{copy}</p>\n'
        '</div>\n'
        '<script>\n'
        '(function () { var s = document.getElementById(\'alert-strip\'); })();\n'
        '</script>'
    )


def page(body="<main>page</main>", alert=""):
    return f"<html><body>\n{alert}\n{body}\n</body></html>\n"


def tree(tmp_path, pages):
    root = tmp_path / "docs"
    root.mkdir(exist_ok=True)
    for name, markup in pages.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(markup, encoding="utf-8")
    return str(root)


# ---------- the served-tree audit (pure logic) ----------

def test_expired_banner_is_a_finding(tmp_path):
    root = tree(tmp_path, {"index.html": page(alert=banner("2026-12-01"))})
    findings = bs.audit_tree(root, TODAY)
    assert [f.id for f in findings] == ["banner-expired:index.html"]
    assert "2026-12-01" in findings[0].title
    assert "2026-12-05" in findings[0].title


def test_banner_on_its_last_day_is_clean(tmp_path):
    root = tree(tmp_path, {"index.html": page(alert=banner("2026-12-05"))})
    assert bs.audit_tree(root, TODAY) == []


def test_banner_inside_its_window_is_clean(tmp_path):
    root = tree(tmp_path, {"index.html": page(alert=banner("2026-12-09"))})
    assert bs.audit_tree(root, datetime.date(2026, 11, 24)) == []
    assert bs.audit_tree(root, datetime.date(2026, 12, 9)) == []


def test_page_without_a_banner_is_clean(tmp_path):
    root = tree(tmp_path, {"index.html": page(), "about.html": page()})
    assert bs.audit_tree(root, TODAY) == []


def test_banner_without_data_ends_is_a_finding(tmp_path):
    """An unwindowed strip cannot sunset: it would ship forever, which is the
    state this whole leg exists to end."""
    root = tree(tmp_path, {"about.html": page(alert=banner(ends=None))})
    findings = bs.audit_tree(root, TODAY)
    assert [f.id for f in findings] == ["banner-undated:about.html"]
    assert "data-ends" in findings[0].title


def test_malformed_data_ends_is_a_finding(tmp_path):
    root = tree(tmp_path, {"contact.html": page(alert=banner("soon-ish"))})
    findings = bs.audit_tree(root, TODAY)
    assert [f.id for f in findings] == ["banner-undated:contact.html"]
    assert "soon-ish" in findings[0].title


def test_two_banners_on_one_page_is_a_finding(tmp_path):
    root = tree(tmp_path, {"index.html": page(alert=banner() + "\n" + banner())})
    findings = bs.audit_tree(root, TODAY)
    ids = [f.id for f in findings]
    assert "banner-multiple:index.html" in ids
    multiple = next(f for f in findings if f.id == "banner-multiple:index.html")
    assert "2" in multiple.title


def test_every_page_is_read_including_subdirectories_and_stubs(tmp_path):
    """The audit walks the served tree, not a page list: a banner that appears
    in the map subtree or on a redirect stub is still a banner Pages serves."""
    root = tree(tmp_path, {
        "index.html": page(alert=banner()),
        "map/embed.html": page(alert=banner()),
        "oil-tank-emissions.html": page(alert=banner()),
    })
    ids = sorted(f.id for f in bs.audit_tree(root, TODAY))
    assert ids == [
        "banner-expired:index.html",
        "banner-expired:map/embed.html",
        "banner-expired:oil-tank-emissions.html",
    ]


def test_findings_name_the_day_delta(tmp_path):
    root = tree(tmp_path, {"index.html": page(alert=banner("2026-12-01"))})
    findings = bs.audit_tree(root, datetime.date(2026, 12, 8))
    assert "7 days past" in findings[0].title


def test_the_alert_text_class_is_not_mistaken_for_a_second_banner(tmp_path):
    """The inner <p class="alert-strip__text"> carries the same prefix; the
    reader must count elements, not mentions."""
    root = tree(tmp_path, {"index.html": page(alert=banner())})
    assert [f.id for f in bs.audit_tree(root, TODAY)] == [
        "banner-expired:index.html"]


def test_the_real_committed_tree_is_clean_for_the_day_it_runs():
    """The golden test: the committed docs/ tree (the bytes Pages serves) has
    no banner finding today, because the timed-banner leg rebuilt it. This
    goes red the day after a new banner's window closes until the tree is
    rebuilt, which is exactly the signal the daily automation files."""
    assert bs.audit_tree(os.path.join(ROOT, "docs"),
                         datetime.date.today()) == []


# ---------- digest body ----------

def test_digest_body_tabulates_findings_and_ends_in_a_machine_block(tmp_path):
    root = tree(tmp_path, {"index.html": page(alert=banner("2026-12-01"))})
    findings = bs.audit_tree(root, TODAY)
    body = bs.build_digest_body("2026-12-05 14:00 UTC", root, 1, findings,
                                sa.delta(None, findings))
    assert "| Page | Banner | Problem |" in body
    assert "index.html" in body and "2026-12-01" in body
    assert "```json" in body
    machine = json.loads(body.split("```json\n", 1)[1].split("```", 1)[0])
    assert machine["findings"][0]["id"] == "banner-expired:index.html"


def test_clean_digest_body_says_clean(tmp_path):
    body = bs.build_digest_body("2026-12-05 14:00 UTC", "docs", 1, [], None)
    assert "clean run" in body.lower()
    assert "| Page | Banner | Problem |" not in body


# ---------- exit contract ----------

def test_findings_still_exit_zero(tmp_path):
    root = tree(tmp_path, {"index.html": page(alert=banner("2026-12-01"))})
    assert bs.main(["--docs", root, "--today", "2026-12-05",
                    "--skip-issue"]) == 0


def test_a_missing_tree_is_infrastructure_not_a_finding(tmp_path):
    """A tree the tool cannot read means the measurement is meaningless, the
    audit's own contract: loud, non-zero, never a clean bill."""
    missing = str(tmp_path / "not-there")
    assert bs.main(["--docs", missing, "--skip-issue"]) == 1


def test_a_malformed_today_is_refused(capsys):
    with pytest.raises(SystemExit) as exc:
        bs.main(["--today", "the fifth", "--skip-issue"])
    assert exc.value.code == 2


# ---------- digest filing (gh faked at the module boundary) ----------

class GHResult:
    def __init__(self, returncode=0, stdout="[]", stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


class FakeGH:
    """Answers `issue list` from open_by_label and records `issue close`."""

    def __init__(self, open_by_label=None):
        self.open_by_label = open_by_label or {}
        self.closes = []

    def __call__(self, args):
        if args[:2] == ["issue", "list"]:
            label = args[args.index("--label") + 1]
            return GHResult(0, json.dumps(self.open_by_label.get(label, [])))
        if args[:2] == ["issue", "close"]:
            self.closes.append((int(args[4]),
                                args[args.index("--comment") + 1]))
            return GHResult(0, "")
        return GHResult(0, "")


def test_clean_run_files_its_digest_and_closes_the_stream(monkeypatch, tmp_path):
    """Operator directive 2026-11-27: a clean run closes its own digest and
    every still-open digest carrying the tool's label, each with a one-line
    comment naming the clean run."""
    root = tree(tmp_path, {"index.html": page()})
    fake = FakeGH(open_by_label={"banner-sunset": [{"number": 41,
                                                    "title": "Banner sunset"}]})
    monkeypatch.setattr(sa, "_gh", fake)
    monkeypatch.setattr(bs, "ensure_labels", lambda *a, **k: None)
    monkeypatch.setattr(bs, "last_digest_issue", lambda *a, **k: None)
    monkeypatch.setattr(bs, "create_issue",
                        lambda *a, **k: "https://github.com/o/r/issues/42")
    assert bs.main(["--docs", root, "--today", "2026-12-05"]) == 0
    assert {number for number, _ in fake.closes} == {41, 42}
    for _, comment in fake.closes:
        assert "2026-12-05" in comment and "no findings" in comment.lower()
        assert "—" not in comment


def test_a_run_with_findings_files_its_digest_and_closes_nothing(
        monkeypatch, tmp_path):
    root = tree(tmp_path, {"index.html": page(alert=banner("2026-12-01"))})
    fake = FakeGH(open_by_label={"banner-sunset": [{"number": 41,
                                                    "title": "Banner sunset"}]})
    monkeypatch.setattr(sa, "_gh", fake)
    monkeypatch.setattr(bs, "ensure_labels", lambda *a, **k: None)
    monkeypatch.setattr(bs, "last_digest_issue", lambda *a, **k: None)
    filed = []
    monkeypatch.setattr(bs, "create_issue",
                        lambda repo, title, body, labels=None:
                        filed.append((title, body)) or
                        "https://github.com/o/r/issues/43")
    assert bs.main(["--docs", root, "--today", "2026-12-05"]) == 0
    assert filed, "a run with findings still files its digest"
    assert "banner-expired:index.html" in filed[0][1]
    assert fake.closes == [], "findings keep every digest open"


def test_the_digest_lands_on_the_site_repo_with_its_own_label(
        monkeypatch, tmp_path):
    root = tree(tmp_path, {"index.html": page(alert=banner("2026-12-01"))})
    monkeypatch.setattr(sa, "_gh", FakeGH())
    monkeypatch.setattr(bs, "last_digest_issue", lambda *a, **k: None)
    labels = []
    monkeypatch.setattr(bs, "ensure_labels",
                        lambda repo, labels_=None: labels.append(labels_))
    filed = []
    monkeypatch.setattr(bs, "create_issue",
                        lambda repo, title, body, labels=None:
                        filed.append((repo, labels)) or
                        "https://github.com/o/r/issues/44")
    assert bs.main(["--docs", root, "--today", "2026-12-05"]) == 0
    repo, digest_labels = filed[0]
    assert repo == bs.DEFAULT_REPO == "Protect-South-Portland/protect-south-portland-site"
    assert digest_labels == ("banner-sunset",)
    assert labels and labels[0][0][0] == "banner-sunset"


def test_workflow_runs_daily_with_the_digest_repo_guard():
    """The digest is filed on the site repo, and a token minted for the
    staging fork cannot create issues there. The schedule runs only where the
    digest repo is the runner's own repo; the fork keeps workflow_dispatch.
    Same guard as staging-audit.yml, pinned so it cannot be dropped."""
    text = open(os.path.join(ROOT, ".github", "workflows",
                             "banner-sunset.yml"), encoding="utf-8").read()
    assert 'cron: "45 12 * * *"' in text
    assert ("if: github.event_name != 'schedule' || github.repository == "
            "'Protect-South-Portland/protect-south-portland-site'") in text
    assert "python3 tools/banner_sunset.py" in text
    assert "issues: write" in text and "contents: read" in text
