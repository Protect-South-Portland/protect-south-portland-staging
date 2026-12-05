"""Pins for the videos page (staging feedback issue #28).

The operator asked for a page of the city's own meeting recordings: newest
first, the newest one embedded, the rest as dated Vimeo links, with keyword
lines so dates and topics are readable before any filter UI exists.

These pins are written against the page's own data. The Vimeo ids are the
eight meetings the page shipped with, so a typo in a link, a stray embed, or
a reordering fails here without any HTTP call.
"""

import os
import re
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "tools", "build.py")
SOURCE = os.path.join(ROOT, "site", "pages", "videos.html")

# date, type, Vimeo id: the page's own list, newest first.
MEETINGS = (
    ("2026-12-01", "Council", "1252093041"),
    ("2026-11-17", "Council", "1248000500"),
    ("2026-11-12", "Council", "1246623763"),
    ("2026-11-05", "Council", "1244394571"),
    ("2026-10-27", "Council", "1240326356"),
    ("2026-10-13", "Council", "1235910487"),
    ("2026-09-15", "Council", "1227393556"),
    ("2026-09-08", "Workshop", "1225318380"),
)

NEWEST_ID = MEETINGS[0][2]
DEC1_JUMP = "https://vimeo.com/1252093041#t=5665"


@pytest.fixture(scope="module")
def docs(tmp_path_factory):
    out = tmp_path_factory.mktemp("site_out")
    subprocess.run([sys.executable, BUILD, str(out)], check=True, capture_output=True)
    return out


def read(docs, name):
    return open(os.path.join(docs, name), encoding="utf-8").read()


def main_of(page):
    return page.split('<main id="content">', 1)[1].split("</main>", 1)[0]


def meeting_items(page):
    """The <li class="meeting"> blocks of the page's list, in order."""
    listing = re.search(
        r'<ol class="meeting-list">(.*?)</ol>', main_of(page), re.S)
    assert listing, "videos.html carries no <ol class=\"meeting-list\">"
    return re.findall(r'<li class="meeting">(.*?)</li>', listing.group(1), re.S)


def test_page_builds_with_title_description_and_one_h1(docs):
    page = read(docs, "videos.html")
    title = re.search(r"<title>(.*?)</title>", page, re.S).group(1).strip()
    desc = re.search(
        r'<meta name="description" content="([^"]*)"', page).group(1).strip()
    assert title and "Protect South Portland" in title, title
    assert desc, "videos.html needs a description"
    h1s = re.findall(r"<h1[^>]*>(.*?)</h1>", page, re.S)
    assert len(h1s) == 1, h1s
    assert "meeting" in re.sub(r"<[^>]+>", "", h1s[0]).lower()


def test_entries_run_newest_first_in_the_rendered_text(docs):
    items = meeting_items(read(docs, "videos.html"))
    assert len(items) == len(MEETINGS), len(items)
    dates = []
    for item in items:
        match = re.search(r'<time datetime="([\d-]+)">(.*?)</time>', item, re.S)
        assert match, item[:80]
        stamps = re.findall(r'datetime="([\d-]+)"', item)
        assert stamps == [match.group(1)], "one date per entry"
        dates.append(match.group(1))
    assert dates == [m[0] for m in MEETINGS], dates
    assert dates == sorted(dates, reverse=True), "list is not newest first"

    # the visible date strings must appear in the same order as the data,
    # so the reader's order and the markup's order cannot drift apart.
    text = " ".join(re.sub(r"<[^>]+>", " ", read(docs, "videos.html")).split())
    positions = []
    for date, _, _ in MEETINGS:
        visible = re.search(
            r'<time datetime="%s">(.*?)</time>' % date, read(docs, "videos.html"), re.S
        ).group(1)
        visible = " ".join(visible.split())
        at = text.find(visible)
        assert at != -1, visible
        positions.append(at)
    assert positions == sorted(positions), "visible dates are out of order"


def test_every_vimeo_id_is_one_of_the_listed_meetings(docs):
    page = read(docs, "videos.html")
    ids = re.findall(r"https://(?:player\.)?vimeo\.com/(?:video/)?(\d+)", page)
    assert ids, "videos.html carries no Vimeo ids"
    assert set(ids) == {m[2] for m in MEETINGS}, sorted(set(ids))
    assert len(set(ids)) == len(MEETINGS), "every meeting appears exactly once"


def test_newest_meeting_is_the_only_embed_and_it_is_lazy(docs):
    items = meeting_items(read(docs, "videos.html"))
    iframes = re.findall(r"<iframe[^>]*>", read(docs, "videos.html"))
    assert len(iframes) == 1, iframes
    iframe = iframes[0]
    assert NEWEST_ID in iframe
    assert 'src="https://player.vimeo.com/video/%s?dnt=1"' % NEWEST_ID in iframe, iframe
    assert 'loading="lazy"' in iframe, iframe
    assert re.search(r'title="[^"]+"', iframe), "the embed needs a title"
    assert NEWEST_ID in items[0], "the embed belongs to the newest entry"
    for item in items[1:]:
        assert "<iframe" not in item, "only the newest meeting is embedded"


def test_dec_1_jump_link_is_exact(docs):
    assert ('href="%s"' % DEC1_JUMP) in read(docs, "videos.html")


def test_page_ships_no_script_and_no_other_host(docs):
    source = open(SOURCE, encoding="utf-8").read()
    assert "<script" not in source, "the videos page ships static markup only"
    main = main_of(read(docs, "videos.html"))
    assert "<script" not in main, "no page-authored script in the main landmark"
    hosts = set(re.findall(r"https?://([^/\"?#]+)", main))
    assert hosts == {"vimeo.com", "player.vimeo.com"}, hosts


def test_act_now_links_the_videos_page(docs):
    act = read(docs, "act-now.html")
    assert 'href="videos.html"' in act
    assert "Watch the meetings" in act
