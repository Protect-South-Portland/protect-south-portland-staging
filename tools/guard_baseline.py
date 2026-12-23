#!/usr/bin/env python3
"""Layout-fact and pixel baseline for the deterministic release gate.

The rendered guard (tools/guard_visual.py) proves invariants. This tool proves
that the invariants still resolve to the same geometry they did when the
baseline was recorded, so a silent reflow is a failure even when every rule
still passes.

What the JSON baseline catches that pixels miss
-----------------------------------------------
Pixels cannot name a selector. A JSON baseline records, per page and width,
the bounding box of every match of a declared selector set (the masthead, h1,
main, footer, hero card and photo, CTA buttons, cards, the ask panel, the grid
shells), the computed font size and line height of the type selectors, and
the horizontal-overflow flag. A drift report therefore says which selector
moved, by how much, and what the old and new values are. It is also small,
diffable and reviewable in git, and it survives a font whose glyph shapes
change without its advance widths changing.

What pixels catch that the JSON misses
--------------------------------------
Pixels see everything the selector set does not name: a stray border, a
background that stopped painting, an image that lost its crop, a color that
shifted, a z-index overlap in a region with no declared selector. They are
also the only proof that the page actually rasterized. The pixel pass covers
six key pages (index, act-now, tank-farms, dec-1-workshop, videos, 404) at
412 and 1440, and writes a red-highlighted diff image on failure. The
captures are full-page PNGs at half device scale (0.5): tank-farms alone is
about 22,000px tall, and a 1x PNG baseline for six pages costs tens of
megabytes per platform. The JSON baseline owns CSS-pixel geometry to 2px;
the pixel baseline owns paint, color, cropping and overlap at 2-CSS-pixel
granularity, which keeps the committed evidence reviewable.

Platform baselines
------------------
Both checks are recorded per platform (darwin-arm64, linux-x64). Chromium's
layout math is shared, but text rasterization and scrollbar behavior are not,
and a pixel gate that flakes across operating systems is a gate people learn
to ignore. `--update` records the platform it runs on. The Linux section is
the blocking one because CI runs ubuntu-latest; the darwin section keeps a
local run meaningful. A platform with no committed section fails loud with
the update command rather than passing silently.

Updating is its own commit
--------------------------
`--update` rewrites the baseline and prints what changed. The update MUST be
its own commit, separate from the content or CSS change that caused it, so
history shows the intended reflow as a reviewable diff and a regression can
never ride along inside a baseline refresh. The gate never calls `--update`.

Usage:
  python3 tools/guard_baseline.py                 # check against the baseline
  python3 tools/guard_baseline.py --json out.json
  python3 tools/guard_baseline.py --update        # rewrite this platform's section
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import shutil
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import guard_visual
import pngdiff

ROOT = guard_visual.ROOT
DOCS = guard_visual.DOCS
WIDTHS = guard_visual.WIDTHS
BASELINE_DIR = os.path.join(ROOT, "tests", "guards", "baseline")
LAYOUT_FILE = os.path.join(BASELINE_DIR, "layout.json")
PNG_DIR = os.path.join(BASELINE_DIR, "png")
OUT_DIR = os.path.join(ROOT, "tests", "guards", "out")

# The declared selector set. Each selector may match several elements; the
# index in the recorded list is the match order.
BOX_SELECTORS = (
    ".masthead",
    "header.site",
    "h1",
    "main#content",
    "main",
    ".hero__card",
    ".hero__photo",
    ".hero__headline",
    ".btn--cta",
    ".btn--ghost",
    ".card",
    ".callout--ask",
    ".ask-panel",
    ".ask-steps",
    ".ask-step",
    ".footer",
    ".footer__grid",
    ".alert-strip",
    "#map",
    *guard_visual.CAMPAIGN_HEAD_SELECTORS,
)
TYPE_SELECTORS = guard_visual.TYPE_SELECTORS

PNG_PAGES = ("index.html", "act-now.html", "tank-farms.html",
             "dec-1-workshop.html", "videos.html", "404.html")
PNG_WIDTHS = (412, 1440)

BOX_TOLERANCE = 2.0       # CSS px, position and size
TYPE_TOLERANCE = 0.5      # CSS px, computed font-size and line-height
HEIGHT_TOLERANCE = 12.0   # CSS px, document scrollHeight
PIXEL_SCALE = 0.5         # capture scale: full page, half-resolution pixels
PIXEL_THRESHOLD = 24      # max RGB channel delta before a pixel counts
PIXEL_MAX_RATIO = 0.001   # 0.1% of pixels may differ


class BaselineInfraError(RuntimeError):
    pass


@dataclass
class Drift:
    kind: str
    page: str
    width: int
    message: str
    selector: str | None = None
    old: object = None
    new: object = None
    detail: dict = field(default_factory=dict)


def platform_key():
    machine = platform.machine().lower()
    machine = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64"}.get(
        machine, machine)
    return f"{platform.system().lower()}-{machine}"


def baseline_page_list(docs_dir):
    return [page["path"] for page in guard_visual.discover_pages(docs_dir)]


def record_from_capture(capture):
    boxes = {}
    for item in capture.get("boxes", []):
        boxes.setdefault(item["selector"], []).append(item["rect"])
    type_records = {}
    for item in capture.get("type", []):
        type_records.setdefault(item["selector"], []).append({
            "fontSize": item["fontSize"],
            "lineHeight": item["lineHeight"],
            "fontFamily": item["fontFamily"],
        })
    return {
        "overflow": capture["doc"]["scrollWidth"]
        > capture["doc"]["innerWidth"] + 1,
        "scrollHeight": round(capture["doc"]["scrollHeight"], 2),
        "boxes": boxes,
        "type": type_records,
    }


def records_from_captures(captures):
    records = {}
    for capture in captures:
        records.setdefault(capture["page"], {})[str(capture["width"])] = \
            record_from_capture(capture)
    return records


def load_baseline(path=LAYOUT_FILE):
    if not os.path.exists(path):
        return {"schema": 1, "platforms": {}}
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or "platforms" not in data:
        raise BaselineInfraError(
            f"{path}: not a guard baseline (expected an object with platforms)")
    return data


def _number(value):
    try:
        return float(str(value).removesuffix("px"))
    except (TypeError, ValueError):
        return None


def compare_records(baseline, current, page, width, tolerances=None):
    """Drift entries for one page/width. Empty list = inside tolerance."""
    tol = tolerances or {}
    box_tol = float(tol.get("box_px", BOX_TOLERANCE))
    type_tol = float(tol.get("type_px", TYPE_TOLERANCE))
    height_tol = float(tol.get("height_px", HEIGHT_TOLERANCE))
    drift = []
    if baseline["overflow"] != current["overflow"]:
        drift.append(Drift(
            "overflow", page, width,
            f"overflow flag changed: {baseline['overflow']} -> "
            f"{current['overflow']}",
            old=baseline["overflow"], new=current["overflow"]))
    if abs(baseline["scrollHeight"] - current["scrollHeight"]) > height_tol:
        drift.append(Drift(
            "height", page, width,
            f"document height moved {baseline['scrollHeight']:g} -> "
            f"{current['scrollHeight']:g} (tolerance {height_tol:g}px)",
            old=baseline["scrollHeight"], new=current["scrollHeight"]))

    selectors = sorted(set(baseline["boxes"]) | set(current["boxes"]))
    for selector in selectors:
        old_boxes = baseline["boxes"].get(selector, [])
        new_boxes = current["boxes"].get(selector, [])
        if len(old_boxes) != len(new_boxes):
            drift.append(Drift(
                "box-count", page, width,
                f"{selector}: {len(old_boxes)} box(es) -> {len(new_boxes)}",
                selector=selector, old=len(old_boxes), new=len(new_boxes)))
        for index, (old, new) in enumerate(zip(old_boxes, new_boxes)):
            deltas = {key: round(new[key] - old[key], 2)
                      for key in ("x", "y", "w", "h")}
            if any(abs(delta) > box_tol for delta in deltas.values()):
                drift.append(Drift(
                    "box", page, width,
                    f"{selector}[{index}] moved: x {old['x']:g}->{new['x']:g} "
                    f"y {old['y']:g}->{new['y']:g} w {old['w']:g}->{new['w']:g} "
                    f"h {old['h']:g}->{new['h']:g}",
                    selector=f"{selector}[{index}]", old=old, new=new,
                    detail={"deltas": deltas}))

    type_selectors = sorted(set(baseline["type"]) | set(current["type"]))
    for selector in type_selectors:
        old_items = baseline["type"].get(selector, [])
        new_items = current["type"].get(selector, [])
        if len(old_items) != len(new_items):
            drift.append(Drift(
                "type-count", page, width,
                f"{selector}: {len(old_items)} type sample(s) -> "
                f"{len(new_items)}",
                selector=selector, old=len(old_items), new=len(new_items)))
        for index, (old, new) in enumerate(zip(old_items, new_items)):
            for key in ("fontSize", "lineHeight"):
                old_value = _number(old[key])
                new_value = _number(new[key])
                if old_value is None or new_value is None:
                    if old[key] != new[key]:
                        drift.append(Drift(
                            "type", page, width,
                            f"{selector}[{index}] {key} {old[key]!r} -> "
                            f"{new[key]!r}", selector=f"{selector}[{index}]",
                            old=old[key], new=new[key]))
                elif abs(old_value - new_value) > type_tol:
                    drift.append(Drift(
                        "type", page, width,
                        f"{selector}[{index}] {key} {old[key]} -> {new[key]}",
                        selector=f"{selector}[{index}]",
                        old=old[key], new=new[key]))
            if old["fontFamily"] != new["fontFamily"]:
                drift.append(Drift(
                    "type-face", page, width,
                    f"{selector}[{index}] font-family changed: "
                    f"{old['fontFamily']} -> {new['fontFamily']}",
                    selector=f"{selector}[{index}]",
                    old=old["fontFamily"], new=new["fontFamily"]))
    return drift


def compare_all(baseline_records, current_records, pages):
    drift = []
    for page in sorted(set(baseline_records) - set(current_records)):
        drift.append(Drift("missing-page", page, 0,
                           "page is in the baseline but was not captured"))
    for page in sorted(set(current_records) - set(baseline_records)):
        drift.append(Drift(
            "new-page", page, 0,
            "page is not in the baseline; record it with --update in its own "
            "commit"))
    for page in sorted(set(baseline_records) & set(current_records)):
        old_widths = baseline_records[page]
        new_widths = current_records[page]
        for width in sorted(set(old_widths) - set(new_widths)):
            drift.append(Drift("missing-width", page, int(width),
                               "width is in the baseline but was not captured"))
        for width in sorted(set(new_widths) - set(old_widths)):
            drift.append(Drift("new-width", page, int(width),
                               "width is not in the baseline; record it with "
                               "--update"))
        for width in sorted(set(old_widths) & set(new_widths)):
            drift += compare_records(old_widths[width], new_widths[width],
                                     page, int(width))
    return drift


def png_name(page, width):
    return page.removesuffix(".html").replace("/", "-") + f"-{width}.png"


def check_pixels(png_dir, shots, pages):
    """Drift entries from the six key pages' full-page captures."""
    drift = []
    for page in PNG_PAGES:
        if page not in pages:
            continue
        for width in PNG_WIDTHS:
            name = png_name(page, width)
            baseline_path = os.path.join(png_dir, name)
            shot = shots.get((page, width))
            if not os.path.exists(baseline_path):
                drift.append(Drift(
                    "pixel-missing", page, width,
                    f"no pixel baseline at {os.path.relpath(baseline_path, ROOT)}; "
                    "record it with --update in its own commit"))
                continue
            if not shot or not os.path.exists(shot):
                drift.append(Drift("pixel-missing-capture", page, width,
                                   "the pixel capture is missing"))
                continue
            old_w, old_h, old_rgba = pngdiff.read_png(baseline_path)
            new_w, new_h, new_rgba = pngdiff.read_png(shot)
            if (old_w, old_h) != (new_w, new_h):
                drift.append(Drift(
                    "pixel-size", page, width,
                    f"capture size {new_w}x{new_h} != baseline {old_w}x{old_h}",
                    old=[old_w, old_h], new=[new_w, new_h]))
                continue
            if pngdiff.distinct_colors(new_rgba) <= 1:
                drift.append(Drift(
                    "pixel-blank", page, width,
                    "the capture is a uniform image; it never painted"))
                continue
            changed, total = pngdiff.diff_pixels(
                old_rgba, new_rgba, PIXEL_THRESHOLD)
            ratio = changed / total if total else 1.0
            if changed and ratio > PIXEL_MAX_RATIO:
                os.makedirs(OUT_DIR, exist_ok=True)
                diff_path = os.path.join(OUT_DIR, "diffs", name)
                os.makedirs(os.path.dirname(diff_path), exist_ok=True)
                pngdiff.diff_image(diff_path, new_w, new_h, new_rgba,
                                   old_rgba, PIXEL_THRESHOLD)
                drift.append(Drift(
                    "pixel", page, width,
                    f"{changed} of {total} pixels differ ({ratio:.3%}); diff "
                    f"image at {os.path.relpath(diff_path, ROOT)}",
                    old={"changed": 0}, new={"changed": changed},
                    detail={"ratio": ratio, "diff": diff_path}))
    return drift


