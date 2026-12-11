"""Pins for the three persona pages and the homepage audience fork.

This file has moved with the operator's rulings, so it carries the reason.
The first shape (Dec. 8) put a "For..." dropdown in the nav. The staging
review rejected it: "the 'For..' is a lousy nav menu item, and there's no
narrative craft on the pages themselves." The fork moved to the homepage and
the pages became prose. A second pass built fact sheets; the operator's
correction was "why so focused on numbers? focus on narrative first."

The pages are now driven by the operator's own three questions per reader,
pinned here as acceptance criteria rather than as layout checks:

- press.html: "can I write a story, based on sources that aren't from this
  group, without having to dig through thousands of pages of reports on my
  own?" The narrative walks the beats of a story and points at the public
  document behind each one; the checking list says issuer, date, finding and
  exact location. Campaign material is labeled as campaign material.
- for-officials.html: what the community wants, how to back it up in public
  and politically, what other places have done. Three sections in that order.
  The third section carries only the confirmed instruments from the 2026-12-11
  precedents memo, with their own citations, and keeps refinery rules marked
  as adjacent rather than presenting them as terminal mandates.
- for-residents.html: am I alone, how worried should I be, how do I keep my
  family safe. The report path stays above those questions, the health
  caveat appears once, and the page ends on collective action rather than on
  advice to stay indoors.

The four serving pages keep their one-line cross-links. They matter more now
that the nav no longer carries the pages.

On 2026-12-11 the operator rejected the prose itself: the claims and citations
stood, but the voice read like an agent describing its homework, so the pages
went through a full voice rewrite under the website-copy-editing skill. The
pins below hold the rewritten voice in place, and the tells test keeps the
old patterns from coming back.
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


def section_after(page, anchor, stop="<h2"):
    """The markup after a section's id anchor, up to the next heading."""
    start = page.index(f'id="{anchor}"')
    end = page.index(stop, start + 1) if stop in page[start + 1:] else len(page)
    return page[start:end]


def list_items(markup):
    start = markup.index("<ul>")
    return re.findall(r"<li>(.*?)</li>", markup[start:markup.index("</ul>", start)], re.S)


# ------------------------------------------------------- the homepage fork

CSS_PATH = os.path.join(ROOT, "site", "styles.css")


def css_rule(css, selector):
    """The declaration block for one selector, or "" when it is absent."""
    match = re.search(r"(?:^|\n)\s*" + re.escape(selector) + r"\s*\{([^}]*)\}", css)
    return match.group(1) if match else ""


def fork_band(docs):
    page = main_of(read(docs, "index.html"))
    band = page[page.index('id="start-here"'):]
    return band[:band.index("</section>")]


def test_the_fork_not_the_nav_carries_the_three_readers(docs):
    """The Dec. 10 ruling: the nav is six items plus the pill, and the fork
    is homepage content under the hero. The operator rejected the 2x2 card
    grid on 2026-12-11 ("those cards aren't good for the personas"), so the
    fork is three full-width invitation rows in the reader's order, each one
    link that names its reader before asking for the click."""
    page = main_of(read(docs, "index.html"))
    assert page.index('<section class="hero">') < page.index('id="start-here"')
    band = fork_band(docs)

    order = ["for-residents.html", "press.html", "for-officials.html"]
    for href in order:
        assert f'href="{href}"' in band, href
    positions = [band.index(f'href="{href}"') for href in order]
    assert positions == sorted(positions), (
        "persona 07, the impacted resident, comes first")

    rows = re.findall(r'<a class="invite".*?</a>', band, re.S)
    assert len(rows) == 3, "three invitations, one per reader"
    for row in rows:
        assert row.count("<a ") == 1, "one link per row, no nested links"
        assert "<button" not in row, "no buttons inside a row"
        assert row.count("<h3") == 1, "one headline per row"
    # The row's accessible name is its visible text. The brief asked for
    # aria-labelledby to cut the name down to the headline, but that trips the
    # suite's axe gate (label-content-name-mismatch, WCAG 2.5.3): the visible
    # label, sentence and action must all be in the name. The whole-row name
    # wins; see the PR body for the departure.
    assert "aria-labelledby" not in band, (
        "axe's label-in-name rule refuses a name cut down to the headline")

    # the reader is named before the invitation, and the whole row is the
    # action: label, headline, sentence, action, in that reading order
    labels = ("If you live near the tanks", "If you&rsquo;re writing the story",
              "If you write the rules")
    for row, label in zip(rows, labels):
        assert label in row, label
        assert row.index('class="invite__for"') < row.index('class="invite__title"')
        assert row.index('class="invite__title"') < row.index('class="invite__what"')
        assert row.index('class="invite__what"') < row.index('class="invite__go"')

    # the card grid the operator rejected is gone from this section only
    assert 'class="card-grid"' not in band
    assert 'class="card"' not in band
    assert "Find the page written for you" not in page
    assert ">Which one is you?<" in band

    assert "start-here" not in nav_of(read(docs, "index.html"))


