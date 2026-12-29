#!/usr/bin/env python
"""Composite-font encoding and the text it yields (PDF 32000-1, 9.7).

A Type0 font addresses glyphs by two-byte codes. Splitting the string a byte at
a time doubles the character count and turns the page into mojibake, and a
subset font that carries its /ToUnicode on a sibling in the same resource
dictionary leaves the codes unmapped unless the mapping is shared.

Two more failures showed up as text rather than as glyphs: an unmapped code
used to be written out as its internal `glyph[.notdef]` marker, which put
renderer diagnostics into extracted text; and a CID font without /DW was given
a default advance of 500 instead of the 1000 the spec states, so every cell of
such a font came out half as wide as it is.
"""

from __future__ import annotations

import pytest

import docling_pdf as dp
from tests.pdf_builder import (
    build_pdf,
    cell_box,
    content_stream,
    parse_results,
    stream_object,
)

FONT_SIZE = 20

TO_UNICODE_AB = """/CIDInit /ProcSet findresource begin
12 dict begin
begincmap
/CMapName /Test-UCS2 def
/CMapType 2 def
1 begincodespacerange
<0000> <FFFF>
endcodespacerange
2 beginbfchar
<0001> <0041>
<0002> <0042>
endbfchar
endcmap
CMapName currentdict /CMap defineresource pop
end
end"""


def _identity_h_pdf(
    *,
    text_bytes: str,
    to_unicode: bool,
    default_width: str = "",
    to_unicode_cmap: str = TO_UNICODE_AB,
) -> bytes:
    """A page setting two-byte codes in a non-embedded Identity-H font."""
    content = f"BT\n/F1 {FONT_SIZE} Tf\n20 100 Td\n<{text_bytes}> Tj\nET\n"
    objects: list[str | bytes] = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] "
        "/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        content_stream(content),
        "<< /Type /Font /Subtype /Type0 /BaseFont /Test-Identity "
        "/Encoding /Identity-H /DescendantFonts [6 0 R]"
        + (" /ToUnicode 7 0 R" if to_unicode else "")
        + " >>",
        "<< /Type /Font /Subtype /CIDFontType2 /BaseFont /Test-Identity "
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
        f"/FontDescriptor 8 0 R{default_width} >>",
        stream_object("", to_unicode_cmap.encode("latin-1")),
        "<< /Type /FontDescriptor /FontName /Test-Identity /Flags 4 "
        "/FontBBox [0 -200 1000 800] /ItalicAngle 0 /Ascent 800 /Descent -200 "
        "/CapHeight 700 /StemV 80 >>",
    ]
    return build_pdf(objects)


def _page(pdf: bytes):
    return parse_results(
        pdf,
        keep_glyphs=True,
        page_numbers=[1],
    )[1].page


def _text(pdf: bytes) -> str:
    return "".join(_page(pdf).cells(dp.CellKind.line_cells).text())


def test_two_byte_codes_are_not_split():
    """Two codes produce two characters, not four.

    Reading an Identity-H string one byte at a time yields twice as many
    characters, each mapped from half a code -- the page still has text on it,
    and all of it is wrong.
    """
    text = _text(_identity_h_pdf(text_bytes="00010002", to_unicode=True))
    assert text == "AB", f"expected the two mapped codes to give 'AB', got {text!r}"


def test_unmapped_codes_do_not_emit_the_notdef_marker():
    """An unmappable code contributes no diagnostic text.

    `glyph[.notdef]` is the renderer's internal name for a missing glyph.
    Emitting it as extracted text put that string into documents.
    """
    text = _text(_identity_h_pdf(text_bytes="00090009", to_unicode=False))
    assert "notdef" not in text, (
        f"the .notdef marker leaked into the extracted text: {text!r}"
    )
    assert "glyph[" not in text, (
        f"an internal glyph name leaked into the extracted text: {text!r}"
    )


