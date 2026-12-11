#!/usr/bin/env python3
"""Assemble the static Protect South Portland website.

site/pages/*.html hold each page's <main> content. The first line of each file
must be an HTML comment carrying the page metadata:

  <!-- meta: title="..." | desc="..." -->

build.py wraps each body in the shared shell — masthead, navigation, footer —
writes the result to docs/, copies site/styles.css and site/assets/, and is
deliberately boring: stdlib only, no dependencies. CI runs the tests and the
build; publishing is the mirror pipeline (tools/publish.py, see AGENTS.md
"Publishing to the public mirror").
"""
import argparse
import datetime
import html
import os
import re
import shutil
import sys
import urllib.parse

import psp_public

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "site")
PAGES = os.path.join(SITE, "pages")

# Pages that were merged away: each writes a tiny meta-refresh stub pointing at
# the live location so inbound links and bookmarks keep working.
REDIRECTS = {
    "oil-tank-emissions.html": "tank-farms.html",
    "vocs.html": "tank-farms.html#health-effects-of-vocs",
    # 2026-11-21 strip-back (operator approval): these agent-built pages left
    # the site; their URLs redirect so no inbound link or bookmark breaks.
    "tank-farms-history.html": "tank-farms.html#how-we-got-here",
    "library.html": "tank-farms.html#reference-documents",
    # 2026-11-24 (operator copy-doc revision): the doc's action section is now
    # "Act Now" and delegates its two children, Donate and Report an Odor, to
    # pages of their own, so the doc no longer describes a Get involved page.
    # Its action content lives on act-now.html and its odor section on
    # report-an-odor.html; the old URL redirects to the action page.
    "get-involved.html": "act-now.html",
}
# press.html left this table on 2026-12-08 (operator ruling, relayed by lane
# thr_tf8zuywpur): the URL stops redirecting and becomes the press persona's
# real page, which also answers ledger #20's press-kit ask. library.html's
# redirect stays, so a bookmark for the retired library page keeps working.

META_RE = re.compile(r'<!--\s*meta:\s*title="(?P<title>[^"]*)"\s*\|\s*desc="(?P<desc>[^"]*)"\s*-->\s*\n?')

NAV_BODY = """
<a class="skip-link" href="#content">Skip to content</a>
<header class="masthead">
  <div class="masthead__inner">
    <a class="logo-link" href="index.html">
      <img src="assets/psp-logo.png" alt="Protect South Portland">
    </a>
    <input type="checkbox" id="nav-toggle" class="nav-toggle">
    <label class="nav-toggle-label" for="nav-toggle" aria-label="Toggle navigation">MENU</label>
    <nav class="main-nav" aria-label="Main">
      <!-- Header items, in order: Home, Our work, About, Share your story,
           Contact, the For... persona menu, then the Act now pill. Home returned
           here after the 2026-11-23 header pass dropped it on the reasoning that
           the seal already links home; Newsletter left the header for the signup
           on its own page, which the footer still links. The For... item joined
           on 2026-12-08 by operator ruling, which confirmed the reader list as
           impacted residents, press, and councilors or legislators, so the site
           carries a persona-named entry like the USM "Info For..." reference.
           The item lands on the residents page, the campaign's most important
           reader; the anti-persona and the internal editor are deliberately
           absent. This comment ships inside the built pages, so it names no
           internal identifiers. -->
      <ul>
        <li><a href="index.html">Home</a></li>
        <li class="has-sub">
          <a href="our-campaigns.html" aria-haspopup="true" aria-expanded="false">Our work</a>
          <ul class="submenu">
            <li><a href="tank-farms.html">South Portland Tank Farms</a></li>
            <li><a href="coastal-flooding.html">Coastal Flooding</a></li>
            <li class="has-sub has-flyout">
              <a href="past-work.html" aria-haspopup="true" aria-expanded="false">Past work</a>
              <ul class="submenu flyout">
                <li><a href="past-work.html">All past work</a></li>
                <li><a href="yard-south-proposal.html">Yard South Proposal</a></li>
                <li><a href="clear-skies.html">Clear Skies</a></li>
                <li><a href="fertilizer-ban.html">Fertilizer Ban</a></li>
                <li><a href="pesticides.html">Pesticides</a></li>
              </ul>
            </li>
          </ul>
        </li>
        <li><a href="about.html">About</a></li>
        <li><a href="share-your-story.html">Share your story</a></li>
        <li><a href="contact.html">Contact</a></li>
        <li class="has-sub">
          <a href="for-residents.html" aria-haspopup="true" aria-expanded="false">For&hellip;</a>
          <ul class="submenu">
            <li><a href="for-residents.html">For residents</a></li>
            <li><a href="press.html">For press</a></li>
            <li><a href="for-officials.html">For officials</a></li>
          </ul>
        </li>
        <li class="nav-cta"><a href="act-now.html">Act now</a></li>
      </ul>
    </nav>
  </div>
</header>
"""

