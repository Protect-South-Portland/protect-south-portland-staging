"""Pins for the three persona pages and the "For..." nav entry.

The operator's ruling of 2026-12-08 (relayed by lane thr_tf8zuywpur) confirmed
the reader list as the impacted resident (07), the press (04) and the
legislator or councilor (03), and directed real landing pages with a
persona-named nav entry. These pins hold that shape:

- the "For..." dropdown carries exactly the three readers, in order, and the
  item lands on for-residents.html, the campaign's most important reader;
- the residents page keeps persona 07's discipline: acknowledgment before the
  report action, no story request (the page serves a reader, it does not
  collect from one), no donation ask, no health-advice promise, and the
  "report every time" sentence the persona relies on;
- the press page answers ledger #20 with the volunteer inbox and says the
  named-spokesperson slot is open, in copy, rather than inventing a contact;
- the officials page carries the findable-under-its-own-name material list
  from persona 03;
- the four serving pages carry their one cross-link line each.
"""

import os
import re
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "tools", "build.py")


@pytest.fixture(scope="module")
def docs(tmp_path_factory):
    out = tmp_path_factory.mktemp("site_out")
    subprocess.run([sys.executable, BUILD, str(out)], check=True,
                   capture_output=True)
    return out


def read(docs, name):
    return open(os.path.join(docs, name), encoding="utf-8").read()


def main_of(page):
    return page.split('<main id="content">', 1)[1].split("</main>", 1)[0]


def test_for_menu_carries_exactly_the_three_readers(docs):
    nav = re.search(r'<nav class="main-nav".*?</nav>',
                    read(docs, "index.html"), re.S).group(0)
    menu = re.search(
        r'<a href="for-residents\.html"[^>]*>For&hellip;</a>'
        r'\s*<ul class="submenu">(.*?)</ul>', nav, re.S)
    assert menu, "the For... menu is missing from the nav"
    items = re.findall(r'href="([^"]+)">([^<]+)</a>', menu.group(1))
    assert items == [
        ("for-residents.html", "For residents"),
        ("press.html", "For press"),
        ("for-officials.html", "For officials"),
    ], items
    # 05 is the anti-persona and 06 is internal: neither is ever courted, so
    # the menu names nobody else
    for gone in ("for-industry.html", "for-volunteers.html"):
        assert gone not in menu.group(1)


def test_residents_page_acknowledges_before_it_asks(docs):
    page = main_of(read(docs, "for-residents.html"))
    acknowledgment = page.index("describing this smell")
    ask = page.index("REPORT AN ODOR")
    assert acknowledgment < ask, (
        "persona 07: the acknowledgment must land before the report action")
    assert "Report every time, not only the worst time." in page
    # the acknowledgment survives as one sentence: it does not become
    # solidarity prose that delays the action
    lede = re.search(r'<p class="lede">(.*?)</p>', page, re.S).group(1)
    assert lede.count(".") <= 2, lede


def test_residents_page_must_not_become_intake_or_sell(docs):
    """Persona 07's must-not list, held on the real page: no story request
    (the overlap with the spoken-comment archive is exactly where a
    distressed reader becomes raw material), no donation ask above or below
    the help, no reassurance a resident's body could be wrong."""
    text = re.sub(r"<[^>]+>", " ", main_of(read(docs, "for-residents.html")))
    text = re.sub(r"\s+", " ", text)
    for tell in ("share your experience", "share your story",
                 "we want to hear", "your story matters"):
        assert tell.lower() not in text.lower(), tell
    assert "donate" not in text.lower()
    assert "within guidelines" not in text.lower()
    assert "not imagining" in text


def test_residents_page_promises_nothing_medical(docs):
    text = re.sub(r"\s+", " ",
                  re.sub(r"<[^>]+>", " ", main_of(read(docs, "for-residents.html"))))
    assert "not health advice" in text
    assert "your doctor" in text
    # persona 07: the 911 threshold is the city's own wording, from the form
    assert "call 911" in text


def test_press_page_answers_ledger_20_and_names_the_gap(docs):
    page = main_of(read(docs, "press.html"))
    # the grab-and-go grid from persona 04, into pages that build
    for href in ("tank-farms.html", "dec-1-workshop.html", "videos.html",
                 "tank-farms.html#reference-documents"):
        assert href in page, href
    # the one real contact is the volunteer inbox; no spokesperson invented
    assert "protectsouthportland@gmail.com" in page
    assert "named-spokesperson slot is still open" in page
    # where the site has no content, the page says so; it does not invent it
    assert "not published yet" in page
    # persona 04's withholding rule: nothing speculation-shaped
    assert "speculat" not in page


def test_officials_page_carries_the_findable_material(docs):
    page = main_of(read(docs, "for-officials.html"))
    # persona 03: the specific material, findable by name, in one or two clicks
    for href in ("tank-farms.html#where-things-stand", "toolkit.html",
                 "dec-1-workshop.html", "contact.html",
                 "tank-farms.html#reference-documents"):
        assert href in page, href
    assert "repeat in public" in page
    assert "citing" in page


def test_the_serving_pages_carry_their_cross_links(docs):
    tf = read(docs, "tank-farms.html")
    assert 'href="press.html"' in tf, "the media coverage area must link press"
    assert 'href="for-officials.html"' in tf, "the campaign page must link officials"
    assert 'href="for-officials.html"' in read(docs, "act-now.html")
    for name in ("report-an-odor.html", "share-your-story.html"):
        assert 'href="for-residents.html"' in read(docs, name), name
    # the press link sits in the media coverage section, as the ruling places it
    coverage = tf[tf.index('id="media-coverage"'):]
    assert 'href="press.html"' in coverage