def _shot_plan(out_dir, pages):
    shots = []
    for page in PNG_PAGES:
        if page not in pages:
            continue
        for width in PNG_WIDTHS:
            shots.append({
                "page": page,
                "width": width,
                "path": os.path.join(out_dir, png_name(page, width)),
            })
    return shots


@contextmanager
def rendered(docs_dir=DOCS, pages=None, widths=WIDTHS, *, workers=4,
             settle_ms=150, timeout=900, shot_dir=None):
    """Capture layout facts and key-page screenshots; clean up temp shots."""
    page_plan = guard_visual.normalize_pages(docs_dir, pages)
    names = [page["path"] for page in page_plan]
    owns_dir = shot_dir is None
    out_dir = shot_dir or tempfile.mkdtemp(prefix="psp-baseline-shots-")
    try:
        payload = guard_visual.collect(
            docs_dir, page_plan, widths, shots=_shot_plan(out_dir, names),
            workers=workers, settle_ms=settle_ms, timeout=timeout,
            box_selectors=BOX_SELECTORS, device_scale=PIXEL_SCALE)
        if payload.get("errors"):
            raise BaselineInfraError(
                "captures failed: " + "; ".join(
                    f"{error['page']}@{error['width']}: {error['error']}"
                    for error in payload["errors"][:4]))
        shots = {
            (capture["page"], capture["width"]): capture["screenshot"]["path"]
            for capture in payload["captures"]
            if capture.get("screenshot")
        }
        yield payload["captures"], shots, names
    finally:
        if owns_dir:
            shutil.rmtree(out_dir, ignore_errors=True)