# Ruling A (2026-11-05) put a fallback call-to-action strip above the shared
# footer. Superseded 2026-11-28 (operator ruling, decision log
# dl-20261128T155052-4ea8): the strip is removed sitewide — with the alert
# banner at the top each page carried two competing call-to-action moments.
# The "Report every odor." sentence stays page copy on act-now.html,
# report-an-odor.html and tank-farms.html; it no longer ships from here.
FOOTER_BODY = """
<footer class="footer">
  <div class="wrap footer__grid">
    <div>
      <img src="assets/psp-logo.png" alt="Protect South Portland logo">
    </div>
    <div class="footer__links">
      <ul>
        <li><a href="index.html">Home</a></li>
        <li><a href="about.html">About</a></li>
        <li><a href="our-campaigns.html">Our work</a></li>
        <li><a href="tank-farms.html">Tank farms</a></li>
        <li><a href="toolkit.html">Tank farms toolkit</a></li>
        <li><a href="fertilizer-ban.html">Fertilizer ban</a></li>
        <li><a href="coastal-flooding.html">Coastal flooding</a></li>
        <li><a href="past-work.html">Past work</a></li>
        <li><a href="yard-south-proposal.html">Yard South proposal</a></li>
        <li><a href="clear-skies.html">Clear Skies</a></li>
        <li><a href="pesticides.html">Pesticides</a></li>
        <li><a href="newsletter.html">Newsletter</a></li>
        <li><a href="act-now.html">Act now</a></li>
        <li><a href="report-an-odor.html">Report an odor</a></li>
        <li><a href="donate.html">Donate</a></li>
        <li><a href="contact.html">Contact</a></li>
      </ul>
    </div>
    <div class="footer__donate">
      <p>Help defend our <strong>COMMUNITY</strong>. Please donate to Protect South Portland.</p>
      <a class="btn btn--cta" href="donate.html">Donate</a>
    </div>
  </div>
  <div class="wrap footer__base">
    <div class="social">
      <a href="https://x.com/ProtectSoPo" rel="noopener">X</a>
      <a href="https://www.facebook.com/protectsouthportland/" rel="noopener">Facebook</a>
    </div>
    <p class="credit">A special thank you goes out to Dan Woods and Karen Silverman for their photography donations.</p>
  </div>
</footer>
<script>
/* Dropdown a11y (2026-10-15), progressive enhancement only. The menus already
   open and close in CSS (:hover and :focus-within; blur closes) with no
   JavaScript at all; this script adds Escape-to-close (drop focus, the
   :focus-within release closes the panel) and keeps aria-expanded truthful
   on the two parent links, including the mobile static list where the
   children are always visible at <=1120px. */
(function () {
  var nav = document.querySelector(".main-nav");
  if (!nav) return;
  var parents = nav.querySelectorAll(".has-sub > a");
  var MOBILE = window.matchMedia("(max-width: 1120px)");
  function sync() {
    parents.forEach(function (a) {
      var li = a.parentElement;
      var open = MOBILE.matches || li.matches(":hover") || li.matches(":focus-within");
      a.setAttribute("aria-expanded", String(open));
    });
  }
  parents.forEach(function (a) {
    ["focusin", "focusout", "mouseenter", "mouseleave"].forEach(function (type) {
      a.addEventListener(type, function () { setTimeout(sync, 0); });
    });
  });
  nav.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || !e.target.closest(".has-sub")) return;
    e.preventDefault();
    if (document.activeElement) document.activeElement.blur();
    sync();
  });
  if (typeof MOBILE.addEventListener === "function") MOBILE.addEventListener("change", sync);
  sync();
})();
</script>
"""