def test_cid_font_without_dw_advances_by_1000():
    """A CID font with no /DW advances a full em per glyph.

    The spec's default is 1000; using 500 halves every advance, so the cells
    of such a font come out overlapping and half as wide as the glyphs drawn.
    """
    page = _page(_identity_h_pdf(text_bytes="00010002", to_unicode=True))
    cells = list(page.cells(dp.CellKind.line_cells))
    assert cells, "the run produced no text cell"

    box = cell_box(cells[0])
    width = abs(box.r - box.l)

    # two glyphs, one em each, at FONT_SIZE
    assert width == pytest.approx(2 * FONT_SIZE, rel=0.2), (
        f"two glyphs of a /DW-less CID font measured {width:.1f}pt; a full-em "
        f"default gives about {2 * FONT_SIZE}pt, a 500 default about half that"
    )


def test_explicit_dw_is_honoured():
    """An explicit /DW still wins over the default."""
    page = _page(
        _identity_h_pdf(
            text_bytes="00010002", to_unicode=True, default_width=" /DW 500"
        )
    )
    cells = list(page.cells(dp.CellKind.line_cells))
    assert cells, "the run produced no text cell"

    box = cell_box(cells[0])
    width = abs(box.r - box.l)
    assert width == pytest.approx(FONT_SIZE, rel=0.2), (
        f"two glyphs at /DW 500 measured {width:.1f}pt, expected about {FONT_SIZE}pt"
    )


TO_UNICODE_REVERSED_RANGE = """/CIDInit /ProcSet findresource begin
12 dict begin
begincmap
/CMapName /Test-UCS2 def
/CMapType 2 def
1 begincodespacerange
<0000> <FFFF>
endcodespacerange
2 beginbfrange
<FFFF> <00FF> <0058>
<0001> <0002> <0041>
endbfrange
endcmap
CMapName currentdict /CMap defineresource pop
end
end"""


def test_reversed_bfrange_is_ignored():
    """A bfrange whose end lies below its start is skipped, not expanded.

    Its size, `end - begin + 1`, wrapped around in unsigned arithmetic to about
    four billion codes; reserving a map that large threw std::bad_alloc, or,
    with no memory limit, used all the memory the machine had. Such ranges
    occur in real subset fonts (seen: `<ffff> <00ff>` in a ToUnicode CMap
    written by an optimiser). The well-formed range next to it must still map.
    """
    text = _text(
        _identity_h_pdf(
            text_bytes="00010002",
            to_unicode=True,
            to_unicode_cmap=TO_UNICODE_REVERSED_RANGE,
        )
    )
    assert text == "AB", (
        f"expected the valid bfrange to map the codes to 'AB', got {text!r}"
    )


TO_UNICODE_SURROGATE_RANGE_CODES = """/CIDInit /ProcSet findresource begin
12 dict begin
begincmap
/CMapName /Test-UCS2 def
/CMapType 2 def
1 begincodespacerange
<0000> <FFFF>
endcodespacerange
2 beginbfchar
<0047> <0058>
<DFA8> <AC00>
endbfchar
1 beginbfrange
<D800> <D801> <0041>
endbfrange
endcmap
CMapName currentdict /CMap defineresource pop
end
end"""


def test_bfchar_source_code_in_surrogate_range_is_mapped():
    """A source code between 0xD800 and 0xDFFF maps like any other code.

    Source codes are byte sequences, not text. They were decoded as UTF-16,
    which rejects lone surrogates; the fallback string that came back keyed
    the mapping under 'G' (0x47). So the code itself lost its text, and code
    0x47 took the text of the bad entry. Large CJK fonts reach this range: in
    reported files every space of a Korean font came out as a quote mark.
    """
    text = _text(
        _identity_h_pdf(
            text_bytes="DFA80047",
            to_unicode=True,
            to_unicode_cmap=TO_UNICODE_SURROGATE_RANGE_CODES,
        )
    )
    assert text == "가X", (
        f"expected <DFA8> to give U+AC00 and <0047> to keep 'X', got {text!r}"
    )


def test_bfrange_bounds_in_surrogate_range_are_mapped():
    """A bfrange whose bounds lie between 0xD800 and 0xDFFF is expanded."""
    text = _text(
        _identity_h_pdf(
            text_bytes="D800D801",
            to_unicode=True,
            to_unicode_cmap=TO_UNICODE_SURROGATE_RANGE_CODES,
        )
    )
    assert text == "AB", f"expected the range to map to 'AB', got {text!r}"