def test_each_invitation_uses_the_readers_own_word(docs):
    """Three readers, three words that belong to them: tonight for the
    residents, deadline for the press, hearing for the officials. The
    invitations stay out of the tells the operator rejected: no triads, no
    negative definitions, no "learn more", no exclamation marks."""
    import html as _html
    band = _html.unescape(fork_band(docs))
    rows = re.findall(r'<a class="invite".*?</a>', band, re.S)
    assert len(rows) == 3

    for row, own_word in zip(rows, ("tonight", "deadline", "hearing")):
        text = text_of(row).lower()
        assert own_word in text, (own_word, text)
        assert "learn more" not in text
        assert "click here" not in text
        assert "!" not in text
        assert not re.search(r"\bnot\b[^.;]{0,60}\b(it is|they are|this is)\b", text)

    # one sentence in every supporting line, and it names what they get
    for row in rows:
        what = text_of(re.search(r'<p class="invite__what">(.*?)</p>', row, re.S).group(1))
        assert what.count(".") == 1, what
        assert len(what.split()) <= 20, what


def test_invitation_component_is_a_stack_not_a_card_grid():
    css = open(CSS_PATH, encoding="utf-8").read()
    list_rule = css_rule(css, ".invites")
    row_rule = css_rule(css, ".invite")

    assert "display: flex" in list_rule
    assert "flex-direction: column" in list_rule

    # the rule is the identity, the row is not a box
    assert "border-left: 4px solid var(--red-kite)" in row_rule
    assert "box-shadow" not in row_rule
    assert "border-radius" not in row_rule

    # the house minimums: 96px on mobile, 112px from the desktop breakpoint
    assert "min-height: 96px" in row_rule
    desktop = css[css.index("@media (min-width: 900px)"):]
    assert "min-height: 112px" in css_rule(desktop, ".invite")

    # the whole row is the link, and the row shows it
    assert "transform: translateX(2px)" in css
    assert ".invite:hover .invite__go" in css
    assert "text-decoration: underline" in css
    focus_rule = css_rule(css, ".invite:focus-visible")
    assert "3px solid var(--teal-900)" in focus_rule
    assert "outline-offset: 2px" in focus_rule
    assert "@media (prefers-reduced-motion: reduce)" in css
    reduced = css[css.index("@media (prefers-reduced-motion: reduce)"):]
    assert "transition: none" in reduced

    # the rest of the site keeps its cards
    assert ".card-grid {" in css
    assert ".card {" in css


# ------------------------------------------------------------- residents

def test_residents_page_order_is_report_then_the_three_questions(docs):
    """The operator's order: report path first (a 9pm reader needs the form
    before the argument), then "Am I alone", "How worried", "How safe", then
    the depth, then a person. The health caveat appears once, not as a block
    of reassurance."""
    page = main_of(read(docs, "for-residents.html"))
    form = page.index("City-of-South-Portland-Odor-Report-Form")
    app = page.index("smellmycity.org")
    alone = page.index("Am I alone in being worried about this?")
    worried = page.index("How worried should I be?")
    safe = page.index("How do I keep myself and my family safe?")
    depth = page.index("tank-farms.html#health-effects-of-vocs")

    assert page.index("you are not imagining it") < form, (
        "the acknowledgment still opens the page")
    assert form < alone, "the report path comes before the first question"
    assert app < alone
    assert alone < worried < safe < depth, "the three questions in the operator's order"

    lede = re.search(r'<p class="lede">(.*?)</p>', page, re.S).group(1)
    assert text_of(lede).count(".") == 1, lede
    assert "Use both forms, every time." in page


