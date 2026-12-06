#!/usr/bin/env python3
"""Content and date regression guards over a built site tree.

Four rule sets, each read from a committed JSON file under tools/guard_data/:

- retired_phrases: copy the campaign retired. A phrase fails from its
  retired_on date unless the page is listed in allowed_paths.
- dated_claims: a literal or regex that stops being true on a date. It fails
  from expires_on, the first day it is stale, outside allowed_paths.
- contacts: a seat holder's address. It fails after serves_through when a
  page presents the address as current, or when a mailto cc/bcc still
  copies it. A row that carries a historical marker ("through Dec. 6",
  "served through") is a dated record, not a current seat, so it passes;
  the cc/bcc check still fails. The general council address is never a
  contact entry, so it stays valid everywhere.
- shared_blocks: one block carried by several pages. It fails when a listed
  page drops the block or when the copies are not byte-identical.

The rules are data: a retirement, an expiry, or a seat change is an edit to
a JSON file with a reason and a date, not a new test. Exit non-zero on any
finding, so a copy defect fails a push without a human reading the page.

Stdlib only. The tree is the built output (docs/ by default). --today pins
the clock so tests and the production canary can check a fixed date.
"""
import argparse
import datetime
import difflib
import html
import json
import os
import re
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_TREE = os.path.join(ROOT, "docs")
DEFAULT_DATA = os.path.join(ROOT, "tools", "guard_data")

RULE_FILES = (
    "retired_phrases.json",
    "dated_claims.json",
    "contacts.json",
    "shared_blocks.json",
)
TEXT_RULESETS = ("retired_phrases", "dated_claims", "contacts")

# The one address that never expires. It is structural: a contact entry may
# not name it, so the guard can never be tuned to flag the general inbox.
GENERAL_COUNCIL_ADDRESS = "citycouncil@southportland.gov"

MAILTO_RE = re.compile(r'href="(?P<href>mailto:[^"]*)"', re.IGNORECASE)


class ConfigError(ValueError):
    """Unusable rule data, tree, or clock. Loud, never a silent pass."""


class Finding:
    """One failure: page, rule, matched text, and the data entry that fired."""

    __slots__ = ("path", "rule", "entry_id", "matched", "detail", "line")

    def __init__(self, path, rule, entry_id, matched, detail, line=None):
        self.path = path
        self.rule = rule
        self.entry_id = entry_id
        self.matched = matched
        self.detail = detail
        self.line = line

    def __str__(self):
        at = f" at line {self.line}" if self.line else ""
        return (f"{self.path}: {self.rule} [{self.entry_id}]: "
                f"matched {json.dumps(self.matched, ensure_ascii=False)}{at}: "
                f"{self.detail}")


# ---------- rule data ----------

def _bad(source, index, message):
    return ConfigError(f"{source} entry {index}: {message}")


def _expect_str(entry, key, source, index):
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise _bad(source, index, f"{key} must be a non-empty string")
    return value.strip()


def _expect_date(entry, key, source, index):
    value = entry.get(key)
    if not isinstance(value, str):
        raise _bad(source, index, f"{key} must be an ISO date (YYYY-MM-DD)")
    try:
        return datetime.date.fromisoformat(value)
    except ValueError as exc:
        raise _bad(source, index,
                   f"{key} is not an ISO date (YYYY-MM-DD): {value!r}") from exc


def _expect_paths(entry, source, index):
    value = entry.get("allowed_paths")
    if not isinstance(value, list):
        raise _bad(source, index, "allowed_paths must be a JSON array")
    paths = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise _bad(source, index, "allowed_paths entries must be paths")
        path = item.strip().replace(os.sep, "/")
        while path.startswith("./"):
            path = path[2:]
        if not path or os.path.isabs(path) or ".." in path.split("/"):
            raise _bad(source, index,
                       f"allowed_paths entry is not a tree-relative path: {item!r}")
        paths.append(path)
    return paths


def _prepare_retired(source, index, entry):
    if not isinstance(entry, dict):
        raise _bad(source, index, "entry must be an object")
    prepared = {
        "id": _expect_str(entry, "id", source, index),
        "phrase": _expect_str(entry, "phrase", source, index),
        "retired_on": _expect_date(entry, "retired_on", source, index),
        "reason": _expect_str(entry, "reason", source, index),
        "allowed_paths": _expect_paths(entry, source, index),
    }
    return prepared


