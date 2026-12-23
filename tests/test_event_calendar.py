"""Pins for the event calendar lane (operator directive, 2026-12-19).

One data file, site/data/events.json, drives the Next up widget on act-now, the
compact next-up card on the homepage action callout, the calendar page, and the
generated .ics files. These tests pin the data schema, the level ladder, the
wear-green reminder, generated calendar assets, past-event filtering and the
no-JS empty state, the inline expiry enhancement, and the multi-popup calendar
script.
"""

import datetime
import html
import json
import os
import re
import subprocess
import sys
import urllib.parse
from pathlib import Path

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "tools", "build.py")
EVENTS_FILE = os.path.join(ROOT, "site", "data", "events.json")
sys.path.insert(0, os.path.join(ROOT, "tools"))

import build

EMPTY_SENTENCE = (
    "No next tank farms workshop has been announced. When one is set, we "
    "will post the date here. Wear green when you come.")
WEAR_GREEN = "Wear green when you come."


@pytest.fixture(scope="module")
def event_docs(tmp_path_factory):
    out = tmp_path_factory.mktemp("event_site_out")
    subprocess.run(
        [sys.executable, BUILD, "--today", "2026-12-19", str(out)],
        check=True, capture_output=True)
    return out


def read(docs, name):
    return open(os.path.join(str(docs), name), encoding="utf-8").read()


def build_on(tmp_path, day):
    out = tmp_path / day
    build.build(str(out), today=datetime.date.fromisoformat(day))
    return out


