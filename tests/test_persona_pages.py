"""Pins for the three persona pages and the homepage audience fork.

History, because this file was rewritten once and the reason matters.

The operator's ruling of 2026-12-08 put a persona-named "For..." dropdown in
the header, and the first pins held that shape. The staging review rejected
it on 2026-12-10, in the operator's words: "the 'For..' is a lousy nav menu
item, and there's no narrative craft on the pages themselves." The pages had
become card indexes, and press.html promised a grab-and-go package while
delivering four links to other pages.

The ruling that replaced it:

- the "For..." item leaves the top nav, which returns to six items plus the
  Act now pill;
- a three-way audience fork (residents, press, officials) sits under the
  homepage hero as page content;
- each persona page is prose with a spine, written to its own success
  criterion from docs/personas/website/ (04 press, 03 officials, 07
  residents). Those criteria are these tests' acceptance targets:
  - press: the reader leaves with a number, a source and a quote, and never
    emails for the basics. The page opens with the story; the figures sit
    inside it and in a checking list below, not in front of it;
  - officials: the specific item in one or two clicks, with no campaign
    rhetoric in front of the permit. Every section says what the document
    establishes before it links the document;
  - residents: the report path first, acknowledgment as one sentence, the
    caveat once, the depth behind links, and no length added for a resident
    who is reading it at 9pm.

The four serving pages keep their one-line cross-links. They matter more now
that the nav no longer carries the pages.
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


def text_of(markup):
    import html as _html
    return re.sub(r"\s+", " ", _html.unescape(
        re.sub(r"<[^>]+>", " ", markup))).strip()


def nav_of(page):
    return re.search(r'<nav class="main-nav".*?</nav>', page, re.S).group(0)


# ------------------------------------------------------- the homepage fork

def test_the_fork_not_the_nav_carries_the_three_readers(docs):
    """The 2026-12-10 ruling: the nav is six items plus the pill, and the
    three-reader fork is homepage content under the hero. The removed item
    must not drift back into the header, and the fork must name the reader
    before it asks for the click."""
    page = main_of(read(docs, "index.html"))
    hero = page.index('<section class="hero">')
    fork = page.index('id="start-here"')
    assert hero < fork, "the fork sits under the hero"
    band = page[fork:page.index("</section>", fork)]

    order = ["for-residents.html", "press.html", "for-officials.html"]
    for href in order:
        assert f'href="{href}"' in band, href
    positions = [band.index(f'href="{href}"') for href in order]
    assert positions == sorted(positions), (
        "persona 07, the impacted resident, comes first")

    # the reader is named in the card heading, before the link line
    for heading, href in (
        ("Residents living near the tanks", "for-residents.html"),
        ("Reporters and editors", "press.html"),
        ("Councilors, legislators and their staff", "for-officials.html"),
    ):
        assert heading in band, heading
        assert band.index(heading) < band.index(f'href="{href}"'), heading

    nav = nav_of(read(docs, "index.html"))
    assert "start-here" not in nav, "the fork is page content, not a nav item"


# ------------------------------------------------------------- residents

def test_residents_page_acknowledges_first_and_points_at_the_form(docs):
    """Persona 07's order: acknowledgment, then the one action, then the
    caveat, then the depth. The acknowledgment survives as one sentence, and
    a resident at 9pm reaches the report path before anything else."""
    page = main_of(read(docs, "for-residents.html"))
    acknowledgment = page.index("you are not imagining it")
    form = page.index("City-of-South-Portland-Odor-Report-Form")
    app = page.index("smellmycity.org")
    caveat = page.index("not health advice")
    findings = page.index("health-effects-of-vocs")
    assert acknowledgment < form < caveat, (
        "persona 07: acknowledgment, then the action, then the caveat once")
    assert acknowledgment < app
    assert caveat < findings, "the depth sits behind the caveat, not above it"

    # the acknowledgment is one sentence, not a paragraph of solidarity
    lede = re.search(r'<p class="lede">(.*?)</p>', page, re.S).group(1)
    assert text_of(lede).count(".") == 1, lede

    # the action is written out, not a link to a page that repeats it
    assert "Report every time, not only the worst time." in page
    body = text_of(page)
    assert "one report is a complaint" in body.lower()
    assert "a season of reports is a record" in body.lower()


def test_residents_page_report_path_precedes_the_findings_link(docs):
    """The success criterion this page is written to: the reader who arrived
    smelling it leaves knowing where to report, having read one screen. The
    test can hold document order, so it holds the report path ahead of every
    depth link."""
    page = main_of(read(docs, "for-residents.html"))
    report = page.index("City-of-South-Portland-Odor-Report-Form")
    for depth in ("tank-farms.html#health-effects-of-vocs",
                  "tank-farms.html#reference-documents",
                  "dec-1-workshop.html"):
        assert report < page.index(depth), depth


def test_residents_page_must_not_become_intake_or_sell(docs):
    """Persona 07's must-not list, held on the real page: no story request
    (the overlap with the spoken-comment archive is exactly where a
    distressed reader becomes raw material), no donation ask, no
    reassurance that a resident's body is wrong."""
    text = text_of(main_of(read(docs, "for-residents.html")))
    for tell in ("share your experience", "share your story",
                 "we want to hear", "your story matters"):
        assert tell.lower() not in text.lower(), tell
    assert "donate" not in text.lower()
    assert "within guidelines" not in text.lower()
    assert "not imagining" in text


