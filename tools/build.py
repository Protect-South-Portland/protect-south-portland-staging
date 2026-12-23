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
import json
import os
import re
import shutil
import sys
import urllib.parse
from zoneinfo import ZoneInfo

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
           Contact, then the Act now pill. Home returned here after the
           2026-11-23 header pass dropped it on the reasoning that the seal
           already links home; Newsletter left the header for the signup on its
           own page, which the footer still links. A persona-named "For..."
           menu joined on 2026-12-08 and left on 2026-12-10 by operator ruling:
           the label stopped mid-phrase and its children all repeated the same
           preposition, so the menu read as a fragment. The audience fork is
           page content on the homepage now, under the hero, and each persona
           page is reachable from there and from the cross-links on the pages
           that already serve that reader. The anti-persona and the internal
           editor are deliberately absent everywhere. This comment ships inside
           the built pages, so it names no internal identifiers. -->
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


# ---------- event calendar (site/data/events.json) -------------------------
#
# One data file drives three surfaces: the Next up widget on act-now.html, the
# compact next-up line on the homepage's action callout, and the full calendar
# page. build.py validates the file loudly, filters past events by the build
# date, renders the upcoming events into the marker on each page, and writes
# per-event .ics files plus one combined feed under assets/calendar/.
#
# The levels live in the data so the campaign's encouragement ladder is edited
# in one place. Every event names one level and every rendered event prints the
# level's plain label, never its key. The wear-green reminder rides the event's
# own boolean; the build requires the strongest in-person level to carry it so
# an in-person event cannot ship without the reminder.

EVENTS_FILE = os.path.join(SITE, "data", "events.json")
EVENT_WIDGET_RE = re.compile(
    r'<div\s+data-events-widget="(?P<kind>[^"]+)">\s*</div>')
EASTERN_OFFSETS = (datetime.timedelta(hours=-5), datetime.timedelta(hours=-4))
WEAR_GREEN_REMINDER = "Wear green when you come."
EMPTY_EVENTS_SENTENCE = (
    "No next tank farms workshop has been announced. When one is set, we "
    "will post the date here. Wear green when you come.")
MONTHS = ("Jan.", "Feb.", "March", "April", "May", "June", "July",
          "Aug.", "Sept.", "Oct.", "Nov.", "Dec.")
CALENDAR_PUBLIC_BASE = "https://www.protectsouthportland.org"


def _event_error(message):
    return ValueError(f"{os.path.relpath(EVENTS_FILE, ROOT)}: {message}")