def _prepare_dated(source, index, entry):
    if not isinstance(entry, dict):
        raise _bad(source, index, "entry must be an object")
    has_match = "match" in entry
    has_pattern = "pattern" in entry
    if has_match == has_pattern:
        raise _bad(source, index, "give exactly one of match or pattern")
    prepared = {
        "id": _expect_str(entry, "id", source, index),
        "expires_on": _expect_date(entry, "expires_on", source, index),
        "allowed_paths": _expect_paths(entry, source, index),
        "note": _expect_str(entry, "note", source, index),
    }
    if has_match:
        prepared["match"] = _expect_str(entry, "match", source, index)
    else:
        pattern = _expect_str(entry, "pattern", source, index)
        try:
            prepared["_pattern"] = re.compile(pattern, re.IGNORECASE | re.DOTALL)
        except re.error as exc:
            raise _bad(source, index, f"pattern does not compile: {exc}") from exc
    return prepared


def _prepare_contact(source, index, entry):
    if not isinstance(entry, dict):
        raise _bad(source, index, "entry must be an object")
    address = _expect_str(entry, "address", source, index)
    if address.casefold() == GENERAL_COUNCIL_ADDRESS:
        raise _bad(source, index,
                   "the general council address is always valid and cannot "
                   "be a contact entry")
    markers = entry.get("historical_markers")
    if not isinstance(markers, list):
        raise _bad(source, index,
                   "historical_markers must be a JSON array (it may be empty)")
    clean_markers = []
    for marker in markers:
        if not isinstance(marker, str) or not marker.strip():
            raise _bad(source, index,
                       "historical_markers entries must be non-empty strings")
        clean_markers.append(marker.strip())
    return {
        "id": _expect_str(entry, "id", source, index),
        "seat": _expect_str(entry, "seat", source, index),
        "name": _expect_str(entry, "name", source, index),
        "address": address,
        "_address": address.casefold(),
        "serves_through": _expect_date(entry, "serves_through", source, index),
        "next_holder": _expect_str(entry, "next_holder", source, index),
        "historical_markers": clean_markers,
        "allowed_paths": _expect_paths(entry, source, index),
    }


def _prepare_shared(source, index, entry):
    if not isinstance(entry, dict):
        raise _bad(source, index, "entry must be an object")
    pages = entry.get("pages")
    if not isinstance(pages, list) or len(pages) < 2:
        raise _bad(source, index,
                   "pages must list at least two pages that share the block")
    clean_pages = []
    for page in pages:
        if not isinstance(page, str) or not page.strip():
            raise _bad(source, index, "pages entries must be paths")
        clean_pages.append(page.strip().replace(os.sep, "/"))
    pattern = _expect_str(entry, "pattern", source, index)
    try:
        compiled = re.compile(pattern, re.IGNORECASE | re.DOTALL)
    except re.error as exc:
        raise _bad(source, index, f"pattern does not compile: {exc}") from exc
    if "block" not in compiled.groupindex:
        raise _bad(source, index,
                   "pattern needs a named group (?P<block>...) around the block")
    return {
        "name": _expect_str(entry, "name", source, index),
        "pages": clean_pages,
        "_pattern": compiled,
        "note": _expect_str(entry, "note", source, index),
    }


PREPARERS = {
    "retired_phrases": _prepare_retired,
    "dated_claims": _prepare_dated,
    "contacts": _prepare_contact,
    "shared_blocks": _prepare_shared,
}


def load_rules(data_dir):
    """Load and validate all four rule files. Any problem is a ConfigError."""
    rules = {}
    for filename in RULE_FILES:
        name = filename[:-5]
        path = os.path.join(data_dir, filename)
        try:
            with open(path, encoding="utf-8") as handle:
                raw = json.load(handle)
        except OSError as exc:
            raise ConfigError(
                f"{filename}: cannot read the rule file: {exc.strerror or exc}"
            ) from exc
        except json.JSONDecodeError as exc:
            raise ConfigError(
                f"{filename}: invalid JSON at line {exc.lineno}: {exc.msg}"
            ) from exc
        if not isinstance(raw, list):
            raise ConfigError(f"{filename}: the file must hold a JSON array")
        prepare = PREPARERS[name]
        entries = [prepare(filename, index, entry)
                   for index, entry in enumerate(raw, 1)]
        key = "name" if name == "shared_blocks" else "id"
        seen = set()
        for entry in entries:
            if entry[key] in seen:
                raise ConfigError(
                    f"{filename}: duplicate {key} {entry[key]!r}")
            seen.add(entry[key])
        rules[name] = entries
    return rules


# ---------- tree reading ----------