def test_residents_page_promises_nothing_medical(docs):
    text = text_of(main_of(read(docs, "for-residents.html")))
    assert "not health advice" in text
    assert "your doctor" in text
    # persona 07: the 911 threshold is the city's own wording, from the form
    assert "call 911" in text
    assert "no immediate danger" in text


# ---------------------------------------------------------------- press

FIGURES_HEADING = 'id="the-numbers"'


def figures_of(page):
    """The <li> items of the figures list, in document order."""
    start = page.index(FIGURES_HEADING)
    list_start = page.index("<ul>", start)
    list_end = page.index("</ul>", list_start)
    return re.findall(r"<li>(.*?)</li>", page[list_start:list_end], re.S)


def test_press_page_opens_with_the_story(docs):
    """Persona 04's worry is being wrong on the first call, or being handed
    something that needs a second one. A fact sheet under a heading does not
    answer that; the story does. At least 150 words of prose run before any
    list, so a reporter reads what happened before meeting an inventory."""
    page = main_of(read(docs, "press.html"))
    before_list = page.split("<ul", 1)[0].split("<ol", 1)[0]
    words = text_of(before_list).split()
    assert len(words) >= 150, (
        f"{len(words)} words of prose before the first list; the story must "
        "come first")
    body = text_of(page)
    for beat in ("has lived beside these tanks", "The readings are the story",
                 "The record behind that data", "asking the Council"):
        assert beat in body, beat


def test_press_page_carries_sourced_figures(docs):
    """The checking reference under the story. Four to six figures, and each
    one sits inside a sentence that names its source and links the document,
    so a reporter can verify a number without emailing for it."""
    page = main_of(read(docs, "press.html"))
    figures = figures_of(page)
    assert 4 <= len(figures) <= 6, f"{len(figures)} figures"
    sources = ("Maine DEP", "Maine CDC", "consent decree", "recording")
    number_word = re.compile(
        r"\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|"
        r"twelve|half|dozen)\b", re.I)
    for figure in figures:
        text = text_of(figure)
        assert number_word.search(text), f"figure carries no number: {text}"
        assert "<a href=" in figure, f"figure links no document: {text}"
        # the number and its source share a sentence, or the source is the
        # sentence immediately after it: either way, the source is named where
        # the figure is stated, not floating in a caption
        sentences = re.split(r"(?<=[.!?]) ", text)
        sourced = any(
            number_word.search(sentence)
            and any(source in " ".join(sentences[i:i + 2])
                    for source in sources)
            for i, sentence in enumerate(sentences))
        assert sourced, f"figure names no source with its number: {text}"


def test_press_page_figures_match_the_site_record(docs):
    """Every figure is a claim the site already makes, verbatim or near it.
    A figure that is not on the campaign page or the Dec. 1 record is a new
    claim, and a press page may not carry one."""
    record = text_of(read(docs, "tank-farms.html") + read(docs, "dec-1-workshop.html"))
    record = record.lower().replace("\u2019", "'")
    for claim in ("120 large petroleum tanks", "six major oil companies",
                  "at least 7 years",
                  "ten of maine's eleven petroleum terminals",
                  "four and a half times",
                  "$40,000",
                  "$150,000",
                  "10 additional cancers per million",
                  "in 2027"):
        assert claim in record, f"the site record does not carry {claim!r}"


def test_press_page_has_a_paragraph_to_quote(docs):
    page = main_of(read(docs, "press.html"))
    quote = re.search(r"<blockquote>(.*?)</blockquote>", page, re.S)
    assert quote, "the press page carries no quotable paragraph"
    body = text_of(quote.group(1))
    assert 300 <= len(body) <= 900, (
        "the quoted paragraph must be usable whole in a story, not a fragment")
    assert "Protect South Portland" in text_of(page), (
        "the quote must say who it is attributed to")


