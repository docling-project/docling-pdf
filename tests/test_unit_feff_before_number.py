#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""U+FEFF in front of a number does not make the number right to left.

U+FEFF (zero width no-break space) sits at the end of the Arabic
Presentation Forms-B block, but it is not an Arabic letter: its bidi class
is BN. A number that follows it is still written left to right, so
"$12.34" must not come out as "12.34$".
"""

import docling_pdf as dp
from tests.pdf_builder import content_stream, parse_page, simple_page_pdf

# Code 0x01 maps to U+FEFF, and 0x20-0x7E map to themselves.
CMAP = (
    "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
    "/CMapName /X def /CMapType 2 def\n"
    "1 begincodespacerange <00> <FF> endcodespacerange\n"
    "1 beginbfchar <01> <FEFF> endbfchar\n"
    "1 beginbfrange <20> <7E> <0020> endbfrange\n"
    "endcmap CMapName currentdict /CMap defineresource pop end end"
)


def _font_objects() -> list:
    widths = " ".join(["0"] + ["556"] * 125)
    return [
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /FirstChar 1 "
        f"/LastChar 126 /Widths [{widths}] /ToUnicode 6 0 R >>",
        content_stream(CMAP),
    ]


def _parse_lines(second_line: str) -> list:
    pdf = simple_page_pdf(
        f"BT /F1 12 Tf 50 120 Td ($12.34) Tj 0 -30 Td ({second_line}) Tj ET",
        resources="/Font << /F1 5 0 R >>",
        media_box="[0 0 300 200]",
        extra_objects=_font_objects(),
    )
    page = parse_page(pdf)
    return [
        page.cells(dp.CellKind.word_cells).text(),
        page.cells(dp.CellKind.line_cells).text(),
    ]


def test_number_without_feff_is_unchanged():
    words, lines = _parse_lines("$12.34")
    assert words == ["$12.34", "$12.34"]
    assert lines == ["$12.34", "$12.34"]


def test_feff_before_number_keeps_number_order():
    words, lines = _parse_lines("\\001$12.34")
    assert words == ["$12.34", "\ufeff", "$12.34"]
    assert lines == ["$12.34", "\ufeff", "$12.34"]