def update_baseline(captures, path=LAYOUT_FILE, png_root=PNG_DIR):
    key = platform_key()
    data = load_baseline(path)
    records = records_from_captures(captures)
    data["schema"] = 1
    data.setdefault("platforms", {})[key] = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(
            timespec="seconds"),
        "pages": records,
    }
    data["tolerances"] = {
        "box_px": BOX_TOLERANCE,
        "type_px": TYPE_TOLERANCE,
        "height_px": HEIGHT_TOLERANCE,
        "pixel_threshold": PIXEL_THRESHOLD,
        "pixel_max_ratio": PIXEL_MAX_RATIO,
    }
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=True)
        fh.write("\n")
    png_dir = os.path.join(png_root, key)
    if os.path.isdir(png_dir):
        shutil.rmtree(png_dir)
    os.makedirs(png_dir, exist_ok=True)
    written = 0
    for capture in captures:
        shot = capture.get("screenshot")
        if not shot:
            continue
        name = png_name(capture["page"], capture["width"])
        shutil.copy2(shot["path"], os.path.join(png_dir, name))
        written += 1
    return key, records, written


def baseline_records_for(data, key, path=LAYOUT_FILE):
    """This platform's page records, or a loud refusal naming --update."""
    if key not in data.get("platforms", {}):
        raise BaselineInfraError(
            f"no layout baseline for platform {key} at "
            f"{os.path.relpath(path, ROOT)}; record it with "
            f"`python3 tools/guard_baseline.py --update` on this platform and "
            "commit the update on its own")
    return data["platforms"][key]["pages"]