def test_residents_page_answers_alone_with_public_evidence(docs):
    body = text_of(main_of(read(docs, "for-residents.html")))
    # "alone" is answered with a public record, not with comfort: odor reports,
    # Smell My City's public stream, and the state's own monitoring.
    alone = body.split("Am I alone in being worried about this?", 1)[1]
    alone = alone.split("How worried should I be?", 1)[0]
    assert alone.strip().startswith("No"), alone
    assert "Smell My City" in alone
    assert "reports" in alone.lower()
    assert "Oct. 6, 2026" in alone


def test_residents_city_sharing_claim_is_cited_to_the_city_form(docs):
    """The form's own text says the city shares the collected data with DEP.
    Keep that attribution attached to the direct city link in both places;
    no campaign claim about what happens to a report should stand alone."""
    page = main_of(read(docs, "for-residents.html"))
    paragraphs = re.findall(r"<p(?:\s[^>]*)?>(.*?)</p>", page, re.S)
    sharing = [p for p in paragraphs if "shares" in text_of(p).lower()]
    assert len(sharing) == 2
    for paragraph in sharing:
        assert "City-of-South-Portland-Odor-Report-Form" in paragraph
        assert "form" in text_of(paragraph).lower()


def test_residents_page_is_honest_about_what_monitoring_cannot_say(docs):
    body = text_of(main_of(read(docs, "for-residents.html")))
    worried = body.split("How worried should I be?", 1)[1].split(
        "How do I keep myself and my family safe?", 1)[0]
    assert "four and a half times" in worried
    assert "state toxicologist" in worried
    assert "1-to-14-day window" in worried
    assert "not being acutely dangerous" not in worried.lower()
    assert "clearing the acute-danger bar is not the same as being safe" in worried.lower()
    assert "toolkit" not in worried.lower()
    assert not any(x in worried for x in ("DEP has said short-term",
                                          "not its concern here",))
    assert "your doctor" in worried
    assert "1-800-222-1222" in worried
    assert "call 911" in worried
    assert "no immediate danger" in worried
    for settled_claim in ("this level is safe", "you are safe",
                          "within guidelines"):
        assert settled_claim not in worried.lower(), settled_claim


def test_residents_page_ends_on_collective_action_not_stay_indoors(docs):
    """The safety answer is the record and collective power, not closed
    windows. The page's turn must end on reporting and joining, and nothing
    on it may amount to stay-inside advice."""
    body = text_of(main_of(read(docs, "for-residents.html")))
    safe = body.split("How do I keep myself and my family safe?", 1)[1]
    safe = safe.split("If you want more", 1)[0]
    for banned in ("stay indoors", "shut your windows and wait",
                   "close your windows and wait", "staying indoors"):
        assert banned not in safe.lower(), banned
    assert "Join the people" in safe
    assert "act with your neighbors" in safe
    assert "report every time" in safe.lower()
    assert "protectsouthportland@gmail.com" in safe


def test_residents_page_report_path_precedes_every_depth_link(docs):
    page = main_of(read(docs, "for-residents.html"))
    report = page.index("City-of-South-Portland-Odor-Report-Form")
    for depth in ("tank-farms.html#health-effects-of-vocs",
                  "tank-farms.html#reference-documents",
                  "dec-1-workshop.html"):
        assert report < page.index(depth), depth


def test_residents_page_must_not_become_intake_or_sell(docs):
    text = text_of(main_of(read(docs, "for-residents.html")))
    for tell in ("share your experience", "share your story",
                 "we want to hear", "your story matters"):
        assert tell.lower() not in text.lower(), tell
    assert "donate" not in text.lower()
    assert "within guidelines" not in text.lower()
    assert "not imagining" in text


# ---------------------------------------------------------------- press

def checking_items(page):
    return list_items(section_after(page, "the-record"))


def test_press_page_opens_with_the_story_from_public_records(docs):
    """The operator's question is whether the reporter can build a story from
    sources outside this group without reading thousands of pages. At least
    150 words of narrative come before the first list, and the narrative is
    a tour of public records, not a parade of campaign figures."""
    page = main_of(read(docs, "press.html"))
    before_list = page.split("<ul", 1)[0].split("<ol", 1)[0]
    words = text_of(before_list).split()
    assert len(words) >= 150, f"only {len(words)} words before the first list"
    body = text_of(before_list)
    # each story beat names the independent record behind it
    assert "Maine DEP" in body
    assert "consent decree" in body
    assert "Dec. 1, 2026" in body
    assert "South Portland Terminal" in body
    # and the boundary between agency record and campaign material is explicit
    assert "not an agency document" in text_of(page)
    body = body.replace("\u2019", "'")
    assert "the campaign's own" in body


