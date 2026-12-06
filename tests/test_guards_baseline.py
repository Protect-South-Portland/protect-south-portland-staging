"""Tests for the layout-fact and pixel baseline.

The comparison rules are pure and run without a browser. The pixel layer is
exercised with tiny PNGs written by the same stdlib codec the gate uses, so a
decoder/filter bug fails here rather than on a 10MB capture. The rendered
end-to-end check is the gate run itself; these tests pin the verdict logic.
"""

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import guard_baseline as gb
import pngdiff


def record(boxes=None, type_records=None, overflow=False, height=1200.0):
    return {
        "overflow": overflow,
        "scrollHeight": height,
        "boxes": boxes or {},
        "type": type_records or {},
    }


def box(x=0, y=0, w=100, h=40):
    return {"x": x, "y": y, "w": w, "h": h,
            "right": x + w, "bottom": y + h}


def test_compare_passes_inside_tolerance():
    old = record(boxes={"h1": [box()]},
                 type_records={"h1": [{"fontSize": "32px",
                                       "lineHeight": "40px",
                                       "fontFamily": "Bitter"}]})
    new = record(boxes={"h1": [box(x=1.5, y=1.0)]},
                 type_records={"h1": [{"fontSize": "32px",
                                       "lineHeight": "40.3px",
                                       "fontFamily": "Bitter"}]})
    assert gb.compare_records(old, new, "index.html", 412) == []


def test_compare_reports_the_selector_old_and_new():
    old = record(boxes={"main#content": [box(y=70)]})
    new = record(boxes={"main#content": [box(y=110)]})
    drift = gb.compare_records(old, new, "index.html", 412)
    assert len(drift) == 1
    assert drift[0].kind == "box"
    assert drift[0].selector == "main#content[0]"
    assert drift[0].old["y"] == 70
    assert drift[0].new["y"] == 110
    assert "y 70->110" in drift[0].message


def test_compare_reports_a_box_count_change():
    old = record(boxes={".card": [box(), box()]})
    new = record(boxes={".card": [box()]})
    drift = gb.compare_records(old, new, "act-now.html", 768)
    assert any(item.kind == "box-count" and item.selector == ".card"
               for item in drift)


def test_compare_reports_a_type_face_change_and_overflow_flip():
    old = record(type_records={"h1": [{"fontSize": "32px",
                                       "lineHeight": "40px",
                                       "fontFamily": "Bitter"}]})
    new = record(type_records={"h1": [{"fontSize": "30px",
                                       "lineHeight": "40px",
                                       "fontFamily": "Arial"}]},
                 overflow=True)
    kinds = {item.kind for item in gb.compare_records(old, new,
                                                      "index.html", 412)}
    assert {"overflow", "type", "type-face"} <= kinds


def test_compare_reports_height_drift():
    old = record(height=1200)
    new = record(height=1300)
    drift = gb.compare_records(old, new, "index.html", 412)
    assert [item.kind for item in drift] == ["height"]


def test_compare_all_flags_new_and_missing_pages():
    drift = gb.compare_all({"old.html": {"412": record()}},
                           {"new.html": {"412": record()}}, [])
    assert {item.kind for item in drift} == {"missing-page", "new-page"}


def test_png_roundtrip_and_pixel_diff(tmp_path):
    width, height = 4, 3
    red = bytes([255, 0, 0] * (width * height))
    path = tmp_path / "red.png"
    pngdiff.write_png(str(path), width, height, red)
    got_w, got_h, rgba = pngdiff.read_png(str(path))
    assert (got_w, got_h) == (width, height)
    assert rgba[:4] == bytes((255, 0, 0, 255))

    changed, total = pngdiff.diff_pixels(rgba, rgba, 24)
    assert (changed, total) == (0, width * height)

    other = bytearray(rgba)
    other[0] = 0  # one red pixel became black
    changed, total = pngdiff.diff_pixels(rgba, bytes(other), 24)
    assert changed == 1


def test_png_reader_rejects_an_unsupported_file(tmp_path):
    path = tmp_path / "not-a-png.png"
    path.write_bytes(b"not a png")
    with pytest.raises(pngdiff.PNGError):
        pngdiff.read_png(str(path))


def test_check_pixels_passes_identical_and_fails_changed(tmp_path, monkeypatch):
    monkeypatch.setattr(gb, "OUT_DIR", str(tmp_path / "out"))
    png_dir = tmp_path / "png"
    png_dir.mkdir()
    width, height = 8, 8
    # two colors, so the capture is not mistaken for a blank one
    pixels = ([10, 20, 30] if (x + y) % 2 else [200, 210, 220]
              for y in range(height) for x in range(width))
    rgb = bytes(value for pixel in pixels for value in pixel)
    for name in ("index-412.png", "index-1440.png"):
        pngdiff.write_png(str(png_dir / name), width, height, rgb)
    shots = {}
    for width_ in (412, 1440):
        shot = tmp_path / f"shot-{width_}.png"
        pngdiff.write_png(str(shot), width, height, rgb)
        shots[("index.html", width_)] = str(shot)
    assert gb.check_pixels(str(png_dir), shots, ["index.html"]) == []

    changed_rgb = bytearray(rgb)
    changed_rgb[0] = 250
    pngdiff.write_png(str(tmp_path / "shot-412.png"), width, height,
                      bytes(changed_rgb))
    drift = gb.check_pixels(str(png_dir), shots, ["index.html"])
    assert [item.kind for item in drift] == ["pixel"]
    assert os.path.exists(os.path.join(gb.OUT_DIR, "diffs", "index-412.png"))


def test_check_pixels_fails_loud_when_a_baseline_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(gb, "OUT_DIR", str(tmp_path / "out"))
    drift = gb.check_pixels(str(tmp_path), {}, ["index.html"])
    assert drift and drift[0].kind == "pixel-missing"


def test_baseline_file_requires_the_platform_section(tmp_path):
    path = tmp_path / "layout.json"
    path.write_text('{"schema": 1, "platforms": {}}', encoding="utf-8")
    data = gb.load_baseline(str(path))
    assert data["platforms"] == {}
    with pytest.raises(gb.BaselineInfraError) as loud:
        gb.baseline_records_for(data, "plan9-vax", path)
    assert "no layout baseline for platform plan9-vax" in str(loud.value)
    assert "--update" in str(loud.value)


def test_record_from_capture_keeps_boxes_types_and_overflow():
    capture = {
        "page": "index.html",
        "width": 412,
        "doc": {"scrollWidth": 420, "innerWidth": 412, "scrollHeight": 1000},
        "boxes": [{"selector": "h1", "index": 0, "rect": box()}],
        "type": [{"selector": "h1", "index": 0, "fontSize": "32px",
                  "lineHeight": "40px", "fontFamily": "Bitter"}],
    }
    stored = gb.record_from_capture(capture)
    assert stored["overflow"] is True
    assert stored["boxes"]["h1"][0]["h"] == 40
    assert stored["type"]["h1"][0]["fontFamily"] == "Bitter"