def guard(docs_dir=DOCS, pages=None, widths=WIDTHS, *, layout_file=LAYOUT_FILE,
          png_root=PNG_DIR, workers=4, settle_ms=150, timeout=900):
    started = time.time()
    key = platform_key()
    data = load_baseline(layout_file)
    baseline = baseline_records_for(data, key, layout_file)
    with rendered(docs_dir, pages=pages, widths=widths, workers=workers,
                  settle_ms=settle_ms, timeout=timeout) as (
                      captures, shots, page_names):
        current = records_from_captures(captures)
        drift = compare_all(baseline, current, page_names)
        drift += check_pixels(os.path.join(png_root, key), shots, page_names)

    by_page = {}
    for page in page_names:
        by_page[page] = {"layout": "pass", "pixels": "n/a", "findings": 0}
        if page in PNG_PAGES:
            by_page[page]["pixels"] = "pass"
    for item in drift:
        entry = by_page.setdefault(
            item.page, {"layout": "pass", "pixels": "n/a", "findings": 0})
        entry["findings"] += 1
        if item.kind.startswith("pixel"):
            entry["pixels"] = "fail"
        else:
            entry["layout"] = "fail"
    for entry in by_page.values():
        entry["status"] = "fail" if entry["findings"] else "pass"

    report = {
        "tool": "guard_baseline",
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(
            timespec="seconds"),
        "platform": key,
        "baseline": os.path.relpath(layout_file, ROOT)
        if os.path.abspath(layout_file).startswith(ROOT) else layout_file,
        "widths": list(widths),
        "pages": page_names,
        "captures": len(captures),
        "png_pages": [page for page in PNG_PAGES if page in page_names],
        "png_widths": list(PNG_WIDTHS),
        "tolerances": data.get("tolerances", {}),
        "duration_s": round(time.time() - started, 2),
        "drift": [asdict(item) for item in drift],
        "by_page": by_page,
        "ok": not drift,
    }
    return report