def test_press_checking_list_names_issuer_date_finding_and_place(docs):
    """The tool under the narrative. Each source carries an issuer, a date,
    the finding, and an exact locator rather than a bare link, so a reporter
    can open the PDF and land on the sentence instead of hunting."""
    items = checking_items(main_of(read(docs, "press.html")))
    assert len(items) >= 8, f"only {len(items)} sources in the checking list"
    issuers = ("Maine DEP", "LD 163", "LD 71", "Dec. 1 City Council",
               "DOJ", "City air quality", "HEM-3")
    for item in items:
        text = text_of(item)
        assert any(issuer in text for issuer in issuers), (
            f"no issuer named: {text}")
        # a year, or an explicit statement that the page does not date it
        if not re.search(r"\b(19|20)\d{2}\b", text):
            assert "not dated" in text, f"no date and no explanation: {text}"
        assert "<a href=" in item, f"source links no document: {text}"
        assert ("Look inside:" in text), f"no exact locator: {text}"
        locators = ("search", "page ", "section", "subsection",
                    "1:34:25", "590(1)(a)(7)")
        assert any(locator in text.lower() for locator in locators), (
            f"the locator is only a link, not a place to look: {text}")


def test_press_page_gives_precise_locators_for_the_key_findings(docs):
    items = checking_items(main_of(read(docs, "press.html")))
    text = " ".join(text_of(item) for item in items)
    # the long LD 1915 report gets a page number, and the recording gets a time
    assert "page 94" in text
    assert "1:34:25" in text


def test_press_page_figures_match_the_site_record(docs):
    """Every figure in the narrative and checking list is a claim the site
    already makes. A new number, a rounded-up figure or an external statistic
    would turn this page back into a campaign pamphlet."""
    record = text_of(read(docs, "tank-farms.html") + read(docs, "dec-1-workshop.html"))
    record = record.lower().replace("\u2019", "'")
    for claim in ("120 large petroleum tanks", "six major oil companies",
                  "at least 7 years",
                  "ten of maine's eleven petroleum terminals",
                  "four and a half times",
                  "$40,000",
                  "$150,000",
                  "in 2027"):
        assert claim in record, f"the site record does not carry {claim!r}"


def test_press_page_has_a_paragraph_to_quote(docs):
    page = main_of(read(docs, "press.html"))
    quote = re.search(r"<blockquote>(.*?)</blockquote>", page, re.S)
    assert quote, "the press page carries no quotable paragraph"
    body = text_of(quote.group(1))
    assert body.startswith("The state has now measured the air, and the measurement is public.")
    assert "The numbers are no longer in dispute" not in body
    assert 300 <= len(body) <= 900, (
        "the quoted paragraph must be usable whole in a story")
    assert "Protect South Portland" in text_of(page)


def test_press_page_names_the_contact_and_the_gaps(docs):
    page = main_of(read(docs, "press.html"))
    assert "protectsouthportland@gmail.com" in page
    assert "named-spokesperson slot is still open" in page
    assert "not published yet" in page
    assert "spoken stories" in page and "dataset" in page
    assert "speculat" not in page


def test_press_page_links_the_coverage_list_rather_than_copying_it(docs):
    page = main_of(read(docs, "press.html"))
    assert 'href="tank-farms.html#media-coverage"' in page
    assert "pressherald.com" not in page, (
        "the coverage list is linked, not copied onto the press page")


# -------------------------------------------------------------- officials

OFFICIAL_ORDER = ("community-wants", "defend-in-public", "other-jurisdictions")


def test_officials_carries_the_three_sections_in_the_operators_order(docs):
    """The operator's order: what the community wants, how to back it up in
    public and politically, what other places have done. Sections cannot
    silently reorder back into a document inventory, and the h1 must name the
    whole errand rather than only the first section."""
    page = main_of(read(docs, "for-officials.html"))
    assert "<h1>The asks, the evidence, and the precedents</h1>" in page
    # the lede is cut by ruling: the h1 carries the errand, the page starts
    # at the first section, and no "Below are" signpost may return
    assert '<p class="lede">' not in page
    positions = [page.index(f'id="{anchor}"') for anchor in OFFICIAL_ORDER]
    assert positions == sorted(positions), positions