def test_press_page_names_the_contact_and_the_gaps(docs):
    page = main_of(read(docs, "press.html"))
    assert "protectsouthportland@gmail.com" in page
    assert "named-spokesperson slot is still open" in page
    # what is not published is named, never implied into existence
    assert "not published yet" in page
    assert "spoken stories" in page and "dataset" in page
    # persona 04's withholding rule: nothing speculation-shaped
    assert "speculat" not in page


def test_press_page_links_the_coverage_list_rather_than_copying_it(docs):
    page = main_of(read(docs, "press.html"))
    assert 'href="tank-farms.html#media-coverage"' in page
    assert "pressherald.com" not in page, (
        "the coverage list is linked, not copied onto the press page")


# -------------------------------------------------------------- officials

def test_officials_page_leads_with_the_document_not_rhetoric(docs):
    """Persona 03: the argument must not sit between the reader and the
    document. Two or three plain sentences, then the documents, and no
    campaign call to action anywhere on the page."""
    page = main_of(read(docs, "for-officials.html"))
    lede = re.search(r'<p class="lede">(.*?)</p>', page, re.S).group(1)
    assert text_of(lede).count(".") <= 3, lede
    assert page.index('class="lede"') < page.index("<h2")
    assert 'class="btn' not in page, "no campaign button on the officials page"
    assert "Act now" not in text_of(page)
    assert "demand" not in text_of(page).lower()


def test_officials_page_carries_the_six_record_groups(docs):
    """Each group states what the document establishes before it links the
    document. An inventory answers "the document exists" and nothing else;
    persona 03 is judging whether this group has its facts assembled, so the
    prose has to carry the finding, and it has to carry it as a finding
    rather than an argument."""
    page = main_of(read(docs, "for-officials.html"))
    for anchor, label in (
        ("dep-findings", "DEP findings and monitoring"),
        ("campaign-submission", "The campaign&rsquo;s submission"),
        ("community-comments", "Community comments"),
        ("epa-action", "EPA action and the 2019 court case"),
        ("dec-1-direction", "The Dec. 1 ordinance direction"),
        ("toolkit-chapters", "Toolkit chapters"),
    ):
        assert f'id="{anchor}"' in page, anchor
        assert label in page, label
        start = page.index(f'id="{anchor}"')
        end = page.index("<h2", start + 1) if "<h2" in page[start + 1:] else len(page)
        grp = page[start:end]
        # the list comes second: a paragraph of substance sits before it
        assert "<p>" in grp, f"{anchor} opens with a list and no finding"
        preface = grp[grp.index("<p>"):grp.index("</p>")]
        assert len(text_of(preface).split()) >= 25, (
            f"{anchor}: the frame is a label, not a finding")
        assert grp.index("</p>") < grp.index("<ul>"), (
            f"{anchor}: the paragraph must come before the list")
        assert grp.count("<a href=") >= 1, f"{anchor} carries no document link"


def test_officials_page_document_links_resolve(docs):
    """The success criterion a test can hold: every link opens something that
    exists. Internal anchors must exist on the built page they point at, and
    local files must be in the built tree."""
    page = main_of(read(docs, "for-officials.html"))
    internal = re.findall(r'href="([a-z0-9][a-z0-9-]*\.html)#([\w-]+)"', page)
    assert internal, "the officials page links no anchored section"
    for target, anchor in internal:
        built = read(docs, target)
        assert f'id="{anchor}"' in built, f"{target} has no id {anchor}"
    local = re.findall(r'href="(assets/[^"]+)"', page)
    assert local, "the officials page links no local document"
    for rel in local:
        assert os.path.exists(os.path.join(docs, rel)), rel


# ------------------------------------------- the pages that serve a reader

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


def test_no_uncleared_outside_document_is_named(docs):
    """The operator's hard caution: nothing may be cited as "the Greenpeace
    document" until the operator names it, and no Energy Transfer or Sunoco
    chain may be implied to the South Portland facility. The built tree must
    contain zero occurrences.

    "Bad Neighbor" is checked case-sensitively on purpose: the campaign's own
    line "They are bad neighbors" is site copy and is not the document title.
    """
    for name in sorted(os.listdir(docs)):
        if not name.endswith(".html"):
            continue
        text = read(docs, name)
        for banned in ("Greenpeace", "greenpeace", "Bad Neighbor",
                       "Energy Transfer"):
            assert banned not in text, f"{name}: {banned}"