_SINGLE_BLOCK_CODESPACE = (
    "2 begincodespacerange\n<0001> <0002>\n<083f> <0840>\nendcodespacerange"
)
_TWO_BLOCK_CODESPACE = (
    "1 begincodespacerange\n<0001> <0002>\nendcodespacerange\n"
    "1 begincodespacerange\n<083f> <0840>\nendcodespacerange"
)
_BFRANGE_TWO_RANGES = (
    "1 beginbfrange\n<0001> <0002> <0041>\nendbfrange\n"
    "1 beginbfrange\n<083f> <0840> <2002>\nendbfrange"
)


def _two_range_cmap(
    mappings: str,
    codespaces: str = _SINGLE_BLOCK_CODESPACE,
) -> str:
    """A ToUnicode CMap with multiple codespace ranges."""
    return f"""/CIDInit /ProcSet findresource begin
12 dict begin
begincmap
/CMapName /Test-UCS2-TwoRanges def
/CMapType 2 def
{codespaces}
{mappings}
endcmap
CMapName currentdict /CMap defineresource pop
end
end"""


@pytest.mark.parametrize(
    ("codespaces", "mappings"),
    [
        (
            _SINGLE_BLOCK_CODESPACE,
            "3 beginbfchar\n<0001> <0041>\n<0002> <0042>\n<0840> <2003>\nendbfchar",
        ),
        (_SINGLE_BLOCK_CODESPACE, _BFRANGE_TWO_RANGES),
        (_TWO_BLOCK_CODESPACE, _BFRANGE_TWO_RANGES),
    ],
    ids=["bfchar", "bfrange-single-block", "bfrange-two-blocks"],
)
def test_codes_in_a_second_codespace_range_are_mapped(codespaces: str, mappings: str):
    """Every codespace range counts, not only the first.

    BOE PDFs put the en and em spaces of their Arimo subsets in a second range;
    keeping only the first one dropped those mappings, and the codes came out
    as U+083F and U+0840 (a Mandaic letter).
    """
    text = _text(
        _identity_h_pdf(
            text_bytes="000108400002",
            to_unicode=True,
            to_unicode_cmap=_two_range_cmap(mappings, codespaces),
        )
    )
    assert "\u0840" not in text, f"the raw code leaked into the text: {text!r}"
    assert text in ("A\u2003B", "A B"), f"expected 'A', an em space, 'B': {text!r}"


def test_bfrange_outside_all_codespace_ranges_is_dropped():
    """A bfrange entry outside every codespace range stays ignored."""
    codespaces = (
        "2 begincodespacerange\n<0001> <0002>\n<0010> <0011>\nendcodespacerange"
    )
    text = _text(
        _identity_h_pdf(
            text_bytes="000108400002",
            to_unicode=True,
            to_unicode_cmap=_two_range_cmap(_BFRANGE_TWO_RANGES, codespaces),
        )
    )
    assert "\u2003" not in text, f"out-of-codespace mapping applied: {text!r}"
    assert "\u0840" in text, f"expected raw U+0840 fallback, got {text!r}"


def _cells(mappings: str, text_bytes: str) -> list[str]:
    """The text of each character cell of a font with these CMap blocks."""
    page = _page(
        _identity_h_pdf(
            text_bytes=text_bytes,
            to_unicode=True,
            to_unicode_cmap=_two_range_cmap(
                mappings, "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange"
            ),
        )
    )
    return list(page.cells(dp.CellKind.char_cells).text())


@pytest.mark.parametrize(
    "count", ["", "1431655766 ", "-1 "], ids=["missing", "too-large", "negative"]
)
def test_bfrange_with_an_unusable_count_keeps_its_entries(count: str):
    """The entries of a bfrange block are read whatever its count says.

    Without a count the parser used a value that was never set, or the count of
    the block before it. Three times 1431655766 does not fit in 32 bits, so that
    count passed the size check and the loop read past the end of the block.
    """
    mappings = (
        "1 beginbfrange\n<0001> <0001> <0041>\nendbfrange\n"
        f"{count}beginbfrange\n<0002> <0002> <0042>\n<0003> <0004> <0043>\nendbfrange"
    )
    assert _cells(mappings, "0001000200030004") == ["A", "B", "C", "D"]


def test_bfrange_without_a_count_as_first_block_keeps_its_entries():
    """The first bfrange block has no earlier count to fall back on."""
    mappings = "beginbfrange\n<0001> <0002> <0041>\nendbfrange"
    assert _cells(mappings, "00010002") == ["A", "B"]