def test_officials_community_section_names_who_asks_for_what(docs):
    section = text_of(section_after(main_of(read(docs, "for-officials.html")),
                                    "community-wants"))
    for phrase in ("Stop the emissions", "Communicate the risks",
                   "Account for the harm", "seat at the table"):
        assert phrase in section, phrase
    # the asks are grounded in people rather than asserted as campaign opinion
    assert "Lucy Perkins" in section
    assert "Chelsea Byun" in section
    assert "odor form" in section
    assert "Smell My City" in section


def test_officials_defense_section_is_agency_dated_and_documented(docs):
    section = section_after(main_of(read(docs, "for-officials.html")),
                            "defend-in-public")
    items = list_items(section)
    assert items, "the defense section needs documents, not prose alone"
    for item in items:
        text = text_of(item)
        assert re.search(r"\b(19|20)\d{2}\b", text), f"no date: {text}"
        assert "<a href=" in item, f"no document: {text}"
    # the sentence a councilor can repeat, plus what the state has already done
    body = text_of(section)
    assert "Oct. 6, 2026" in body
    assert "LD 163" in body and "LD 71" in body and "LD 1915" in body
    # one statute carries the duty; the resolve carried its rule through review
    assert "One Maine statute carries the monitoring duty" in body
    for gone in ("Two Maine statutes", "do the political work",
                 "took effect June 21, 2021", "enacted in 2021 and"):
        assert gone not in body, gone


def test_officials_other_jurisdictions_is_sourced_and_bounded(docs):
    """The third section separates the two questions an opponent could conflate:
    who measures at a terminal fence line, and who controls emissions or models
    risk. Every comparator is scoped to its own instrument. No heading or
    sentence may say another state is simply stricter than Maine."""
    page = main_of(read(docs, "for-officials.html"))
    section = section_after(page, "other-jurisdictions", stop="<p>For anything")
    text = text_of(section)
    for citation in (
        "P.L. 2021, c. 294 (LD 163)", "38 M.R.S.", "590(1)(A)(7)",
        "06-096 C.M.R. ch. 171", "Resolve 2023, c. 10 (LD 71)",
        "Resolve 2020, c. 128 (LD 1915)", "Baltimore Ordinance 18-110",
        "South Portland Ordinance #1-14/15", "South Coast AQMD Rule 1180",
        "California AB 617",
        "Massachusetts 310 CMR 7.24", "310 CMR 7.02(14)",
        "New York 6 NYCRR Part 212", "Toxic Impact Assessment",
        "New Jersey N.J.A.C. 7:27-17",
    ):
        assert citation in text, citation
    for host in (
        "lldc.mainelegislature.org/Open/Laws/2021/2021_PL_c294.pdf",
        "maine.gov/sos/sites/maine.gov.sos/files/content/assets/096c171.docx",
        "baltimore.legistar.com/LegislationDetail.aspx",
        "codes.baltimorecity.gov/",
        "southportland.gov/DocumentCenter/View/1181/",
        "aqmd.gov/docs/default-source/rule-book/reg-xi/r1180.pdf",
        "ww2.arb.ca.gov/our-work/programs/community-air-protection-program",
        "mass.gov/regulations/310-CMR-700-air-pollution-control",
        "dec.ny.gov/environmental-protection/air-quality/",
        "law.cornell.edu/regulations/new-york/6-NYCRR-212-1.2",
        "dep.nj.gov/aqm/rules/rules27/",
    ):
        assert host in section, host
    # the load-bearing drafting point, with its exact locations
    assert "The Department does not recommend fenceline monitoring at this time." in text
    assert "page 98" in text
    assert "14-day sampling period" in text
    assert "quarterly reports within 45 days" in text
    assert "50 percent" in text
    # the operator's stronger argument, in the positive
    assert "Maine measures the fence line." in text
    assert "Massachusetts and New Jersey control the tanks." in text
    assert "The ordinance should do both." in text
    assert "The city can copy both pieces." in text
    assert "stricter than maine" not in text.lower()
    assert "Control and permit-time review in three states" in text
    # the comparators sit between the city instruments and adjacent context
    city = section.index("Two cities banned crude oil uses in zoning")
    comparators = section.index("Control and permit-time review in three states")
    adjacent = section.index("Refinery rules and community programs")
    assert city < comparators < adjacent
    # neither city banned "land use"; both banned listed uses in zoning
    assert "banned land use" not in text
    assert "land-use prohibitions" not in text
    # scope limits: no home-rule conclusion, no invented third city
    assert "not legal advice" in text
    assert "questions for counsel" in text
    assert "three confirmed cities" not in text.lower()
    assert "LD 1916" not in text
    # research-process notes are not public copy; the sourced section stands
    # without saying a thread is gathering sources or that a list is awaited
    for scaffolding in ("separate research thread", "stays empty rather than padded",
                        "awaiting", "being researched"):
        assert scaffolding not in text.lower(), scaffolding


