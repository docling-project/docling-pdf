#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""A parse-only page defilters no image samples (spec §6.1, b8).

A parse-only page finds and measures its images but leaves their samples
alone, so it does not hold a decoded copy of every image it draws. That held
for images named in the page's own /Resources only. An image local to a form
XObject was defiltered in full, and so was every inline image (#536), whatever
the request asked for.

The first test reads two INFO log lines as its oracle: "decoded stream size:"
(an image XObject defiltered) and "apply_filters: undid" (an inline image
defiltered). It checks that a renderable page logs both, so a renamed message
fails the test instead of letting it pass.
"""

from __future__ import annotations

import zlib

import docling_pdf as dp
from tests.pdf_builder import (
    Box,
    parse_results,
    render_page,
    simple_page_pdf,
    stream_object,
    visible_image_boxes,
)

RED = bytes([200, 40, 40])

XOBJECT_DECODED = "decoded stream size:"
INLINE_DEFILTERED = "apply_filters: undid"


def _flate_rgb(width: int, height: int) -> bytes:
    return zlib.compress(RED * (width * height))


def _image(width: int, height: int) -> bytes:
    return stream_object(
        f"/Type /XObject /Subtype /Image /Width {width} /Height {height} "
        "/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode",
        _flate_rgb(width, height),
    )


def _inline_image(width: int, height: int) -> bytes:
    data = _flate_rgb(width, height)
    assert b"EI" not in data, "the samples would end the inline image early"
    return (
        f"BI /W {width} /H {height} /CS /RGB /BPC 8 /F /Fl ID ".encode("latin-1")
        + data
        + b" EI"
    )


def _inline_page(width: int, height: int) -> bytes:
    """One Flate inline image drawn into 100 x 100 pt at (20, 20)."""
    content = b"q 100 0 0 100 20 20 cm " + _inline_image(width, height) + b" Q"
    return simple_page_pdf(content.decode("latin-1"))


def _form_and_inline_page() -> bytes:
    """A Flate image local to a form, and a Flate inline image inside that form."""
    form = stream_object(
        "/Type /XObject /Subtype /Form /BBox [0 0 200 200] "
        "/Resources << /XObject << /Im0 6 0 R >> >>",
        b"q 80 0 0 80 10 10 cm /Im0 Do Q q 80 0 0 80 110 110 cm "
        + _inline_image(64, 64)
        + b" Q",
    )
    return simple_page_pdf(
        "q /Fm0 Do Q",
        resources="/XObject << /Fm0 5 0 R >>",
        extra_objects=[form, _image(64, 64)],
    )


def _type3_inline_page() -> bytes:
    """A Type3 glyph whose CharProc draws a Flate inline image."""
    charproc = stream_object(
        "", b"1000 0 d0 q 1000 0 0 1000 0 0 cm " + _inline_image(64, 64) + b" Q"
    )
    font = (
        "<< /Type /Font /Subtype /Type3 /FontBBox [0 0 1000 1000] "
        "/FontMatrix [0.001 0 0 0.001 0 0] /CharProcs << /a 6 0 R >> "
        "/Encoding << /Type /Encoding /Differences [97 /a] >> "
        "/FirstChar 97 /LastChar 97 /Widths [1000] >>"
    )
    return simple_page_pdf(
        "BT /T3 50 Tf 20 20 Td (a) Tj ET",
        resources="/Font << /T3 5 0 R >>",
        extra_objects=[font, charproc],
    )


def _page(pdf: bytes, **options):
    return parse_results(pdf, **options)[1].page


def _logged(pdf: bytes, **options) -> list[str]:
    messages: list[str] = []
    dp.set_log_level(dp.LogLevel.info)
    dp.set_log_callback(lambda _level, message: messages.append(message))
    try:
        _page(pdf, **options)
    finally:
        dp.set_log_callback(None)
        dp.set_log_level(dp.LogLevel.fatal)
    return messages


def test_parse_only_page_defilters_neither_form_images_nor_inline_images():
    pdf = _form_and_inline_page()

    renderable = _logged(pdf, renderable=True)
    assert any(m.startswith(XOBJECT_DECODED) for m in renderable)
    assert any(m.startswith(INLINE_DEFILTERED) for m in renderable)

    parse_only = _logged(pdf)
    assert [m for m in parse_only if m.startswith(XOBJECT_DECODED)] == []
    assert [m for m in parse_only if m.startswith(INLINE_DEFILTERED)] == []


def test_parse_only_page_lists_the_same_images_as_a_renderable_page():
    for pdf in (_form_and_inline_page(), _inline_page(64, 64), _type3_inline_page()):
        parse_only = _page(pdf)
        renderable = _page(pdf, renderable=True)
        assert visible_image_boxes(parse_only) == visible_image_boxes(renderable)


def test_large_inline_image_keeps_its_box_parse_only_and_still_renders():
    pdf = _inline_page(3000, 3000)

    assert visible_image_boxes(_page(pdf)) == [Box(20.0, 20.0, 120.0, 120.0)]

    image = render_page(pdf, scale=1.0).get_image()
    assert image.getpixel((70, 200 - 70))[:3] == tuple(RED)


def test_inline_image_in_type3_glyph_is_not_an_image_row():
    assert visible_image_boxes(_page(_type3_inline_page())) == []
    assert visible_image_boxes(_page(_type3_inline_page(), renderable=True)) == []
