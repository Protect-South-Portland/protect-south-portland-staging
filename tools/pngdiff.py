#!/usr/bin/env python3
"""Minimal stdlib PNG reader/writer and pixel differ for the guard baseline.

Playwright writes 8-bit non-interlaced PNGs. Pillow is not a project
dependency (the repo's requirements.txt carries pytest only, and the visual
harness shells out to `uv --with pillow` on purpose), so the deterministic
gate carries its own small decoder instead of adding an image library to every
CI leg. Supported: bit depth 8, color types 0/2/4/6, filter types 0-4,
non-interlaced. Anything else raises loudly rather than guessing.

The diff highlights changed pixels in red over a dimmed copy of the current
capture, so a failed comparison is inspectable as a written image.
"""
from __future__ import annotations

import struct
import zlib

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHANNELS = {0: 1, 2: 3, 4: 2, 6: 4}


class PNGError(ValueError):
    pass


def _paeth(left, above, upper_left):
    estimate = left + above - upper_left
    pa = abs(estimate - left)
    pb = abs(estimate - above)
    pc = abs(estimate - upper_left)
    if pa <= pb and pa <= pc:
        return left
    if pb <= pc:
        return above
    return upper_left


def read_png(path):
    """(width, height, rgba bytes) for an 8-bit non-interlaced PNG."""
    with open(path, "rb") as fh:
        data = fh.read()
    if not data.startswith(PNG_SIGNATURE):
        raise PNGError(f"{path}: not a PNG")
    offset = len(PNG_SIGNATURE)
    width = height = None
    bit_depth = color_type = interlace = None
    idat = bytearray()
    while offset < len(data):
        length = struct.unpack(">I", data[offset:offset + 4])[0]
        chunk_type = data[offset + 4:offset + 8]
        chunk = data[offset + 8:offset + 8 + length]
        offset += 12 + length
        if chunk_type == b"IHDR":
            width, height, bit_depth, color_type, _, _, interlace = struct.unpack(
                ">IIBBBBB", chunk)
        elif chunk_type == b"IDAT":
            idat.extend(chunk)
        elif chunk_type == b"IEND":
            break
    if width is None or height is None:
        raise PNGError(f"{path}: no IHDR")
    if bit_depth != 8:
        raise PNGError(f"{path}: bit depth {bit_depth} is not supported (8 only)")
    if color_type not in CHANNELS:
        raise PNGError(f"{path}: color type {color_type} is not supported")
    if interlace != 0:
        raise PNGError(f"{path}: interlaced PNGs are not supported")
    channels = CHANNELS[color_type]
    stride = width * channels
    raw = zlib.decompress(bytes(idat))
    if len(raw) != height * (stride + 1):
        raise PNGError(
            f"{path}: expected {height * (stride + 1)} decoded bytes, got {len(raw)}")
    rows = []
    previous = bytearray(stride)
    cursor = 0
    for _ in range(height):
        filter_type = raw[cursor]
        cursor += 1
        row = bytearray(raw[cursor:cursor + stride])
        cursor += stride
        if filter_type == 1:
            for i in range(channels, stride):
                row[i] = (row[i] + row[i - channels]) & 0xFF
        elif filter_type == 2:
            for i in range(stride):
                row[i] = (row[i] + previous[i]) & 0xFF
        elif filter_type == 3:
            for i in range(stride):
                left = row[i - channels] if i >= channels else 0
                row[i] = (row[i] + ((left + previous[i]) >> 1)) & 0xFF
        elif filter_type == 4:
            for i in range(stride):
                left = row[i - channels] if i >= channels else 0
                upper_left = previous[i - channels] if i >= channels else 0
                row[i] = (row[i] + _paeth(left, previous[i], upper_left)) & 0xFF
        elif filter_type != 0:
            raise PNGError(f"{path}: filter type {filter_type} is not supported")
        rows.append(row)
        previous = row
    rgba = bytearray(width * height * 4)
    out = 0
    for row in rows:
        for x in range(width):
            base = x * channels
            if color_type == 0:
                gray = row[base]
                rgba[out:out + 4] = bytes((gray, gray, gray, 255))
            elif color_type == 2:
                rgba[out:out + 4] = bytes((row[base], row[base + 1],
                                           row[base + 2], 255))
            elif color_type == 4:
                gray = row[base]
                rgba[out:out + 4] = bytes((gray, gray, gray, row[base + 1]))
            else:
                rgba[out:out + 4] = bytes(row[base:base + 4])
            out += 4
    return width, height, bytes(rgba)


def _chunk(chunk_type, payload):
    return (struct.pack(">I", len(payload)) + chunk_type + payload
            + struct.pack(">I", zlib.crc32(chunk_type + payload) & 0xFFFFFFFF))


def write_png(path, width, height, rgb):
    """Write an 8-bit RGB PNG with no filtering."""
    if len(rgb) != width * height * 3:
        raise PNGError(
            f"write_png: expected {width * height * 3} RGB bytes, got {len(rgb)}")
    raw = bytearray()
    for row in range(height):
        raw.append(0)
        start = row * width * 3
        raw.extend(rgb[start:start + width * 3])
    payload = (PNG_SIGNATURE
               + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height,
                                             8, 2, 0, 0, 0))
               + _chunk(b"IDAT", zlib.compress(bytes(raw), 9))
               + _chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(payload)


def diff_pixels(a_rgba, b_rgba, threshold):
    """Count pixels whose max RGB channel delta exceeds `threshold`.

    Returns (changed, total). Alpha is ignored: captures are opaque.
    """
    if len(a_rgba) != len(b_rgba):
        raise PNGError("diff_pixels: images differ in length")
    changed = 0
    total = len(a_rgba) // 4
    for index in range(0, len(a_rgba), 4):
        if (abs(a_rgba[index] - b_rgba[index]) > threshold
                or abs(a_rgba[index + 1] - b_rgba[index + 1]) > threshold
                or abs(a_rgba[index + 2] - b_rgba[index + 2]) > threshold):
            changed += 1
    return changed, total


def diff_image(path, width, height, current_rgba, baseline_rgba, threshold):
    """Write a diff PNG: dimmed current capture with changed pixels in red."""
    if len(current_rgba) != width * height * 4:
        raise PNGError("diff_image: current image size does not match width/height")
    if len(baseline_rgba) != len(current_rgba):
        raise PNGError("diff_image: images differ in length")
    rgb = bytearray(width * height * 3)
    out = 0
    for index in range(0, len(current_rgba), 4):
        r = current_rgba[index]
        g = current_rgba[index + 1]
        b = current_rgba[index + 2]
        changed = (abs(r - baseline_rgba[index]) > threshold
                   or abs(g - baseline_rgba[index + 1]) > threshold
                   or abs(b - baseline_rgba[index + 2]) > threshold)
        if changed:
            rgb[out:out + 3] = bytes((255, 0, 0))
        else:
            rgb[out:out + 3] = bytes((r // 3, g // 3, b // 3))
        out += 3
    write_png(path, width, height, bytes(rgb))


def distinct_colors(rgba, cap=4096):
    """Distinct RGB colors, capped. A blank capture has one or two."""
    seen = set()
    for index in range(0, len(rgba), 4):
        seen.add((rgba[index], rgba[index + 1], rgba[index + 2]))
        if len(seen) > cap:
            return cap + 1
    return len(seen)
