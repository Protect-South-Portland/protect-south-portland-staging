"""The production canary's checks, proven without the network.

evaluate_page is the pure half: status, committed title, retired copy, and
expired claims. send_ntfy is exercised against a fake opener so the ntfy
contract (JSON to the base URL, topic in the body) is pinned without a POST.
"""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import canary
import guard_content

DATA = os.path.join(ROOT, "tests", "fixtures", "guard", "data")
TODAY = __import__("datetime").date(2026, 12, 5)


@pytest.fixture(scope="module")
def rules():
    return guard_content.load_rules(DATA)


def page(title="Good title", body="<p>Nothing retired here.</p>"):
    return f"<html><head><title>{title}</title></head><body>{body}</body></html>"


def test_clean_page_produces_no_findings(rules):
    findings = canary.evaluate_page(
        "index.html", page(), 200, "Good title", rules, TODAY)
    assert findings == []


def test_http_status_is_a_finding(rules):
    findings = canary.evaluate_page(
        "index.html", page(), 500, "Good title", rules, TODAY)
    assert [found.rule for found in findings] == ["http"]
    assert "500" in str(findings[0])


def test_title_mismatch_is_a_finding(rules):
    findings = canary.evaluate_page(
        "index.html", page("Drifted title"), 200, "Good title", rules, TODAY)
    assert [found.rule for found in findings] == ["title"]
    assert "Drifted title" in str(findings[0])


def test_missing_title_is_a_finding(rules):
    findings = canary.evaluate_page(
        "index.html", "<html><body>no title</body></html>", 200,
        "Good title", rules, TODAY)
    assert [found.rule for found in findings] == ["title"]
    assert "(missing)" in str(findings[0])


def test_retired_copy_on_the_live_page_is_a_finding(rules):
    findings = canary.evaluate_page(
        "index.html", page(body="<p>The council is weighing its options.</p>"),
        200, "Good title", rules, TODAY)
    assert [found.rule for found in findings] == ["retired_phrases"]


def test_expired_claim_on_the_live_page_is_a_finding(rules):
    findings = canary.evaluate_page(
        "index.html", page(body="<p>Join us Dec. 1 at 6:30 p.m.</p>"),
        200, "Good title", rules, TODAY)
    assert [found.rule for found in findings] == ["dated_claims"]


def test_fetch_error_is_a_finding(rules):
    findings = canary.evaluate_page(
        "index.html", "", None, "Good title", rules, TODAY,
        error="timed out")
    assert [found.rule for found in findings] == ["fetch"]
    assert "timed out" in str(findings[0])


def test_ntfy_server_must_be_a_base_url():
    assert canary.check_server("https://ntfy.sh") == "https://ntfy.sh"
    assert canary.check_server("https://ntfy.sh/") == "https://ntfy.sh"
    with pytest.raises(guard_content.ConfigError):
        canary.check_server("https://ntfy.sh/psp-alerts")


def test_send_ntfy_posts_json_to_the_base_url(monkeypatch):
    calls = []

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(request, timeout=None):
        calls.append(request)
        return FakeResponse()

    monkeypatch.setattr(canary.urllib.request, "urlopen", fake_urlopen)
    canary.send_ntfy("psp-alerts", {"title": "test", "message": "hello"},
                     "https://ntfy.sh")
    assert len(calls) == 1
    assert calls[0].full_url == "https://ntfy.sh"
    body = json.loads(calls[0].data.decode("utf-8"))
    assert body["topic"] == "psp-alerts"
    assert body["message"] == "hello"


def test_missing_topic_fails_before_any_fetch(monkeypatch, capsys):
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    assert canary.main(["--page", "index.html"]) == 2
    assert "NTFY_TOPIC" in capsys.readouterr().err


def test_dry_run_with_a_failure_sends_nothing(monkeypatch, capsys):
    monkeypatch.setattr(canary, "fetch", lambda url, timeout: (500, "boom"))
    sent = []
    monkeypatch.setattr(canary, "send_ntfy", lambda *a, **k: sent.append(a))
    assert canary.main(["--page", "index.html", "--dry-run"]) == 1
    assert sent == []
    assert "dry run, no notification sent" in capsys.readouterr().out


def test_a_topic_shaped_server_is_a_loud_config_error(monkeypatch, capsys):
    monkeypatch.setattr(canary, "fetch", lambda url, timeout: (500, "boom"))
    monkeypatch.setenv("NTFY_SERVER", "https://ntfy.sh/psp-alerts")
    assert canary.main(["--page", "index.html", "--dry-run"]) == 2
    assert "base URL" in capsys.readouterr().err