# The site-wide event banner (staging-feedback issue #2, 2026-11-24, upgraded
# 2026-11-25 by the operator's mobile-screenshot directive, ledger row 124, and
# timed 2026-12-05 by the operator's instruction: "timed alert banners should
# be removed after their time has passed. Also warrants a daily automation").
# One element in the shared shell, sitting directly BELOW the nav (the nav
# comes first; the 2026-11-24 build put the strip above the masthead), sticky
# while the page scrolls. The copy leads with the event in the operator's own
# shape, the Details link is the glyph affordance, and a close button
# dismisses the banner until local midnight: the dismissal stores the local
# date string under one localStorage key, the load check hides the banner only
# when the stored day equals today, so tomorrow's date mismatch brings it
# back — no cookies, no consent machinery, and the close button ships hidden
# in the markup and is revealed by script only, so with scripting off the
# banner shows and nothing is lost. The map subtree is outside this shell and
# stays chrome-free by construction.
#
# A banner is TIMED now: every entry carries ISO `starts` and `ends` dates,
# `ends` being the LAST day the banner may show, plus its copy and its Details
# link. build() renders the one entry whose window contains its `today`, and
# an empty alert slot when no window is open. Two windows that could both show
# on one day refuse the build (they would stack strips and race for the same
# element id), so the table is an invariant, not a per-day guess. To put a new
# event banner on the site, add an entry here and rebuild; tools/banner_sunset.py
# runs daily precisely because a deployed page can outlive its window.
BANNERS = (
    {
        "starts": "2026-11-24",
        "ends": "2026-12-01",
        "copy": ("🚨 Next event: City Council meeting, Tuesday, Dec. 1 at "
                 "6:30 p.m., South Portland High School Lecture Hall, 637 "
                 "Highland Ave. Show up by wearing green!"),
        "details_href": "dec-1-workshop.html",
        "details_label": "Details",
    },
)

# The strip's one script. The sunset check runs BEFORE any other logic, because
# a page can sit deployed for weeks: the local date string (year, month, day
# getters — never toISOString, which flips the day at 19:00 or 20:00 Eastern)
# is compared against the root's data-ends, and a later day removes the element
# from the DOM outright. Below it, unchanged: the sticky seat measured from the
# masthead's own stuck height (2026-11-25 refinement; set on load and on window
# resize only, never on nav-panel open, so the menus-above-banner composition
# stays natural), and the day-keyed dismiss.
#
# Known limit, stated here rather than worked around: with JavaScript off, a
# deployed page keeps showing an expired banner until it is rebuilt. That
# residue is exactly why tools/banner_sunset.py exists, and why it reads the
# committed docs/ tree rather than the build source.
ALERT_SCRIPT = """(function () {
  var strip = document.getElementById('alert-strip');
  if (!strip) return;
  var now = new Date();
  var day = now.getFullYear() + '-' +
    ('0' + (now.getMonth() + 1)).slice(-2) + '-' +
    ('0' + now.getDate()).slice(-2);
  var ends = strip.getAttribute('data-ends');
  if (ends && day > ends) { strip.remove(); return; }
  /* 2026-11-25 sticky-top refinement: the banner's stuck seat is the
     masthead's own stuck height, measured live so it can never drift from
     a constant. Set on load and on window resize only — never on nav-panel
     open, so the menus-above-banner composition (a later fix, 2026-11-25)
     stays the natural behavior when the panel grows the masthead. */
  var masthead = document.querySelector('.masthead');
  var seat = function () {
    if (masthead) strip.style.top = masthead.offsetHeight + 'px';
  };
  seat();
  window.addEventListener('resize', seat);
  var KEY = 'psp-event-banner-day';
  var close = strip.querySelector('.alert-strip__close');
  if (close) close.hidden = false;
  var today = new Date().toDateString();
  var stored = null;
  try { stored = localStorage.getItem(KEY); } catch (e) { stored = null; }
  if (stored === today) { strip.hidden = true; return; }
  if (close) close.addEventListener('click', function () {
    try { localStorage.setItem(KEY, new Date().toDateString()); } catch (e) { /* storage refused: the banner returns on the next visit, nothing is stored */ }
    strip.hidden = true;
  });
})();"""