def iter_pages(tree_dir):
    """(tree-relative path, text) for every HTML page, sorted."""
    if not os.path.isdir(tree_dir):
        raise ConfigError(f"{tree_dir}: not a directory")
    pages = []
    for dirpath, dirnames, filenames in os.walk(tree_dir):
        dirnames[:] = sorted(name for name in dirnames if name != ".git")
        for filename in sorted(filenames):
            if not filename.lower().endswith(".html"):
                continue
            path = os.path.join(dirpath, filename)
            rel = os.path.relpath(path, tree_dir).replace(os.sep, "/")
            try:
                with open(path, encoding="utf-8") as handle:
                    text = handle.read()
            except OSError as exc:
                raise ConfigError(f"{rel}: cannot read the page: {exc}") from exc
            except UnicodeDecodeError as exc:
                raise ConfigError(f"{rel}: the page is not UTF-8: {exc}") from exc
            pages.append((rel, text))
    return pages


def _line_number(text, index):
    return text.count("\n", 0, index) + 1


def _snippet(text, limit=160):
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[:limit] + "..."


def _allowed(path, allowed_paths):
    return path.replace(os.sep, "/") in allowed_paths


def _mailto_cc(text):
    """(lowercased address, index of the mailto) for every cc/bcc entry."""
    found = []
    for match in MAILTO_RE.finditer(text):
        href = html.unescape(match.group("href"))
        _, _, query = href.partition("?")
        for key, values in urllib.parse.parse_qs(query).items():
            if key.casefold() not in ("cc", "bcc"):
                continue
            for value in values:
                for address in re.split(r"[,;]", value):
                    address = address.strip().casefold()
                    if address:
                        found.append((address, match.start()))
    return found


# A date like "Dec. 6" must not end a sentence, so the boundary needs a
# period followed by whitespace and an uppercase letter or a tag. A <br> or
# a newline also ends the sentence.
SENTENCE_BOUNDARY_RE = re.compile(
    r"(?<=[.!?])\s+(?=[A-Z<])|<br\s*/?>|\n", re.IGNORECASE)


def _enclosing_tag(text, index, tag):
    """The enclosing <tag>...</tag> around index, or None.

    Only an element that opens before the address and closes after it counts;
    a previous sibling's close tag disqualifies an earlier open, so a marker
    in one list item cannot excuse an address in the next.
    """
    folded = text.casefold()
    opened = folded.rfind(f"<{tag}", 0, index)
    if opened == -1:
        return None
    closed = folded.find(f"</{tag}>", index)
    if closed == -1:
        return None
    previous_close = folded.rfind(f"</{tag}>", 0, index)
    if previous_close > opened:
        return None
    return text[opened:closed + len(tag) + 3]


def _sentence_context(text, index):
    """The sentence around index, with date abbreviations left intact."""
    start = 0
    for boundary in SENTENCE_BOUNDARY_RE.finditer(text, 0, index):
        start = boundary.end()
    after = SENTENCE_BOUNDARY_RE.search(text, index)
    end = after.start() if after else len(text)
    return text[start:end]


def _contact_context(text, index):
    """The list item holding the address, else its sentence."""
    return _enclosing_tag(text, index, "li") or _sentence_context(text, index)


def _has_history_marker(context, markers):
    folded = context.casefold()
    return any(marker.casefold() in folded for marker in markers)


# ---------- rule checks ----------

def _check_retired(text, path, entries, today):
    findings = []
    folded = text.casefold()
    for entry in entries:
        if today < entry["retired_on"]:
            continue
        if _allowed(path, entry["allowed_paths"]):
            continue
        index = folded.find(entry["phrase"].casefold())
        if index == -1:
            continue
        findings.append(Finding(
            path, "retired_phrases", entry["id"], entry["phrase"],
            f"retired {entry['retired_on'].isoformat()}: {entry['reason']}",
            _line_number(text, index)))
    return findings


def _check_dated(text, path, entries, today):
    findings = []
    folded = text.casefold()
    for entry in entries:
        if today < entry["expires_on"]:
            continue
        if _allowed(path, entry["allowed_paths"]):
            continue
        if "_pattern" in entry:
            match = entry["_pattern"].search(text)
            if match is None:
                continue
            matched, index = match.group(0), match.start()
        else:
            index = folded.find(entry["match"].casefold())
            if index == -1:
                continue
            matched = entry["match"]
        findings.append(Finding(
            path, "dated_claims", entry["id"], _snippet(matched),
            f"expired {entry['expires_on'].isoformat()}: {entry['note']}",
            _line_number(text, index)))
    return findings


