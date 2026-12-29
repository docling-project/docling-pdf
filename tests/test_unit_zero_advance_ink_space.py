#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""A "space" that has no advance and paints ink is not a word boundary.

With Tahoma, Cordia New or Angsana New, Word paints Thai sara am (U+0E33) as
two glyphs: the ring, then the rest of the letter. Its /ToUnicode gives the
ring as U+0020 and the second glyph as U+0E33. The ring has no advance and
sits inside the word, so `จำ` came out as the two words `จ` and `ำ`
(issue #620).

Only a glyph with both properties is left out of the words and lines. A space
with no advance that paints nothing, and a painted glyph that moves the
cursor, stay boundaries.

Word 2016 gives the second glyph as sara aa (U+0E32), the value that the
glyph has on its own. After the ring, it is read as sara am.
"""

from __future__ import annotations

from io import BytesIO

import pytest

import docling_pdf as dp
from tests.pdf_builder import parse_page, simple_page_pdf, stream_object

EM = 1000

# glyph indices of the embedded program
LETTER, RING, BLANK = 1, 2, 3

# CID -> (glyph, Unicode, width in 1/1000 em)
CIDS = {
    1: (LETTER, "0E08", 600),  # cho chan
    2: (RING, "0020", 0),  # the ring of sara am, as Word writes it
    3: (LETTER, "0E33", 500),  # the rest of sara am, with the text of both
    4: (BLANK, "0020", 250),  # a space
    5: (BLANK, "0020", 0),  # a space with no advance that paints nothing
    6: (RING, "0020", 300),  # a painted glyph given as a space, with an advance
    7: (LETTER, "0E01", 600),  # ko kai
    8: (LETTER, "0E32", 500),  # sara aa
    9: (RING, "0E49", 0),  # mai tho, a tone mark
}

CHO, RING_CODE, SARA_AM, SPACE, EMPTY_SPACE, WIDE_INK, KO, SARA_AA, MAI_THO = (
    f"{cid:04X}" for cid in sorted(CIDS)
)


def _rect_glyph(box):
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    x0, y0, x1, y1 = box
    pen = TTGlyphPen(None)
    pen.moveTo((x0, y0))
    pen.lineTo((x0, y1))
    pen.lineTo((x1, y1))
    pen.lineTo((x1, y0))
    pen.closePath()
    return pen.glyph()


def _font_program() -> bytes:
    """A TrueType with a letter, a mark left of its origin, and a blank glyph."""
    pytest.importorskip("fontTools", reason="building the test font needs fontTools")

    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    builder = FontBuilder(EM, isTTF=True)
    builder.setupGlyphOrder([".notdef", "letter", "ring", "blank"])
    builder.setupGlyf(
        {
            ".notdef": TTGlyphPen(None).glyph(),
            "letter": _rect_glyph((50, 0, 550, 600)),
            "ring": _rect_glyph((-200, 650, -50, 800)),
            "blank": TTGlyphPen(None).glyph(),
        }
    )
    builder.setupHorizontalMetrics(
        {".notdef": (EM, 0), "letter": (600, 50), "ring": (0, -200), "blank": (250, 0)}
    )
    builder.setupHorizontalHeader(ascent=800, descent=-200)

    out = BytesIO()
    builder.save(out)
    return out.getvalue()


def _parse(content: str):
    program = _font_program()
    last = max(CIDS)
    cid_to_gid = b"".join(
        (CIDS[cid][0] if cid in CIDS else 0).to_bytes(2, "big")
        for cid in range(last + 1)
    )
    widths = " ".join(str(CIDS[cid][2]) for cid in sorted(CIDS))
    bfchars = "\n".join(f"<{cid:04X}> <{CIDS[cid][1]}>" for cid in sorted(CIDS))
    to_unicode = (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        "/CMapName /Adobe-Identity-UCS def /CMapType 2 def\n"
        "1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
        f"{len(CIDS)} beginbfchar\n{bfchars}\nendbfchar\n"
        "endcmap CMapName currentdict /CMap defineresource pop end end\n"
    ).encode()
    base_font = "AAAAAA+DoclingRing"
    objects: list[str | bytes] = [
        # 5: the Type0 font
        f"<< /Type /Font /Subtype /Type0 /BaseFont /{base_font} "
        "/Encoding /Identity-H /DescendantFonts [6 0 R] /ToUnicode 10 0 R >>",
        # 6: its CIDFontType2 descendant
        f"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /{base_font} "
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
        f"/FontDescriptor 7 0 R /DW 1000 /W [1 [{widths}]] /CIDToGIDMap 9 0 R >>",
        # 7
        f"<< /Type /FontDescriptor /FontName /{base_font} /Flags 4 "
        "/FontBBox [-200 -200 1000 800] /ItalicAngle 0 /Ascent 800 /Descent -200 "
        "/CapHeight 700 /StemV 80 /FontFile2 8 0 R >>",
        # 8
        stream_object(f"/Length1 {len(program)}", program),
        # 9
        stream_object("", cid_to_gid),
        # 10
        stream_object("", to_unicode),
    ]
    pdf = simple_page_pdf(
        f"BT /F1 20 Tf 20 50 Td <{content}> Tj ET",
        resources="/Font << /F1 5 0 R >>",
        media_box="[0 0 300 100]",
        extra_objects=objects,
    )
    return parse_page(pdf)


def _words(content: str) -> list[str]:
    return _parse(content).cells(dp.CellKind.word_cells).text()


def test_painted_space_without_advance_does_not_cut_the_word():
    page = _parse(CHO + RING_CODE + SARA_AM + SPACE + KO + RING_CODE + SARA_AM)

    assert page.cells(dp.CellKind.word_cells).text() == ["จำ", "กำ"]
    assert page.cells(dp.CellKind.line_cells).text() == ["จำ กำ"]


def test_character_cell_keeps_the_text_of_the_file():
    page = _parse(CHO + RING_CODE + SARA_AM)

    assert page.cells(dp.CellKind.char_cells).text() == ["จ", " ", "ำ"]


def test_unpainted_space_without_advance_still_separates_words():
    assert _words(CHO + EMPTY_SPACE + KO) == ["จ", "ก"]


def test_painted_space_with_an_advance_still_separates_words():
    assert _words(CHO + WIDE_INK + KO) == ["จ", "ก"]


def test_sara_aa_after_the_ring_is_sara_am():
    page = _parse(CHO + RING_CODE + SARA_AA + SPACE + KO + SARA_AA)

    assert page.cells(dp.CellKind.word_cells).text() == ["จำ", "กา"]
    assert page.cells(dp.CellKind.line_cells).text() == ["จำ กา"]


def test_sara_aa_after_the_ring_and_a_tone_mark_is_sara_am():
    # the words are joined, because a tone mark can end a word cell (#613)
    assert "".join(_words(KO + RING_CODE + MAI_THO + SARA_AA)) == "ก้ำ"


def test_sara_aa_after_the_ring_and_a_letter_stays_sara_aa():
    assert "".join(_words(CHO + RING_CODE + KO + SARA_AA)) == "จกา"