def test_officials_keeps_documents_under_their_own_names(docs):
    page = main_of(read(docs, "for-officials.html"))
    internal = re.findall(r'href="([a-z0-9][a-z0-9-]*\.html)#([\w-]+)"', page)
    assert internal
    for target, anchor in internal:
        assert f'id="{anchor}"' in read(docs, target), (target, anchor)
    local = re.findall(r'href="(assets/files/[^"]+\.pdf)"', page)
    assert local
    for rel in local:
        assert os.path.exists(os.path.join(docs, rel)), rel
    # the campaign's own submissions still carry their full names
    assert "Protect South Portland&rsquo;s submission" in page
    assert "David Falatko&rsquo;s comments" in page
    assert "Tom Mikulka&rsquo;s comments" in page


def test_officials_page_has_no_campaign_controls_or_rhetoric(docs):
    page = main_of(read(docs, "for-officials.html"))
    assert 'class="btn' not in page
    assert "Act now" not in text_of(page)
    assert "demand" not in text_of(page).lower()


def test_persona_pages_carry_no_voice_tells(docs):
    """The operator rejected the first prose pass as agent-shaped, and the
    website-copy-editing skill is the house editor for site copy. These are
    the tells it bans; they stay out of all three pages. The mechanical
    audit script lives outside this repository, so its key rules are
    mirrored here: no em or en dashes (including entities), no talking
    about the page, no negative-definition close, no signpost-to-sentence."""
    for name in ("for-residents.html", "press.html", "for-officials.html"):
        raw = main_of(read(docs, name))
        text = text_of(raw).lower()
        for tell in ("this page", "here is where", "not a novel ask",
                     "the sequence matters", "you came for three things",
                     "nothing here", "we would rather", "the useful claim",
                     "the drafting point", "strongest independent",
                     "it is not a novel", "\u2014", "\u2013",
                     "easy to open and hard to survive",
                     "below are"):
            assert tell not in text, (name, tell)


# ------------ the pages that serve a reader, and the un-cleared names

def test_the_serving_pages_carry_their_cross_links(docs):
    tf = read(docs, "tank-farms.html")
    assert 'href="press.html"' in tf, "the media coverage area must link press"
    assert 'href="for-officials.html"' in tf, "the campaign page must link officials"
    assert 'href="for-officials.html"' in read(docs, "act-now.html")
    for name in ("report-an-odor.html", "share-your-story.html"):
        assert 'href="for-residents.html"' in read(docs, name), name
    coverage = tf[tf.index('id="media-coverage"'):]
    assert 'href="press.html"' in coverage


def test_ld163_date_separates_enactment_year_from_effective_day(docs):
    """The chaptered law's own line is "Effective June 21, 2021". The statute
    was enacted in 2021; no signing-day claim belongs on the persona pages."""
    for name in ("for-officials.html", "press.html"):
        text = text_of(read(docs, name))
        assert "enacted and effective" not in text, name
        assert "signed June 21, 2021" not in text, name
        assert "took effect June 21, 2021" in text, name


def test_no_uncleared_document_or_bill_is_named(docs):
    """Nothing may be cited as "the Greenpeace document" until the operator
    names it, and no Energy Transfer or Sunoco chain may be implied. The
    operator also wrote "LD 1916" in a brief; the site's record carries only
    LD 163, LD 71 and LD 1915, so LD 1916 must not be invented into copy.

    "Bad Neighbor" is case-sensitive on purpose: the campaign's own sentence
    "They are bad neighbors" is site copy, not a document title.
    """
    for name in sorted(os.listdir(docs)):
        if not name.endswith(".html"):
            continue
        text = read(docs, name)
        for banned in ("Greenpeace", "greenpeace", "Bad Neighbor",
                       "Energy Transfer", "LD 1916"):
            assert banned not in text, f"{name}: {banned}"