def _check_contacts(text, path, entries, today):
    findings = []
    folded = text.casefold()
    cc_addresses = _mailto_cc(text)
    for entry in entries:
        if today <= entry["serves_through"]:
            continue
        ended = entry["serves_through"].isoformat()
        for address, index in cc_addresses:
            if address != entry["_address"]:
                continue
            findings.append(Finding(
                path, "contacts", entry["id"], entry["address"],
                f"mailto cc/bcc still copies {entry['name']}, whose "
                f"{entry['seat']} term ended {ended}; "
                f"{entry['next_holder']} is the current holder",
                _line_number(text, index)))
            break
        if _allowed(path, entry["allowed_paths"]):
            continue
        position = folded.find(entry["_address"])
        current = None
        while position != -1:
            if not _has_history_marker(_contact_context(text, position),
                                       entry["historical_markers"]):
                current = position
                break
            position = folded.find(
                entry["_address"], position + len(entry["_address"]))
        if current is None:
            continue
        findings.append(Finding(
            path, "contacts", entry["id"], entry["address"],
            f"presented as the current {entry['seat']} seat, but "
            f"{entry['name']}'s term ended {ended}; "
            f"{entry['next_holder']} is the current holder",
            _line_number(text, current)))
    return findings


CHECKERS = {
    "retired_phrases": _check_retired,
    "dated_claims": _check_dated,
    "contacts": _check_contacts,
}


def check_text(text, path, rules, today, rulesets=TEXT_RULESETS):
    """Findings for one page's text. The canary calls this with the first two
    rule sets only, because a fetched page has no sibling pages to compare."""
    findings = []
    for name in rulesets:
        findings.extend(CHECKERS[name](text, path, rules[name], today))
    return findings


def _first_difference(baseline_page, baseline, page, block):
    diff = difflib.unified_diff(
        baseline.splitlines(), block.splitlines(),
        fromfile=baseline_page, tofile=page, lineterm="", n=0)
    changed = [line for line in diff
               if line[:1] in "+-" and not line.startswith(("+++", "---"))]
    return changed[0].strip() if changed else "the bytes differ without a line change"


def check_shared_blocks(pages, entries):
    findings = []
    by_path = dict(pages)
    for entry in entries:
        blocks = {}
        for page in entry["pages"]:
            text = by_path.get(page)
            if text is None:
                findings.append(Finding(
                    page, "shared_blocks", entry["name"], entry["name"],
                    "the page is not in the tree, so the listed block is missing"))
                continue
            match = entry["_pattern"].search(text)
            if match is None:
                findings.append(Finding(
                    page, "shared_blocks", entry["name"], entry["name"],
                    "the listed block is missing from the page"))
                continue
            blocks[page] = match.group("block")
        if len(blocks) < 2:
            continue
        baseline_page = next(page for page in entry["pages"] if page in blocks)
        baseline = blocks[baseline_page]
        for page in entry["pages"]:
            if page == baseline_page or page not in blocks:
                continue
            if blocks[page] == baseline:
                continue
            findings.append(Finding(
                page, "shared_blocks", entry["name"], entry["name"],
                f"the block differs from {baseline_page}: "
                f"{_first_difference(baseline_page, baseline, page, blocks[page])}"))
    return findings


def check_tree(tree_dir, rules, today):
    """(sorted findings, page count) for a built tree."""
    pages = iter_pages(tree_dir)
    findings = []
    for path, text in pages:
        findings.extend(check_text(text, path, rules, today))
    findings.extend(check_shared_blocks(pages, rules["shared_blocks"]))
    findings.sort(key=lambda found: (found.path, found.rule, found.entry_id,
                                     found.matched))
    return findings, len(pages)


# ---------- command line ----------

def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Check a built site tree for retired copy, expired dated "
                    "claims, stale contact addresses, and shared-block drift.")
    parser.add_argument("--tree", default=DEFAULT_TREE,
                        help="built tree to check (default: docs/)")
    parser.add_argument("--data", default=DEFAULT_DATA,
                        help="directory holding the four rule JSON files "
                             "(default: tools/guard_data/)")
    parser.add_argument("--today", default=None, metavar="YYYY-MM-DD",
                        help="date used for expiry checks (default: today)")
    args = parser.parse_args(argv)

    if args.today is None:
        today = datetime.date.today()
    else:
        try:
            today = datetime.date.fromisoformat(args.today)
        except ValueError:
            parser.error(f"--today expects YYYY-MM-DD, got {args.today!r}")

    try:
        rules = load_rules(args.data)
        findings, page_count = check_tree(args.tree, rules, today)
    except ConfigError as exc:
        print(f"guard_content: config error: {exc}", file=sys.stderr)
        return 2

    if findings:
        print(f"guard_content: {len(findings)} finding(s) in {args.tree} "
              f"at {today.isoformat()}")
        for found in findings:
            print(f"  {found}")
        return 1

    print(f"guard_content: clean: {page_count} page(s) in {args.tree} "
          f"at {today.isoformat()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