def test_default_build_uses_campaign_local_date_at_utc_midnight(
        tmp_path, monkeypatch):
    """At 04:20 UTC on Dec. 23 it is still Dec. 22 in South Portland.

    A UTC CI runner and an Eastern-time laptop must select the same events and
    banner for a default build. Otherwise the freshness guard rejects a valid
    tree at midnight UTC, as it did on 2026-12-23.
    """
    real_datetime = datetime

    class HostDate(datetime.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 23)

    class HostDateTime(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            value = cls(2026, 12, 23, 4, 20,
                        tzinfo=real_datetime.timezone.utc)
            return (value.astimezone(tz) if tz is not None
                    else value.replace(tzinfo=None))

    class HostDatetimeModule:
        date = HostDate
        datetime = HostDateTime
        timezone = real_datetime.timezone
        timedelta = real_datetime.timedelta

    monkeypatch.setattr(build, "datetime", HostDatetimeModule)
    out = tmp_path / "out"
    build.build(str(out))
    calendar = read(out, "assets/calendar/psp-events.ics")
    assert "air-quality-legislation-subcommittee-2026-12-22" in calendar


def event_items(page):
    return re.findall(
        r'<li class="calendar-event"[^>]*>(.*?)</li>', page, re.S)


def unfold_ics(text):
    lines = text.replace("\r\n", "\n").splitlines()
    unfolded = []
    for line in lines:
        if line[:1] in (" ", "\t") and unfolded:
            unfolded[-1] += line[1:]
        else:
            unfolded.append(line)
    return "\n".join(unfolded)


def vevents(joined):
    return re.findall(r"BEGIN:VEVENT\n(.*?)\nEND:VEVENT", joined, re.S)


def test_events_data_schema_and_level_ladder():
    raw = json.load(open(EVENTS_FILE, encoding="utf-8"))
    assert set(raw) == {"levels", "events"}
    assert set(raw["levels"]) == {"turnout", "action", "watch"}
    ranks = {}
    for key, level in raw["levels"].items():
        assert set(level) == {"rank", "label", "action"}
        assert isinstance(level["rank"], int)
        ranks[key] = level["rank"]
        assert level["label"].strip() and level["label"] != key
        assert level["action"].strip()
    assert ranks["turnout"] > ranks["action"] > ranks["watch"]

    def check_output(event, index):
        assert isinstance(event, dict), index
        for field in ("id", "start", "end", "title", "kind",
                      "encouragement", "where", "description",
                      "wear_green"):
            assert field in event, (index, field)
        assert re.fullmatch(r"[a-z0-9][a-z0-9-]*", event["id"])
        start = datetime.datetime.fromisoformat(event["start"])
        end = datetime.datetime.fromisoformat(event["end"])
        assert start.tzinfo is not None and end.tzinfo is not None
        assert start.utcoffset() in (
            datetime.timedelta(hours=-5), datetime.timedelta(hours=-4))
        assert end.utcoffset() in (
            datetime.timedelta(hours=-5), datetime.timedelta(hours=-4))
        assert end >= start
        assert event["encouragement"] in raw["levels"]
        assert isinstance(event["wear_green"], bool)
        for field in ("title", "kind", "where", "description"):
            assert isinstance(event[field], str) and event[field].strip()
            assert "\n" not in event[field]
        if "details" in event:
            assert set(event["details"]) == {"label", "url"}
            assert event["details"]["url"].startswith("https://")

    assert isinstance(raw["events"], list) and raw["events"]
    ids = [event["id"] for event in raw["events"]]
    assert len(ids) == len(set(ids))
    for index, event in enumerate(raw["events"]):
        check_output(event, index)

    by_id = {event["id"]: event for event in raw["events"]}
    assert set(by_id) == {
        "air-quality-legislation-subcommittee-2026-12-22",
        "city-council-meeting-2027-01-05",
        "maine-legislature-bill-request-2027-01-07",
    }
    subcommittee = by_id["air-quality-legislation-subcommittee-2026-12-22"]
    assert subcommittee["start"] == "2026-12-22T09:00:00-05:00"
    assert subcommittee["end"] == "2026-12-22T11:00:00-05:00"
    assert subcommittee["encouragement"] == "turnout"
    assert subcommittee["wear_green"] is True
    assert "diligentoneplatform.com" in subcommittee["details"]["url"]

    council = by_id["city-council-meeting-2027-01-05"]
    assert council["start"] == "2027-01-05T18:30:00-05:00"
    assert council["end"] == "2027-01-05T21:00:00-05:00"
    assert council["wear_green"] is True
    assert "southportland.gov" in council["details"]["url"]

    deadline = by_id["maine-legislature-bill-request-2027-01-07"]
    assert deadline["start"] == "2027-01-07T16:00:00-05:00"
    assert deadline["end"] == "2027-01-07T16:00:00-05:00"
    assert deadline["encouragement"] == "action"
    assert deadline["wear_green"] is False
    assert "legislature.maine.gov" in deadline["details"]["url"]
    assert "4:00 p.m." not in deadline["description"] or "4 p.m." in deadline["description"]


def test_event_data_validation_refuses_bad_input(tmp_path):
    good = json.load(open(EVENTS_FILE, encoding="utf-8"))

    def write(data):
        path = tmp_path / "events.json"
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return str(path)

    base = json.loads(json.dumps(good))
    path = tmp_path / "ok.json"
    path.write_text(json.dumps(base), encoding="utf-8")
    levels, events = build.load_events(str(path))
    assert len(events) == 3 and "turnout" in levels

    bad = json.loads(json.dumps(good))
    bad["events"][0]["encouragement"] = "nope"
    with pytest.raises(ValueError, match="encouragement"):
        build.load_events(write(bad))

    bad = json.loads(json.dumps(good))
    bad["events"][0]["start"] = "2026-12-22T09:00:00Z"
    with pytest.raises(ValueError, match="Eastern offset"):
        build.load_events(write(bad))

    bad = json.loads(json.dumps(good))
    del bad["events"][0]["where"]
    with pytest.raises(ValueError, match="missing where"):
        build.load_events(write(bad))

    bad = json.loads(json.dumps(good))
    bad["events"][1]["id"] = bad["events"][0]["id"]
    with pytest.raises(ValueError, match="duplicate event id"):
        build.load_events(write(bad))

    bad = json.loads(json.dumps(good))
    bad["events"][0]["wear_green"] = "yes"
    with pytest.raises(ValueError, match="wear_green"):
        build.load_events(write(bad))

    bad = json.loads(json.dumps(good))
    bad["events"][0]["end"] = "2026-12-22T08:00:00-05:00"
    with pytest.raises(ValueError, match="end is before start"):
        build.load_events(write(bad))

    with pytest.raises(ValueError, match="unknown event widget kind"):
        build.render_event_widget("bogus", [], levels)


def test_next_widget_on_act_now_shows_next_event_and_all_fields(event_docs):
    page = read(event_docs, "act-now.html")
    region = page[page.index('data-events-widget="next"'):page.index('<div class="prose">')]
    articles = re.findall(
        r'<article class="next-up__event"([^>]*)>(.*?)</article>', region, re.S)
    assert len(articles) == 3
    first_attrs, first = articles[0]
    assert " hidden" not in first_attrs
    assert 'data-event-id="air-quality-legislation-subcommittee-2026-12-22"' in first_attrs
    assert "Tuesday, Dec. 22, 2026, 9 a.m. to 11 a.m." in first
    assert "Air Quality Legislation Subcommittee" in first
    assert "City Hall Council Chambers, 25 Cottage Rd, South Portland" in first
    assert "The subcommittee reviews draft air quality legislation" in first
    assert "Come in person" in first
    assert "Come in person and speak up if you feel comfortable." in first
    assert WEAR_GREEN in first
    assert "Agenda and meeting details" in first
    assert "calendar.google.com/render?action=TEMPLATE" in first
    assert "assets/calendar/events/air-quality-legislation-subcommittee-2026-12-22.ics" in first
    assert "https://www.protectsouthportland.org/assets/calendar/events/air-quality-legislation-subcommittee-2026-12-22.ics" in first
    assert 'href="calendar.html"' in region and "See the full calendar" in region
    for attrs, body in articles[1:]:
        assert " hidden" in attrs
        assert WEAR_GREEN in body or "maine-legislature" in attrs
    assert ">turnout<" not in region and ">action<" not in region
    assert f'<div class="next-up__empty" data-events-empty hidden><p>{html.escape(EMPTY_SENTENCE)}</p></div>' in region


def test_next_widget_level_line_never_repeats_its_label(event_docs):
    """The turnout level's action sentence already contains its label, so the
    Next up widget renders the sentence once. Other levels keep both plain
    sentences so no encouragement meaning is dropped."""
    levels, events = build.load_events()
    deadline = [event for event in events
                if event["id"] == "maine-legislature-bill-request-2027-01-07"][0]
    widget = build.render_event_widget("next", [deadline], levels)
    assert '<span class="event-level__label">Write in by the date</span>' in widget
    assert ('<span class="event-action">Contact your state legislators and '
            "share your idea by the date.</span>") in widget
    page = read(event_docs, "act-now.html")
    start = page.index('data-events-widget="next"')
    first = page[start:page.index("</article>", start)]
    assert "event-level__label" not in first
    assert "Come in person and speak up if you feel comfortable." in first


def test_calendar_page_lists_every_upcoming_event_in_order(event_docs):
    page = read(event_docs, "calendar.html")
    main = page.split('<main id="content">', 1)[1].split("</main>", 1)[0]
    assert "Wear green at in-person Council meetings." in main
    items = event_items(main)
    assert len(items) == 3
    ids = re.findall(r'data-event-id="([^"]+)"', main)
    assert ids == [
        "air-quality-legislation-subcommittee-2026-12-22",
        "city-council-meeting-2027-01-05",
        "maine-legislature-bill-request-2027-01-07",
    ]
    for index, item in enumerate(items):
        assert "<time datetime=" in item
        assert "calendar.google.com/render?action=TEMPLATE" in item
        assert "Apple / download .ics" in item
        ics = re.search(r'href="(assets/calendar/events/[^"]+\.ics)"', item).group(1)
        assert ics.endswith(ids[index] + ".ics")
        assert "https://www.protectsouthportland.org/" + ics in item
        assert '<details class="cal-add">' in item
        assert "event-level__label" in item
        assert "event-action" in item
    assert WEAR_GREEN in items[0] and WEAR_GREEN in items[1]
    assert WEAR_GREEN not in items[2]
    assert "Write in by the date" in items[2]
    assert "Contact your state legislators and share your idea by the date." in items[2]
    assert "assets/calendar/psp-events.ics" in main
    assert f'<div class="next-up__empty" data-events-empty hidden><p>{html.escape(EMPTY_SENTENCE)}</p></div>' in main
    assert main.count('<details class="cal-add">') == 3


def test_homepage_compact_card_links_full_calendar_without_duplicating_act_now(event_docs):
    """The compact next-up card keeps the full calendar reachable and leaves
    the single Act now control to the callout button row below it. Before the
    2026-12-22 callout cleanup the card also carried an inline Act now link
    directly above the red Act now button, the same destination twice in one
    view."""
    page = read(event_docs, "index.html")
    main = page.split('<main id="content">', 1)[1].split("</main>", 1)[0]
    widget_start = main.index('data-events-widget="compact"')
    widget = main[widget_start:main.index('<p class="cta-row"><a class="btn btn--cta"', widget_start)]
    cards = re.findall(
        r'<div class="next-up__event"([^>]*)>(.*?)</div>', widget, re.S)
    assert len(cards) == 3
    attrs, first = cards[0]
    assert " hidden" not in attrs
    assert "Tuesday, Dec. 22, 2026, 9 a.m. to 11 a.m." in first
    assert "Air Quality Legislation Subcommittee" in first
    assert "Come in person" in first
    assert WEAR_GREEN in first
    assert '<a href="calendar.html">Full calendar</a>' in first
    assert 'href="act-now.html"' not in widget, (
        "the compact card must not repeat the callout's Act now button")
    for attrs, body in cards[1:]:
        assert " hidden" in attrs
    assert WEAR_GREEN not in cards[2][1]
    nav = page[page.index('<nav class="main-nav"'):page.index("</nav>")]
    assert "calendar.html" not in nav, "no new nav item: six items plus Act now"
    assert '<section class="hero">' in page
    assert 'id="start-here"' in page


def test_each_level_renders_plain_words_never_its_key(tmp_path, monkeypatch):
    data = {
        "levels": {
            "turnout": {"rank": 3, "label": "Come in person",
                        "action": "Join neighbors at the meeting."},
            "action": {"rank": 2, "label": "Write in by the date",
                       "action": "Write to your legislators before the date."},
            "watch": {"rank": 1, "label": "Watch and follow",
                      "action": "Follow the discussion from home."},
        },
        "events": [
            {
                "id": "turnout-test",
                "start": "2027-02-01T18:00:00-05:00",
                "end": "2027-02-01T20:00:00-05:00",
                "title": "Turnout test meeting",
                "kind": "Council meeting",
                "encouragement": "turnout",
                "where": "City Hall",
                "description": "A turnout test event.",
                "wear_green": True,
            },
            {
                "id": "action-test",
                "start": "2027-02-02T10:00:00-05:00",
                "end": "2027-02-02T10:00:00-05:00",
                "title": "Action test deadline",
                "kind": "Legislative deadline",
                "encouragement": "action",
                "where": "Augusta",
                "description": "An action test event.",
                "wear_green": False,
            },
            {
                "id": "watch-test",
                "start": "2027-02-03T12:00:00-05:00",
                "end": "2027-02-03T13:00:00-05:00",
                "title": "Watch test session",
                "kind": "Community event",
                "encouragement": "watch",
                "where": "Online",
                "description": "A watch test event.",
                "wear_green": False,
            },
        ],
    }
    path = tmp_path / "events.json"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    monkeypatch.setattr(build, "EVENTS_FILE", str(path))
    out = tmp_path / "out"
    build.build(str(out), today=datetime.date(2027, 1, 31))
    page = read(out, "calendar.html")
    for label in ("Come in person", "Write in by the date", "Watch and follow"):
        assert f'<span class="event-level__label">{label}</span>' in page
    for action in ("Join neighbors at the meeting.",
                   "Write to your legislators before the date.",
                   "Follow the discussion from home."):
        assert action in page
    for key in ('data-level="turnout"', '>turnout<', '>action<', '>watch<'):
        assert key not in page
    items = event_items(page)
    assert WEAR_GREEN in items[0]
    assert WEAR_GREEN not in items[1] and WEAR_GREEN not in items[2]


def test_past_events_filtered_by_build_date_and_next_promoted(tmp_path):
    out = build_on(tmp_path, "2026-12-22")
    act = read(out, "act-now.html")
    assert 'data-event-id="air-quality-legislation-subcommittee-2026-12-22"' in act
    first = re.search(r'<article class="next-up__event"([^>]*)>', act)
    assert " hidden" not in first.group(1)
    assert "air-quality-legislation-subcommittee-2026-12-22" in first.group(1)

    out = build_on(tmp_path, "2026-12-23")
    act = read(out, "act-now.html")
    calendar = read(out, "calendar.html")
    index = read(out, "index.html")
    assert "air-quality-legislation-subcommittee-2026-12-22" not in act
    assert "air-quality-legislation-subcommittee-2026-12-22" not in calendar
    assert "air-quality-legislation-subcommittee-2026-12-22" not in index
    first = re.search(r'<article class="next-up__event"([^>]*)>', act)
    assert " hidden" not in first.group(1)
    assert "city-council-meeting-2027-01-05" in first.group(1)
    assert re.findall(r'data-event-id="([^"]+)"', calendar) == [
        "city-council-meeting-2027-01-05",
        "maine-legislature-bill-request-2027-01-07",
    ]
    events_dir = os.path.join(str(out), "assets", "calendar", "events")
    assert sorted(os.listdir(events_dir)) == [
        "city-council-meeting-2027-01-05.ics",
        "maine-legislature-bill-request-2027-01-07.ics",
    ]
    feed = open(os.path.join(str(out), "assets", "calendar", "psp-events.ics"),
                encoding="utf-8").read()
    assert "air-quality-legislation-subcommittee-2026-12-22" not in feed
    assert len(vevents(unfold_ics(feed))) == 2

    out = build_on(tmp_path, "2027-01-06")
    act = read(out, "act-now.html")
    calendar = read(out, "calendar.html")
    assert "city-council-meeting-2027-01-05" not in act
    assert re.findall(r'data-event-id="([^"]+)"', calendar) == [
        "maine-legislature-bill-request-2027-01-07",
    ]
    assert WEAR_GREEN not in act[act.index("data-event-id=\"maine-legislature"):act.index("data-event-id=\"maine-legislature") + 4000].split("cal-add")[0]


def test_no_upcoming_event_renders_honest_empty_state_without_javascript(tmp_path):
    out = build_on(tmp_path, "2027-01-08")
    for name in ("act-now.html", "index.html", "calendar.html"):
        page = read(out, name)
        assert "data-event-id=" not in page, name
        assert '<details class="cal-add">' not in page, name
        assert ('<div class="next-up__empty" data-events-empty>'
                f'<p>{html.escape(EMPTY_SENTENCE)}</p>') in page, name
        assert not re.search(r'<div class="next-up__empty" data-events-empty hidden', page), name
    index = read(out, "index.html")
    compact = index[index.index('data-events-widget="compact"'):index.index('<p class="cta-row"><a class="btn btn--cta"')]
    assert '<a href="calendar.html">Full calendar</a>' in compact
    assert 'href="act-now.html"' not in compact, (
        "the empty compact card also leaves Act now to the button row")
    calendar = read(out, "calendar.html")
    assert '<ol class="calendar-list__items" data-events-list></ol>' in calendar
    assert "assets/calendar/psp-events.ics" not in calendar
    events_dir = os.path.join(str(out), "assets", "calendar", "events")
    assert os.listdir(events_dir) == []
    feed = open(os.path.join(str(out), "assets", "calendar", "psp-events.ics"),
                encoding="utf-8").read()
    assert "BEGIN:VCALENDAR" in feed and "BEGIN:VEVENT" not in feed


def test_inline_expiry_enhancement_hides_expired_and_promotes_next(event_docs):
    for name in ("act-now.html", "index.html", "calendar.html"):
        page = read(event_docs, name)
        assert "var now = new Date();" in page, name
        assert "getAttribute('data-event-end')" in page, name
        assert "new Date(end) < now" in page, name
        assert "items[i].hidden = true" in page, name
        assert "querySelectorAll('[data-events-widget]')" in page, name
        assert "candidate.hidden = false" in page, name
        assert "empty.hidden = shown !== null" in page, name
        assert "for (var p = 0; p < pops.length; p++)" in page, name
        # no dependency, no network call, no storage
        assert "http" not in page[page.index("var now = new Date();"):page.index("})();", page.index("var now = new Date();"))]
        assert "fetch(" not in page and "localStorage" not in page
    # server-rendered without JavaScript: the first event and the full list are in bytes
    act = read(event_docs, "act-now.html")
    assert re.search(r'<article class="next-up__event" data-event', act)
    calendar = read(event_docs, "calendar.html")
    assert len(event_items(calendar)) == 3


def test_multi_popup_calendar_script_wires_every_cal_add(event_docs):
    for name in ("act-now.html", "calendar.html"):
        page = read(event_docs, name)
        assert page.count('<details class="cal-add">') >= 2
        assert "var pops = document.querySelectorAll('.cal-add');" in page
        assert "var details = document.querySelector('.cal-add');" not in page
        assert page.count("var pops = document.querySelectorAll('.cal-add');") == 1
        assert "pops[p].contains(event.target)" in page
        assert "event.key !== 'Escape'" in page
        assert "summary.focus()" in page
        assert "pop.querySelector('.cal-add__close')" in page
        assert "pops[r].open = false" in page
        # each popup carries the native details menu with all three paths
        blocks = re.findall(r'<details class="cal-add">(.*?)</details>', page, re.S)
        for block in blocks:
            assert '<summary class="btn btn--light">Add to Calendar</summary>' in block
            assert "calendar.google.com/render?action=TEMPLATE" in block
            assert "Apple / download .ics" in block
            assert "Copy this link into your calendar app." in block
            assert 'class="cal-add__close"' in block


def test_google_calendar_links_carry_local_time_as_utc_and_wear_green(event_docs):
    page = read(event_docs, "calendar.html")
    links = re.findall(r'href="(https://calendar\.google\.com/[^"]+)"', page)
    assert len(links) == 3
    parsed = {}
    for raw in links:
        url = urllib.parse.urlparse(html.unescape(raw))
        query = urllib.parse.parse_qs(url.query)
        parsed[query["text"][0]] = query
    dec22 = parsed["Air Quality Legislation Subcommittee"]
    assert dec22["dates"] == ["20261222T140000Z/20261222T160000Z"]
    assert "Wear green when you come." in dec22["details"][0]
    assert "City Hall Council Chambers" in dec22["location"][0]
    jan5 = parsed["City Council Meeting"]
    assert jan5["dates"] == ["20270105T233000Z/20270106T020000Z"]
    assert "Wear green when you come." in jan5["details"][0]
    deadline = parsed["Maine Legislature bill request deadline"]
    assert deadline["dates"] == ["20270107T210000Z/20270107T210000Z"]
    assert "Wear green when you come." not in deadline["details"][0]
    assert "Maine Legislature bill request deadline" in parsed


def test_generated_ics_files_and_combined_feed_content(event_docs):
    events_dir = os.path.join(str(event_docs), "assets", "calendar", "events")
    files = sorted(os.listdir(events_dir))
    assert files == [
        "air-quality-legislation-subcommittee-2026-12-22.ics",
        "city-council-meeting-2027-01-05.ics",
        "maine-legislature-bill-request-2027-01-07.ics",
    ]
    dec22 = unfold_ics(open(os.path.join(events_dir, files[0]), encoding="utf-8").read())
    assert "BEGIN:VTIMEZONE" in dec22 and "TZID:America/New_York" in dec22
    ev = vevents(dec22)[0]
    assert "UID:air-quality-legislation-subcommittee-2026-12-22@protectsouthportland.org" in ev
    assert "DTSTART;TZID=America/New_York:20261222T090000" in ev
    assert "DTEND;TZID=America/New_York:20261222T110000" in ev
    assert "SUMMARY:Air Quality Legislation Subcommittee" in ev
    assert "LOCATION:City Hall Council Chambers" in ev
    assert "DESCRIPTION:" in ev and WEAR_GREEN in ev
    assert "URL:https://southportland-gov.community.diligentoneplatform.com/" in ev

    jan5 = unfold_ics(open(os.path.join(events_dir, files[1]), encoding="utf-8").read())
    ev = vevents(jan5)[0]
    assert "DTSTART;TZID=America/New_York:20270105T183000" in ev
    assert "DTEND;TZID=America/New_York:20270105T210000" in ev
    assert WEAR_GREEN in ev

    deadline = unfold_ics(open(os.path.join(events_dir, files[2]), encoding="utf-8").read())
    ev = vevents(deadline)[0]
    assert "DTSTART;TZID=America/New_York:20270107T160000" in ev
    assert "DURATION:PT0S" in ev
    assert WEAR_GREEN not in ev
    assert "Revisor of Statutes" in ev

    for name in files + ["../psp-events.ics"]:
        path = os.path.join(events_dir, name)
        raw = open(path, "rb").read()
        assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
    feed = unfold_ics(open(os.path.join(str(event_docs), "assets", "calendar",
                                        "psp-events.ics"), encoding="utf-8").read())
    assert "BEGIN:VCALENDAR" in feed and "END:VCALENDAR" in feed
    events = vevents(feed)
    assert len(events) == 3
    assert [re.search(r"UID:([^@]+)", ev).group(1) for ev in events] == [
        "air-quality-legislation-subcommittee-2026-12-22",
        "city-council-meeting-2027-01-05",
        "maine-legislature-bill-request-2027-01-07",
    ]
    old = open(os.path.join(str(event_docs), "assets", "calendar",
                            "city-council-workshop-2026-12-01.ics"), "rb").read()
    source = open(os.path.join(ROOT, "site", "assets", "calendar",
                                "city-council-workshop-2026-12-01.ics"), "rb").read()
    assert old == source, "the Dec. 1 ICS asset stays untouched"