def print_report(report):
    print(f"guard_baseline: platform {report['platform']}, "
          f"{report['captures']} captures, {len(report['pages'])} pages x "
          f"{len(report['widths'])} widths, {report['duration_s']}s")
    for item in report["drift"]:
        location = f"{item['page']}@{item['width']}"
        print(f"FAIL {location} {item['kind']}: {item['message']}")
    if report["ok"]:
        print(f"guard_baseline: PASS — {len(report['png_pages'])} pixel pages, "
              f"0 drift")
    else:
        print(f"guard_baseline: FAIL — {len(report['drift'])} drift item(s); "
              "if the change is intended, run --update in its own commit")


def build_parser():
    parser = argparse.ArgumentParser(
        description="Layout-fact and pixel baseline for the release gate.")
    parser.add_argument("--docs", default=DOCS,
                        help="the tree to render (default: docs/)")
    parser.add_argument("--pages", default=None,
                        help="comma-separated page paths, relative to --docs")
    parser.add_argument("--widths", default=None,
                        help="comma-separated CSS widths")
    parser.add_argument("--baseline", default=LAYOUT_FILE,
                        help="layout baseline JSON")
    parser.add_argument("--png-root", default=PNG_DIR,
                        help="directory holding per-platform pixel baselines")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--settle-ms", type=int, default=150)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--update", action="store_true",
                        help="rewrite this platform's baseline section; commit "
                             "the update on its own")
    parser.add_argument("--json", default=None,
                        help="write the report JSON here")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    pages = [page.strip() for page in args.pages.split(",")] if args.pages else None
    widths = tuple(int(value) for value in args.widths.split(",")) \
        if args.widths else WIDTHS
    try:
        if args.update:
            with rendered(args.docs, pages=pages, widths=widths,
                          workers=args.workers, settle_ms=args.settle_ms,
                          timeout=args.timeout) as (captures, shots, names):
                key, records, written = update_baseline(
                    captures, args.baseline, args.png_root)
            boxes = sum(len(boxes) for widths_ in records.values()
                        for record in widths_.values()
                        for boxes in record["boxes"].values())
            print(f"guard_baseline: updated {key} at "
                  f"{os.path.relpath(args.baseline, ROOT)} — "
                  f"{len(records)} pages, {boxes} boxes, {written} pixel "
                  "captures. Commit this update on its own.")
            return 0
        report = guard(args.docs, pages=pages, widths=widths,
                       layout_file=args.baseline, png_root=args.png_root,
                       workers=args.workers, settle_ms=args.settle_ms,
                       timeout=args.timeout)
    except (BaselineInfraError, guard_visual.GuardInfraError) as error:
        print(f"guard_baseline: INFRASTRUCTURE FAILURE — {error}", file=sys.stderr)
        return 2
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
            fh.write("\n")
    print_report(report)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