def _parse_eastern(value, field, event_id):
    if not isinstance(value, str) or not value.strip():
        raise _event_error(f"{event_id}: {field} must be an ISO 8601 timestamp")
    try:
        parsed = datetime.datetime.fromisoformat(value)
    except ValueError as exc:
        raise _event_error(
            f"{event_id}: {field} is not ISO 8601: {value!r}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() not in EASTERN_OFFSETS:
        raise _event_error(
            f"{event_id}: {field} needs the Eastern offset (-05:00 or -04:00), "
            f"got {value!r}")
    return parsed


def load_events(path=None):
    """Read and validate the event data. Returns (levels, events)."""
    source = path or EVENTS_FILE
    label = os.path.relpath(source, ROOT) if source.startswith(ROOT) else source
    try:
        raw = json.load(open(source, encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"{label}: cannot read event data: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"{label}: invalid JSON at line {exc.lineno}: {exc.msg}") from exc
    if not isinstance(raw, dict):
        raise ValueError(f"{label}: top level must be an object")
    levels = raw.get("levels")
    events = raw.get("events")
    if not isinstance(levels, dict) or not levels:
        raise ValueError(f"{label}: levels must be a non-empty object")
    if not isinstance(events, list):
        raise ValueError(f"{label}: events must be a list")
    clean_levels = {}
    for key, level in levels.items():
        if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_-]*", key):
            raise ValueError(f"{label}: bad level key {key!r}")
        if not isinstance(level, dict):
            raise ValueError(f"{label}: level {key!r} must be an object")
        entry = {}
        for field in ("label", "action"):
            value = level.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(
                    f"{label}: level {key!r} needs a non-empty {field}")
            entry[field] = value.strip()
        rank = level.get("rank")
        if not isinstance(rank, int) or isinstance(rank, bool):
            raise ValueError(f"{label}: level {key!r} needs an integer rank")
        entry["rank"] = rank
        clean_levels[key] = entry
    seen = set()
    clean_events = []
    for index, event in enumerate(events, 1):
        if not isinstance(event, dict):
            raise ValueError(f"{label}: event {index} must be an object")
        event_id = event.get("id")
        if not isinstance(event_id, str) or not re.fullmatch(
                r"[a-z0-9][a-z0-9-]*", event_id):
            raise ValueError(
                f"{label}: event {index} needs a lowercase id safe for a filename")
        if event_id in seen:
            raise _event_error(f"duplicate event id {event_id!r}")
        seen.add(event_id)
        start = _parse_eastern(event.get("start"), "start", event_id)
        end = _parse_eastern(event.get("end"), "end", event_id)
        if end < start:
            raise _event_error(f"{event_id}: end is before start")
        clean = {
            "id": event_id,
            "start": event["start"],
            "start_dt": start,
            "end": event["end"],
            "end_dt": end,
        }
        for field in ("title", "kind", "where", "description"):
            value = event.get(field)
            if not isinstance(value, str) or not value.strip():
                raise _event_error(f"{event_id}: missing {field}")
            if "\n" in value:
                raise _event_error(f"{event_id}: {field} must be one line")
            clean[field] = value.strip()
        level = event.get("encouragement")
        if level not in clean_levels:
            raise _event_error(
                f"{event_id}: encouragement {level!r} is not one of the levels")
        clean["encouragement"] = level
        wear_green = event.get("wear_green")
        if not isinstance(wear_green, bool):
            raise _event_error(f"{event_id}: wear_green must be true or false")
        clean["wear_green"] = wear_green
        details = event.get("details")
        if details is not None:
            if not isinstance(details, dict):
                raise _event_error(f"{event_id}: details must be an object")
            detail_label = details.get("label")
            detail_url = details.get("url")
            if not isinstance(detail_label, str) or not detail_label.strip():
                raise _event_error(f"{event_id}: details needs a label")
            if not isinstance(detail_url, str) or not detail_url.startswith(
                    ("https://", "http://")):
                raise _event_error(f"{event_id}: details needs an http(s) url")
            clean["details"] = {
                "label": detail_label.strip(),
                "url": detail_url.strip(),
            }
        clean_events.append(clean)
    clean_events.sort(key=lambda item: (item["start_dt"], item["id"]))
    return clean_levels, clean_events


def upcoming_events(events, today):
    """Events whose end date has not passed by the build day."""
    return [event for event in events
            if event["end_dt"].date() >= today]


def _format_event_time(value):
    hour = value.hour % 12 or 12
    minute = f":{value.minute:02d}" if value.minute else ""
    meridiem = "a.m." if value.hour < 12 else "p.m."
    return f"{hour}{minute} {meridiem}"


def _format_event_day(value):
    return (f"{value.strftime('%A')}, {MONTHS[value.month - 1]} "
            f"{value.day}, {value.year}")


def _format_event_when(event):
    start, end = event["start_dt"], event["end_dt"]
    if start.date() == end.date():
        if start == end:
            return f"{_format_event_day(start)}, {_format_event_time(start)}"
        return (f"{_format_event_day(start)}, {_format_event_time(start)} to "
                f"{_format_event_time(end)}")
    return (f"{_format_event_day(start)}, {_format_event_time(start)} to "
            f"{_format_event_day(end)}, {_format_event_time(end)}")


def _invite_details(event, level):
    lines = [event["description"], level["action"]]
    if event["wear_green"]:
        lines.append(WEAR_GREEN_REMINDER)
    if event.get("details"):
        lines.append(f"{event['details']['label']}: {event['details']['url']}")
    return "\n".join(lines)


def google_calendar_url(event, level):
    start = event["start_dt"].astimezone(datetime.timezone.utc)
    end = event["end_dt"].astimezone(datetime.timezone.utc)
    params = {
        "action": "TEMPLATE",
        "text": event["title"],
        "dates": f"{start.strftime('%Y%m%dT%H%M%SZ')}/"
                 f"{end.strftime('%Y%m%dT%H%M%SZ')}",
        "location": event["where"],
        "details": _invite_details(event, level),
    }
    return "https://calendar.google.com/render?" + urllib.parse.urlencode(
        params, quote_via=urllib.parse.quote)


def _ics_escape(value):
    return (value.replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\n", "\\n"))


def _ics_fold(line):
    """Fold a content line at 75 octets per RFC 5545."""
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    pieces = []
    current = ""
    limit = 75
    for char in line:
        if len((current + char).encode("utf-8")) > limit:
            pieces.append(current)
            current = " " + char
            limit = 75
        else:
            current += char
    if current:
        pieces.append(current)
    return "\r\n".join(pieces)


ICS_TIMEZONE = (
    "BEGIN:VTIMEZONE",
    "TZID:America/New_York",
    "BEGIN:STANDARD",
    "DTSTART:19701101T020000",
    "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU",
    "TZOFFSETFROM:-0400",
    "TZOFFSETTO:-0500",
    "TZNAME:EST",
    "END:STANDARD",
    "BEGIN:DAYLIGHT",
    "DTSTART:19700308T020000",
    "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU",
    "TZOFFSETFROM:-0500",
    "TZOFFSETTO:-0400",
    "TZNAME:EDT",
    "END:DAYLIGHT",
    "END:VTIMEZONE",
)


def _ics_vevent(event, level):
    start, end = event["start_dt"], event["end_dt"]
    stamp = start.astimezone(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VEVENT",
        f"UID:{event['id']}@protectsouthportland.org",
        f"DTSTAMP:{stamp}",
        "DTSTART;TZID=America/New_York:" + start.strftime("%Y%m%dT%H%M%S"),
    ]
    if end > start:
        lines.append("DTEND;TZID=America/New_York:" +
                     end.strftime("%Y%m%dT%H%M%S"))
    else:
        lines.append("DURATION:PT0S")
    lines.extend([
        "SUMMARY:" + _ics_escape(event["title"]),
        "LOCATION:" + _ics_escape(event["where"]),
        "DESCRIPTION:" + _ics_escape(_invite_details(event, level)),
    ])
    if event.get("details"):
        lines.append("URL:" + event["details"]["url"])
    lines.append("END:VEVENT")
    return lines


def render_event_ics(event, level):
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Protect South Portland//Event Calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        *ICS_TIMEZONE,
        *_ics_vevent(event, level),
        "END:VCALENDAR",
    ]
    return "".join(_ics_fold(line) + "\r\n" for line in lines)


def render_events_feed(events, levels):
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Protect South Portland//Event Calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Protect South Portland events",
        *ICS_TIMEZONE,
    ]
    for event in events:
        lines.extend(_ics_vevent(event, levels[event["encouragement"]]))
    lines.append("END:VCALENDAR")
    return "".join(_ics_fold(line) + "\r\n" for line in lines)


def write_event_assets(out_dir, events, levels):
    papers_dir = os.path.join(out_dir, "assets", "calendar")
    events_dir = os.path.join(papers_dir, "events")
    if os.path.isdir(events_dir):
        shutil.rmtree(events_dir)
    os.makedirs(events_dir, exist_ok=True)
    for event in events:
        path = os.path.join(events_dir, event["id"] + ".ics")
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(render_event_ics(event, levels[event["encouragement"]]))
    with open(os.path.join(papers_dir, "psp-events.ics"), "w",
              encoding="utf-8", newline="") as fh:
        fh.write(render_events_feed(events, levels))


def _esc(value):
    return html.escape(str(value), quote=True)


def _event_attrs(event):
    return (f'data-event data-event-id="{_esc(event["id"])}" '
            f'data-event-start="{_esc(event["start"])}" '
            f'data-event-end="{_esc(event["end"])}"')


def _event_level_html(level):
    return (f'<span class="event-level__label">{_esc(level["label"])}</span> '
            f'<span class="event-action">{_esc(level["action"])}</span>')


def _event_wear_html(event):
    if not event["wear_green"]:
        return ""
    return f'\n      <p class="event-wear">{_esc(WEAR_GREEN_REMINDER)}</p>'


def _event_details_html(event):
    details = event.get("details")
    if not details:
        return ""
    return (f'\n      <p class="event-details"><a href="{_esc(details["url"])}" '
            f'target="_blank" rel="noopener">{_esc(details["label"])}</a></p>')


def render_cal_add(event, level):
    gcal = _esc(google_calendar_url(event, level))
    ics_rel = f'assets/calendar/events/{event["id"]}.ics'
    ics_url = f'{CALENDAR_PUBLIC_BASE}/{ics_rel}'
    return f'''<details class="cal-add">
  <summary class="btn btn--light">Add to Calendar</summary>
  <div class="cal-add__menu">
    <button class="cal-add__close" type="button" aria-label="Close calendar">&times;</button>
    <a href="{gcal}" target="_blank" rel="noopener">Google Calendar</a>
    <a href="{_esc(ics_rel)}" download="{_esc(event["id"])}.ics">Apple / download .ics</a>
    <div class="cal-add__other">
      <span>Other: copy link</span>
      <span class="cal-add__hint">Copy this link into your calendar app.</span>
      <code>{_esc(ics_url)}</code>
    </div>
  </div>
</details>'''


def _next_event_level_html(level):
    """The next widget's encouragement line without repeating its own label.

    The level label and its action sentence can open with the same words
    ("Come in person" / "Come in person and speak up if you feel comfortable.").
    The action sentence already carries the level, so the next widget renders
    it once; other levels keep both, with the label as its own line above the
    action sentence.
    """
    label = level["label"].strip()
    action = level["action"].strip()
    action_html = f'<span class="event-action">{_esc(action)}</span>'
    if label.lower() in action.lower():
        return action_html
    return (f'<span class="event-level__label">{_esc(label)}</span> '
            + action_html)


def _render_next_event(event, levels):
    level = levels[event["encouragement"]]
    return f'''<article class="next-up__event" {_event_attrs(event)}>
      <p class="event-when"><time datetime="{_esc(event["start"])}">{_esc(_format_event_when(event))}</time></p>
      <p class="next-up__title"><strong>{_esc(event["title"])}</strong></p>
      <p class="event-kind">{_esc(event["kind"])}</p>
      <p class="event-where">{_esc(event["where"])}</p>
      <p class="event-description">{_esc(event["description"])}</p>
      <p class="event-level">{_next_event_level_html(level)}</p>{_event_wear_html(event)}{_event_details_html(event)}
      <div class="next-up__actions">{render_cal_add(event, level)}</div>
    </article>'''


def _render_compact_event(event, levels):
    level = levels[event["encouragement"]]
    wear = (f'\n      <p class="next-up__wear">{_esc(WEAR_GREEN_REMINDER)}</p>'
            if event["wear_green"] else "")
    return f'''<div class="next-up__event" {_event_attrs(event)}>
      <p class="next-up__line"><time datetime="{_esc(event["start"])}">{_esc(_format_event_when(event))}</time></p>
      <h4 class="next-up__name">{_esc(event["title"])}</h4>
      <p class="next-up__meta">{_esc(event["where"])}. <span class="event-level__label">{_esc(level["label"])}</span></p>{wear}
      <p class="next-up__links"><a href="calendar.html">Full calendar</a></p>
    </div>'''


def _render_calendar_event(event, levels):
    level = levels[event["encouragement"]]
    return f'''<li class="calendar-event" {_event_attrs(event)}>
      <p class="event-when"><time datetime="{_esc(event["start"])}">{_esc(_format_event_when(event))}</time></p>
      <h3 class="calendar-event__title">{_esc(event["title"])}</h3>
      <p class="event-kind">{_esc(event["kind"])}</p>
      <p class="event-where">{_esc(event["where"])}</p>
      <p class="event-description">{_esc(event["description"])}</p>
      <p class="event-level">{_event_level_html(level)}</p>{_event_wear_html(event)}{_event_details_html(event)}
      <div class="event-actions">{render_cal_add(event, level)}</div>
    </li>'''


def _empty_state(hidden, with_compact_links=False):
    flag = " hidden" if hidden else ""
    links = ('\n      <p class="next-up__links"><a href="calendar.html">'
             'Full calendar</a></p>'
             if with_compact_links else "")
    return (f'<div class="next-up__empty" data-events-empty{flag}>'
            f'<p>{_esc(EMPTY_EVENTS_SENTENCE)}</p>{links}</div>')


def render_event_widget(kind, events, levels):
    if kind == "next":
        body = []
        if events:
            for index, event in enumerate(events):
                hidden = " hidden" if index else ""
                article = _render_next_event(event, levels)
                body.append(article.replace(
                    'class="next-up__event"',
                    f'class="next-up__event"{hidden}', 1))
            body.append(_empty_state(True))
        else:
            body.append(_empty_state(False))
        return ('<div class="next-up" data-events-widget="next">\n'
                '      <p class="next-up__label">Next up</p>\n      '
                + "\n      ".join(body) +
                '\n      <p class="next-up__more"><a href="calendar.html">'
                'See the full calendar</a></p>\n    </div>')
    if kind == "compact":
        body = []
        if events:
            for index, event in enumerate(events):
                hidden = " hidden" if index else ""
                card = _render_compact_event(event, levels)
                body.append(card.replace(
                    'class="next-up__event"',
                    f'class="next-up__event"{hidden}', 1))
            body.append(_empty_state(True, with_compact_links=True))
        else:
            body.append(_empty_state(False, with_compact_links=True))
        return ('<div class="next-up next-up--compact" data-events-widget="compact">\n'
                '      <p class="next-up__label">Next up</p>\n      '
                + "\n      ".join(body) + '\n    </div>')
    if kind == "calendar":
        subscribe = ('<p class="calendar-subscribe"><a href="assets/calendar/'
                     'psp-events.ics">Download all upcoming events (.ics)</a></p>'
                     if events else "")
        if events:
            listing = "\n".join(_render_calendar_event(event, levels)
                                for event in events)
            items = f'<ol class="calendar-list__items" data-events-list>\n{listing}\n</ol>'
        else:
            items = '<ol class="calendar-list__items" data-events-list></ol>'
        return ('<div class="calendar-list" data-events-widget="calendar">\n'
                '    <h2>Upcoming events</h2>\n'
                f'    {subscribe}\n    {items}\n    '
                + _empty_state(bool(events)) +
                '\n  </div>')
    raise ValueError(f"unknown event widget kind {kind!r}")


EVENTS_SCRIPT = """(function () {
  var now = new Date();
  var items = document.querySelectorAll('[data-event]');
  for (var i = 0; i < items.length; i++) {
    var end = items[i].getAttribute('data-event-end');
    if (end && new Date(end) < now) items[i].hidden = true;
  }
  var widgets = document.querySelectorAll('[data-events-widget]');
  for (var w = 0; w < widgets.length; w++) {
    var widget = widgets[w];
    var kind = widget.getAttribute('data-events-widget');
    var widgetItems = widget.querySelectorAll('[data-event]');
    if (kind === 'next' || kind === 'compact') {
      var shown = null;
      for (var j = 0; j < widgetItems.length; j++) {
        var candidate = widgetItems[j];
        var candidateEnd = candidate.getAttribute('data-event-end');
        var expired = candidateEnd && new Date(candidateEnd) < now;
        if (!shown && !expired) {
          shown = candidate;
          candidate.hidden = false;
        } else {
          candidate.hidden = true;
        }
      }
      var empty = widget.querySelector('[data-events-empty]');
      if (empty) empty.hidden = shown !== null;
    } else if (kind === 'calendar') {
      var anyAlive = false;
      for (var k = 0; k < widgetItems.length; k++) {
        if (!widgetItems[k].hidden) anyAlive = true;
      }
      var calEmpty = widget.querySelector('[data-events-empty]');
      if (calEmpty) calEmpty.hidden = anyAlive;
    }
  }
  var pops = document.querySelectorAll('.cal-add');
  if (!pops.length) return;
  document.addEventListener('click', function (event) {
    for (var p = 0; p < pops.length; p++) {
      if (pops[p].open && !pops[p].contains(event.target)) pops[p].open = false;
    }
  });
  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Escape') return;
    for (var p = 0; p < pops.length; p++) {
      if (pops[p].open) {
        pops[p].open = false;
        var summary = pops[p].querySelector('summary');
        if (summary) summary.focus();
      }
    }
  });
  for (var q = 0; q < pops.length; q++) {
    (function (pop) {
      pop.addEventListener('toggle', function () {
        if (!pop.open) return;
        for (var r = 0; r < pops.length; r++) {
          if (pops[r] !== pop) pops[r].open = false;
        }
      });
      var closeButton = pop.querySelector('.cal-add__close');
      if (closeButton) closeButton.addEventListener('click', function () {
        pop.open = false;
        var summary = pop.querySelector('summary');
        if (summary) summary.focus();
      });
    })(pops[q]);
  }
})();"""


SHARE_SCRIPT = """(function () {
  var box = document.querySelector('.share-letter');
  if (!box) return;
  var summary = box.querySelector('summary');
  var close = box.querySelector('.share-letter__close');
  var copy = box.querySelector('.share-letter__copy');
  var status = box.querySelector('.share-letter__status');
  var fallback = box.querySelector('.share-letter__url');
  var url = box.getAttribute('data-share-url') || '';
  if (!summary || !copy || !status || !fallback || !url) return;
  var shareLinks = box.querySelectorAll('.share-letter__menu a');
  function reset() {
    status.textContent = '';
    fallback.hidden = true;
  }
  function showFallback() {
    status.textContent = 'Copying is not available in this browser. Copy the link below.';
    fallback.hidden = false;
  }
  function copyLink() {
    reset();
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      navigator.clipboard.writeText(url).then(function () {
        status.textContent = 'Link copied.';
      }, showFallback);
    } else {
      showFallback();
    }
  }
  copy.addEventListener('click', copyLink);
  if (close) close.addEventListener('click', function () {
    box.open = false;
    summary.focus();
  });
  for (var i = 0; i < shareLinks.length; i++) {
    shareLinks[i].addEventListener('click', function () {
      box.open = false;
    });
  }
  box.addEventListener('toggle', function () {
    if (box.open) reset();
  });
  document.addEventListener('click', function (event) {
    if (box.open && !box.contains(event.target)) box.open = false;
  });
  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Escape' || !box.open) return;
    box.open = false;
    summary.focus();
  });
})();"""


def apply_share_letter(body: str) -> str:
    """Inject the share disclosure's script when a page carries one.

    The social, email and noscript paths work without scripting; the script
    adds copy-link, Escape, click-outside and close-button behavior. Scoped
    by the .share-letter class so no page name is hard-coded here.
    """
    if 'class="share-letter"' not in body:
        return body
    return body + "\n<script>\n" + SHARE_SCRIPT + "\n</script>"


def apply_event_widgets(body, events, levels):
    matches = list(EVENT_WIDGET_RE.finditer(body))
    if not matches:
        return body
    out, last = [], 0
    for match in matches:
        out.append(body[last:match.start()])
        out.append(render_event_widget(match.group("kind"), events, levels))
        last = match.end()
    out.append(body[last:])
    return "".join(out) + "\n<script>\n" + EVENTS_SCRIPT + "\n</script>"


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

    `today` selects the alert banner and upcoming events. The default is the
    campaign's local date, not the build host's UTC date, so an Eastern-time
    laptop and a UTC CI runner produce the same tree at midnight UTC. A banner
    ships only inside its window; when none is open the alert slot is empty.
    """
    if today is None:
        today = datetime.datetime.now(ZoneInfo("America/New_York")).date()
    alert = render_alert(active_banner(BANNERS, today))
    event_levels, all_events = load_events()
    upcoming = upcoming_events(all_events, today)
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
        try:
            body = apply_event_widgets(body, upcoming, event_levels)
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from exc
        body = apply_share_letter(body)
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
    write_event_assets(out_dir, upcoming, event_levels)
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