def banner_window(entry):
    """(start, end) dates for one table entry. A malformed entry refuses the
    build with the entry named, rather than silently shipping no banner."""
    try:
        start = datetime.date.fromisoformat(entry["starts"])
        end = datetime.date.fromisoformat(entry["ends"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            f"banner window is not a pair of ISO dates: {entry!r}") from exc
    if end < start:
        raise ValueError(
            f"banner window {start}..{end} ends before it starts")
    return start, end


def active_banner(banners, today):
    """The one banner entry whose window contains `today`, or None.

    Overlapping windows refuse the build and name both windows: two strips
    live on the same day would stack and share the #alert-strip id, and a
    table that can do that on the wrong day must not ship on a good one.
    """
    windows = [banner_window(entry) for entry in banners]
    for index, (start, end) in enumerate(windows):
        for other_start, other_end in windows[index + 1:]:
            if start <= other_end and other_start <= end:
                raise ValueError(
                    f"banner windows overlap: {start}..{end} and "
                    f"{other_start}..{other_end}")
    for entry, (start, end) in zip(banners, windows):
        if start <= today <= end:
            return entry
    return None


def render_alert(entry):
    """The alert slot for one banner entry: strip markup plus its one script,
    or the empty string when no window is open. The root carries data-ends so
    the shipped script, and tools/banner_sunset.py, can read the window from
    the served bytes."""
    if entry is None:
        return ""
    _, end = banner_window(entry)
    return (
        f'\n<div class="alert-strip" id="alert-strip" data-ends="{end.isoformat()}">\n'
        f'  <p class="alert-strip__text">{entry["copy"]} '
        f'<a class="alert-strip__details" href="{entry["details_href"]}">'
        f'{entry["details_label"]}</a></p>\n'
        '  <button class="alert-strip__close" type="button" '
        'aria-label="Dismiss the event banner; it comes back tomorrow" '
        'hidden>&times;</button>\n'
        '</div>\n<script>\n' + ALERT_SCRIPT + '\n</script>'
    )


SHELL = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<link rel="icon" type="image/png" href="assets/psp-favicon.png">
<link rel="stylesheet" href="styles.css">
</head>
<body>
{nav}{alert}
<script src="assets/js/staging-bar.js" defer></script>
<main id="content">
{body}
</main>
{footer}
</body>
</html>
"""


# Ledger row 96, second operator instruction (2026-11-24, verbatim): "can we put
# the example message in the mailto body for the button?". The letter a reader
# reads in the blockquote and the draft the Email the Council button opens have
# to be one string, or an edit to the letter leaves the button behind. The page
# keeps the only copy, in the blockquote; this step runs at build time and
# writes that same text into the CTA's mailto body, so the button opens a
# populated draft with scripting off (the site's no-JS path rule) and no
# runtime script has to know the letter. Scoped by a marker rather than by page
# name: an anchor opts in with data-mailto-body="blockquote", every page that
# carries one is filled, and a marker with no blockquote refuses the build
# instead of shipping an empty draft. Deliberately not a templating system: one
# attribute, one parameter, one letter, and no second copy to drift.
MAILTO_BODY_MARKER = 'data-mailto-body="blockquote"'
MARKED_ANCHOR_RE = re.compile(
    r"<a\b[^>]*" + re.escape(MAILTO_BODY_MARKER) + r"[^>]*>", re.I)
BLOCKQUOTE_RE = re.compile(r"<blockquote>(?P<inner>.*?)</blockquote>", re.S)
PARAGRAPH_RE = re.compile(r"<p>(?P<inner>.*?)</p>", re.S)
BR_RE = re.compile(r"<br\s*/?>", re.I)
TAG_RE = re.compile(r"<[^>]+>")


def blockquote_text(markup: str) -> str:
    """Plain text of a page's blockquote: the visible letter, nothing else.

    Conversion, fixed by the operator's instruction: each <p> is one
    paragraph, paragraphs join with a blank line, <br> is a single newline,
    tags are stripped before entities are unescaped (so a literal "&lt;p&gt;"
    stays text and never becomes a tag), and the result is trimmed.
    """
    found = BLOCKQUOTE_RE.search(markup)
    if not found:
        raise ValueError(
            f"a {MAILTO_BODY_MARKER} anchor needs a <blockquote> to fill from")
    paragraphs = []
    for para in PARAGRAPH_RE.finditer(found.group("inner")):
        text = BR_RE.sub("\n", para.group("inner"))
        text = TAG_RE.sub("", text)
        paragraphs.append(html.unescape(text).strip())
    return "\n\n".join(paragraphs)


NEWSLETTER_SIGNUP_MARKER_RE = re.compile(
    r'<div\s+data-newsletter-signup="(full|reduced)"\s*>\s*</div>')

# The newsletter signup, one source of truth (ledger row 115). The label, the
# email field, the button, the honest note, the status line, the hand-writing
# fallback and the noscript explanation are assembled here at build time and
# injected wherever a page declares the marker, so no page carries its own
# copy of the block. The `variant` parameter carries the emphasis: "full"
# renders the callout panel the newsletter page shipped (row 91), "reduced"
# renders the same structure with no panel of its own, so the component
# matches the text around it where the ask is not the page's whole point.
# The guarantees are row 91's, carried unchanged: a real <label>, the typed
# value checked and encoded before anything is built, the status line written
# with textContent, and the plain address in the prose outside <noscript>.
NEWSLETTER_SIGNUP_SCRIPT = '''<script>
/* Newsletter signup, one shared component (see tools/build.py): every
   .signup box on the page is wired by this one script. The button builds a
   mailto: from the typed address and hands it to the visitor's mail app. No
   backend, no third-party form service, nothing stored, no analytics.

   Two habits are deliberate. The typed value is trimmed and its shape is
   checked before anything is built, so an empty field never opens a blank
   message and a typo gets a sentence instead of a silent nothing. And the
   value travels encoded: encodeURIComponent for the subject and the body, so
   a quote, an ampersand or a line break cannot break the URL or smuggle a
   second recipient in. Nothing a visitor types is ever parsed as markup: the
   status line is written with textContent, so typed markup stays text. */
(function () {
  var ADDRESS = "protectsouthportland@gmail.com";
  var SUBJECT = "Subscribe to the newsletter";
  var boxes = document.querySelectorAll(".signup");
  for (var i = 0; i < boxes.length; i++) { wire(boxes[i]); }
  function wire(box) {
    var field = box.querySelector("input[type=email]");
    var button = box.querySelector("button");
    var status = box.querySelector(".signup__status");
    function say(message) {
      status.textContent = message;
    }
    function open() {
      var typed = field.value.trim();
      if (!typed) {
        say("Add your email address above first, or write to " + ADDRESS + ".");
        field.focus();
        return;
      }
      if (!field.checkValidity()) {
        say("That does not look like an email address. Check it, or write to " + ADDRESS + ".");
        field.focus();
        return;
      }
      var body = "Please add this address to the Protect South Portland newsletter:\\n\\n" + typed + "\\n";
      window.location.href = "mailto:" + ADDRESS +
        "?subject=" + encodeURIComponent(SUBJECT) +
        "&body=" + encodeURIComponent(body);
      say("Opening your email app. If nothing opens, write to " + ADDRESS + ".");
    }
    button.addEventListener("click", open);
    field.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        open();
      }
    });
  }
})();
</script>'''


def newsletter_signup_html(variant: str, uid: str, with_script: bool) -> str:
    """One rendered signup instance; the script rides only on the page's
    first instance and wires every .signup box on the page."""
    root = "callout signup" if variant == "full" else "signup signup--reduced"
    block = f'''<div class="{root}">
        <label for="signup-email{uid}">Your email address</label>
        <div class="signup__row">
          <input type="email" id="signup-email{uid}" name="email" autocomplete="email" inputmode="email" spellcheck="false">
          <button type="button" class="btn btn--cta" id="signup-open{uid}">Open my email app</button>
        </div>
        <p class="signup__note">The button opens your own email app with the message ready to send. This does not subscribe you and it stores nothing: your address reaches the campaign when you press send in that app.</p>
        <p class="signup__status" role="status" aria-live="polite"></p>
      </div>

      <p class="signup__fallback">Writing by hand? Email <a href="mailto:protectsouthportland@gmail.com?subject=Subscribe%20to%20the%20newsletter">protectsouthportland@gmail.com</a> with &ldquo;Subscribe&rdquo; in the subject line.</p>

      <noscript>
        <p>The button above needs JavaScript. The email address in the line above works without it.</p>
      </noscript>'''
    return block + ("\n\n      " + NEWSLETTER_SIGNUP_SCRIPT if with_script else "")


def apply_newsletter_signups(body: str, name: str) -> str:
    """Replace every declared marker with the rendered component, failing
    loud on an unknown variant. The script is emitted once per page, riding
    on the first instance."""
    matches = list(NEWSLETTER_SIGNUP_MARKER_RE.finditer(body))
    if not matches:
        return body
    out, last = [], 0
    for i, match in enumerate(matches):
        out.append(body[last:match.start()])
        out.append(newsletter_signup_html(
            match.group(1), "" if i == 0 else "-" + match.group(1),
            with_script=(i == 0)))
        last = match.end()
    out.append(body[last:])
    return "".join(out)


def apply_mailto_bodies(body: str) -> str:
    """Fill every marked CTA's mailto body from the page's own blockquote.

    The marker attribute is consumed here, so the shipped page carries the
    populated href and no build plumbing. Fails loud rather than shipping a
    half-built button: a marker on an anchor that is not a mailto, a href that
    already declares a body (a hand-maintained second copy, which is exactly
    what one source of truth forbids), and a marker that matches no anchor all
    raise.
    """
    if MAILTO_BODY_MARKER not in body:
        return body
    encoded = urllib.parse.quote(blockquote_text(body), safe="")

    def fill(match):
        tag = match.group(0)
        href_match = re.search(r'href="(?P<href>mailto:[^"]*)"', tag)
        if not href_match:
            raise ValueError(
                f"a {MAILTO_BODY_MARKER} marker sits on an anchor with no mailto: href")
        href = href_match.group("href")
        if "body=" in href:
            raise ValueError(
                "a marked CTA already declares its own body; remove the hand-written copy")
        joined = ("&amp;" if "?" in href else "?") + "body=" + encoded
        tag = tag.replace(href_match.group(0), f'href="{href}{joined}"', 1)
        return tag.replace(" " + MAILTO_BODY_MARKER, "", 1)

    body, filled = MARKED_ANCHOR_RE.subn(fill, body)
    if not filled:
        raise ValueError(f"a {MAILTO_BODY_MARKER} marker matched no anchor")
    return body


def build(out_dir: str, today=None) -> list:
    """Assemble every page into out_dir; return the list of pages written.

    `today` selects the alert banner (default: the real date). A banner ships
    only inside its window; when none is open the alert slot is the empty
    string and no banner markup or script reaches any page.
    """
    if today is None:
        today = datetime.date.today()
    alert = render_alert(active_banner(BANNERS, today))
    os.makedirs(out_dir, exist_ok=True)
    written = []
    for name in sorted(os.listdir(PAGES)):
        if not name.endswith(".html"):
            continue
        raw = open(os.path.join(PAGES, name), encoding="utf-8").read()
        m = META_RE.match(raw)
        if not m:
            raise ValueError(f"{name}: first line must be the <!-- meta: ... --> comment")
        title = m.group("title")
        desc = m.group("desc")
        try:
            body = apply_newsletter_signups(raw[m.end():].strip(), name)
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from exc
        try:
            body = apply_mailto_bodies(body)
        except ValueError as exc:
            # The mailto refusals below describe the condition; on a 20+ page
            # build the traceback also has to say which page hit it, so the
            # name leads the message, the way the meta-line refusal above does.
            raise ValueError(f"{name}: {exc}") from exc
        nav = NAV_BODY
        if f'<a href="{name}">' in nav:
            nav = nav.replace(f'<a href="{name}">', f'<a href="{name}" aria-current="page">', 1)
        html = SHELL.format(title=title, desc=desc, alert=alert, nav=nav, body=body, footer=FOOTER_BODY)
        dest = os.path.join(out_dir, name)
        open(dest, "w", encoding="utf-8").write(html)
        written.append(name)
    for old, new in sorted(REDIRECTS.items()):
        open(os.path.join(out_dir, old), "w", encoding="utf-8").write(
            '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            f'<meta http-equiv="refresh" content="0; url={new}">\n'
            f'<title>Redirecting to {new}</title>\n'
            f'<link rel="canonical" href="{new}">\n</head>\n'
            f'<body><p>This page moved to <a href="{new}">{new}</a>.</p></body>\n</html>\n')
        written.append(old)
    shutil.copy(os.path.join(SITE, "styles.css"), os.path.join(out_dir, "styles.css"))
    shutil.copytree(os.path.join(SITE, "assets"), os.path.join(out_dir, "assets"), dirs_exist_ok=True)
    copied_map = psp_public.refresh_map_dir(out_dir)
    if copied_map:
        print("map:", ", ".join(copied_map))
    print("pages:", ", ".join(written))
    return written


def main(argv=None):
    """The CLI: `python3 tools/build.py [out_dir] [--today YYYY-MM-DD]`.

    --today pins the day the banner table is read against, so tests and the
    daily banner-sunset tool can build or verify a specific day; omitted, the
    real date applies, which is what a normal rebuild means.
    """
    parser = argparse.ArgumentParser(
        description="Assemble the static Protect South Portland site into out_dir.")
    parser.add_argument("out_dir", nargs="?", default=os.path.join(ROOT, "docs"),
                        help="output directory (default: docs/)")
    parser.add_argument("--today", default=None, metavar="YYYY-MM-DD",
                        help="date the alert-banner windows are read against "
                             "(default: the real date)")
    args = parser.parse_args(argv)
    if args.today is None:
        today = None
    else:
        try:
            today = datetime.date.fromisoformat(args.today)
        except ValueError:
            parser.error(f"--today expects YYYY-MM-DD, got {args.today!r}")
    build(args.out_dir, today=today)
    print("built into", args.out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
