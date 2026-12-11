"""The content and date guards must fail when the copy fails.

Every rule is proven twice: once against a fixture tree seeded with the
defect, and once against a seeded copy of the real docs/ tree using the real
committed rule data. A guard that cannot fail is not a guard.
"""
import datetime
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARD = os.path.join(ROOT, "tools", "guard_content.py")
REAL_DATA = os.path.join(ROOT, "tools", "guard_data")
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "guard")
DATA = os.path.join(FIXTURES, "data")
RELEASE_DATE = "2026-12-05"


def run_guard(tree, today, data=DATA):
    return subprocess.run(
        [sys.executable, GUARD, "--tree", str(tree), "--data", str(data),
         "--today", today],
        capture_output=True, text=True)


def output(result):
    return result.stdout + result.stderr


def assert_rule_fires(result, rule, *needles):
    text = output(result)
    assert result.returncode == 1, text
    assert rule in text, text
    for needle in needles:
        assert needle in text, text


def test_good_fixture_passes():
    result = run_guard(os.path.join(FIXTURES, "good"), RELEASE_DATE)
    assert result.returncode == 0, output(result)


def test_bad_retired_phrase_fails():
    result = run_guard(os.path.join(FIXTURES, "bad_retired"), RELEASE_DATE)
    assert_rule_fires(result, "retired_phrases", "index.html", "weighing",
                      "2026-12-05")


def test_bad_dated_claim_fails_after_its_expiry():
    result = run_guard(os.path.join(FIXTURES, "bad_dated"), RELEASE_DATE)
    assert_rule_fires(result, "dated_claims", "index.html",
                      "Dec. 1 at 6:30 p.m.", "2026-12-02")


def test_bad_contact_fails_as_current_seat_and_as_mailto_cc():
    result = run_guard(os.path.join(FIXTURES, "bad_contacts"), "2026-12-07")
    assert_rule_fires(result, "contacts", "contact.html",
                      "rcoleman@southportland.gov", "District 2",
                      "current District 2 seat", "mailto cc")


def test_historical_contact_row_passes_after_the_term():
    """A row that says 'through Dec. 6' or 'served through' is a dated record,
    not a current seat. It stays correct after the term and must not force a
    release on the transition day."""
    result = run_guard(os.path.join(FIXTURES, "contacts_historical"),
                       "2026-12-07")
    assert result.returncode == 0, output(result)


def test_real_act_now_row_passes_after_the_term():
    result = run_guard(os.path.join(ROOT, "docs"), "2026-12-07",
                       data=REAL_DATA)
    assert result.returncode == 0, output(result)


def test_real_act_now_row_fails_without_its_history_marker(tmp_path):
    """The 2026-12-07 check stays meaningful: a past seat named without its
    self-dating phrase is read as the current seat again.

    2026-12-10: the live roster no longer carries the Coleman row, so the
    copied tree is given that row first and the marker is then removed. The
    guard's subject is the marker, not the page's current copy, and pinning
    it to a seat the site has retired would fail on the day the seat turned
    over for reasons that have nothing to do with the rule.
    """
    tree = tmp_path / "docs"
    shutil.copytree(os.path.join(ROOT, "docs"), tree)
    act_now = tree / "act-now.html"
    text = act_now.read_text(encoding="utf-8")
    historical = text.replace(
        '<li>Ellen Clancy (District 2): <a href="mailto:eclancy@southportland.gov">eclancy@southportland.gov</a></li>',
        '<li>Rachael Coleman (District 2, through Dec. 6): <a href="mailto:rcoleman@southportland.gov">rcoleman@southportland.gov</a></li>', 1)
    assert historical != text
    act_now.write_text(historical, encoding="utf-8")
    assert run_guard(tree, "2026-12-07", data=REAL_DATA).returncode == 0, (
        "the historical row still fails before the marker is removed")
    changed = historical.replace("(District 2, through Dec. 6)", "(District 2)", 1)
    assert changed != historical
    act_now.write_text(changed, encoding="utf-8")
    result = run_guard(tree, "2026-12-07", data=REAL_DATA)
    body = output(result)
    assert result.returncode == 1, body
    assert "contacts [district-2-coleman]" in body, body
    assert "act-now.html" in body, body
    assert "current District 2 seat" in body, body


def test_bad_shared_block_drift_fails():
    result = run_guard(os.path.join(FIXTURES, "bad_shared_drift"), RELEASE_DATE)
    assert_rule_fires(result, "shared_blocks", "four-asks", "campaign.html",
                      "differs")


def test_bad_shared_block_dropped_fails():
    result = run_guard(os.path.join(FIXTURES, "bad_shared_dropped"), RELEASE_DATE)
    assert_rule_fires(result, "shared_blocks", "four-asks", "campaign.html",
                      "missing")


def test_committed_docs_pass_at_the_release_date():
    """The real tree is the gate: every push runs the committed rule data over
    the committed docs/ tree at the release date. A finding here is a copy
    problem or a data expiry that needs moving, never a test bug."""
    result = run_guard(os.path.join(ROOT, "docs"), RELEASE_DATE, data=REAL_DATA)
    assert result.returncode == 0, output(result)


def test_real_seeds_bite_on_a_seeded_copy(tmp_path):
    tree = tmp_path / "docs"
    shutil.copytree(os.path.join(ROOT, "docs"), tree)
    index = tree / "index.html"
    index.write_text(index.read_text(encoding="utf-8").replace(
        "</main>",
        "<p>The council is weighing its options.</p>\n"
        "<p>Join us Dec. 1 at 6:30 p.m.</p>\n</main>", 1), encoding="utf-8")
    (tree / "seeded-contact.html").write_text(
        '<a href="mailto:citycouncil@southportland.gov'
        '?cc=rcoleman%40southportland.gov">seeded cc</a>', encoding="utf-8")
    result = run_guard(tree, "2026-12-07", data=REAL_DATA)
    text = output(result)
    assert result.returncode == 1, text
    assert "retired_phrases [weighing]" in text, text
    assert "dated_claims [dec1-workshop-time]" in text, text
    assert "contacts [district-2-coleman]" in text, text
    assert "mailto cc" in text, text


def test_real_shared_block_drift_bites(tmp_path):
    tree = tmp_path / "docs"
    shutil.copytree(os.path.join(ROOT, "docs"), tree)
    index = tree / "index.html"
    text = index.read_text(encoding="utf-8")
    changed = text.replace(
        "the strictest health-based limits the city can set",
        "the strictest limits", 1)
    assert changed != text
    index.write_text(changed, encoding="utf-8")
    result = run_guard(tree, RELEASE_DATE, data=REAL_DATA)
    assert_rule_fires(result, "shared_blocks", "four-asks-action-block",
                      "index.html", "tank-farms.html")


def test_missing_rule_data_is_a_loud_config_error(tmp_path):
    result = run_guard(os.path.join(FIXTURES, "good"), RELEASE_DATE,
                       data=str(tmp_path))
    text = output(result)
    assert result.returncode == 2, text
    assert "config error" in text, text
    assert "retired_phrases.json" in text, text


def test_malformed_today_is_a_loud_config_error():
    result = run_guard(os.path.join(FIXTURES, "good"), "the fifth")
    text = output(result)
    assert result.returncode == 2, text
    assert "--today" in text, text


def test_release_date_is_a_real_date():
    """Guards the pin itself: a typo in the release date should fail here."""
    datetime.date.fromisoformat(RELEASE_DATE)