def test_bfchar_without_a_count_keeps_its_entries():
    """A bfchar block without a count does not take the count of the block before.

    The first block has one entry, so only one of the two entries that follow
    was read.
    """
    mappings = (
        "1 beginbfchar\n<0001> <0041>\nendbfchar\n"
        "beginbfchar\n<0002> <0042>\n<0003> <0043>\nendbfchar"
    )
    assert _cells(mappings, "000100020003") == ["A", "B", "C"]


@pytest.mark.parametrize(
    "mappings",
    [
        "2 beginbfchar\n<0001> <0041>\n<0002>\nendbfchar",
        "2 beginbfrange\n<0001> <0001> <0041>\n<0002> <0002>\nendbfrange",
    ],
    ids=["bfchar", "bfrange"],
)
def test_incomplete_last_entry_is_ignored(mappings: str):
    """An entry without its target is skipped; the entries before it map.

    The target was read one past the end of the operands.
    """
    cells = _cells(mappings, "00010002")
    assert cells[0] == "A"
    assert cells[1].startswith("GLYPH<c=2,"), f"code 2 has no mapping: {cells!r}"


def test_invalid_code_point_inside_a_target_ends_the_text():
    """Nothing is appended to the marker of a target that cannot be decoded.

    The characters after the invalid one followed the marker, and the marker
    held the raw bytes of the target, which are not valid UTF-8.
    """
    mappings = "2 beginbfchar\n<0001> <4141D8414242>\n<0002> <0042>\nendbfchar"
    assert _cells(mappings, "00010002") == ["GLYPH<cmap:4141d8414242>", "B"]


@pytest.mark.parametrize("target", ["<>", "[<> <> <> <> <>]"], ids=["string", "array"])
def test_empty_bfrange_target_gives_no_unicode(target: str):
    """An empty target is a glyph without Unicode, not U+0000, U+0001, ..."""
    mappings = (
        f"2 beginbfrange\n<0001> <0005> {target}\n<0006> <0006> <0041>\nendbfrange"
    )
    cells = _cells(mappings, "000100020003000400050006")
    assert cells == ["GLYPH<cmap:>"] * 5 + ["A"]


@pytest.mark.parametrize(
    ("block", "junk"),
    [
        (
            "3 beginbfchar\n<0001> <0041>\n<0002> <0042>\n<0003> <0043>\nendbfchar",
            "<0002> <0058>\n<0003> <0059>\nendbfchar",
        ),
        (
            "1 beginbfrange\n<0001> <0003> <0041>\nendbfrange",
            "<0002> <0003> <0058>\nendbfrange",
        ),
    ],
    ids=["bfchar", "bfrange"],
)
@pytest.mark.parametrize("stray", ["", ">\n"], ids=["strings", "stray-delimiter"])
def test_end_operator_without_its_begin_is_ignored(block: str, junk: str, stray: str):
    """Left-over bytes after a complete block do not touch its mappings.

    The end operator ran again with the count of the block before it. A lone
    `>` in front of the strings failed the whole page.
    """
    mappings = f"{block}\nendcmap\n{stray}{junk}"
    assert _cells(mappings, "000100020003") == ["A", "B", "C"]


@pytest.mark.parametrize(
    "mappings",
    [
        "3 beginbfchar\n<0001> <0041>\n7 <0058>\n<0002> null\nendbfchar",
        "3 beginbfrange\n<0001> <0001> <0041>\n<0002> 7 <0058>\n"
        "null <0002> <0058>\nendbfrange",
    ],
    ids=["bfchar", "bfrange"],
)
def test_entry_that_is_not_made_of_strings_is_ignored(mappings: str):
    """An operand of the wrong type drops its entry, not the page."""
    cells = _cells(mappings, "00010002")
    assert cells[0] == "A"
    assert cells[1].startswith("GLYPH<c=2,"), f"code 2 has no mapping: {cells!r}"


def test_array_target_with_a_wrong_item_keeps_the_others():
    """An item that is not a string leaves only its own code without Unicode."""
    mappings = "1 beginbfrange\n<0001> <0003> [<0041> 7 <0043>]\nendbfrange"
    assert _cells(mappings, "000100020003") == ["A", "GLYPH<cmap:>", "C"]
