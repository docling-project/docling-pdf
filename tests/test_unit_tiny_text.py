#!/usr/bin/env python
"""Text set too small to see is `too-small` and never joins visible words.

Some producers write labels for screen readers in type of about 0.1 pt beside
the visible text: the column heading before each value and a full stop after
it. They fill the glyphs (Tr 0) at full opacity, so only the size hides them.

A glyph is too small when its font size through the text matrix and the CTM is
under 1/2 pt and under 1/8 of the usual text height of the page.
Small ink is not small type: a full stop, a minus sign, a superscript or a
glyph whose font descriptor gives it no height stays painted.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

import docling_pdf as dp
from tests.pdf_builder import parse_results, simple_page_pdf, stream_object

HELVETICA = (
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
)
# every glyph 0.5 em wide, and a descriptor that gives them no height
FLAT_FONT = (
    "<< /Type /Font /Subtype /Type1 /BaseFont /Flat /Encoding /WinAnsiEncoding "
    f"/FirstChar 32 /LastChar 126 /Widths [{'500 ' * 95}] "
    "/FontDescriptor << /Type /FontDescriptor /FontName /Flat /Flags 32 "
    "/FontBBox [0 0 0 0] /ItalicAngle 0 /Ascent 0 /Descent 0 /CapHeight 0 "
    "/StemV 80 >> >>"
)

BODY = [
    "The parts listed below were counted on the first day of the month",
    "and again on the last day, and the two counts were then compared.",
]


@dataclass
class Page:
    chars: list[tuple[str, str]]
    words: list[tuple[str, str]]
    lines: list[tuple[str, str]]

    def painted_words(self) -> list[str]:
        return [text for text, visibility in self.words if visibility == "painted"]


def _pdf(content: str, *, fonts: list[str | bytes] | None = None, page: str = ""):
    """A page with `content`; font F<n> is the nth of `fonts`, from F1."""
    fonts = fonts or [HELVETICA]
    names = " ".join(f"/F{i} {i + 4} 0 R" for i in range(1, len(fonts) + 1))
    first_extra = 5 + len(fonts)
    pdf = simple_page_pdf(
        content,
        resources=f"/Font << {names} >> /XObject << /Fm1 {first_extra} 0 R >>",
        media_box=f"[0 0 612 792] {page}",
        extra_objects=[
            *fonts,
            stream_object(
                "/Type /XObject /Subtype /Form /BBox [0 0 612 792] "
                "/Matrix [0.01 0 0 0.01 72 700] /Resources << /Font << /F1 5 0 R >> >>",
                b"BT /F1 12 Tf 0 0 Td (Quantity) Tj ET",
            ),
        ],
    )
    return pdf


def _decode(content: str, *, options: dict | None = None, **kwargs) -> Page:
    pdf = _pdf(content, **kwargs)
    page = parse_results(pdf, page_numbers=[1], **(options or {}))[1].page
    return Page(
        chars=[
            cell for cell in _cells(page, dp.CellKind.char_cells) if cell[0].strip()
        ],
        words=_cells(page, dp.CellKind.word_cells),
        lines=_cells(page, dp.CellKind.line_cells),
    )


def _cells(page, kind: dp.CellKind) -> list[tuple[str, str]]:
    return [(c.text, c.visibility.name.replace("_", "-")) for c in page.cells(kind)]


def _text(text: str, x: float, y: float, size: float = 10, font: str = "F1") -> str:
    escaped = text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
    return f"BT /{font} {size} Tf {x} {y} Td ({escaped}) Tj ET\n"


def _body(size: float = 10) -> str:
    return "".join(_text(t, 72, 740 - 14 * i, size) for i, t in enumerate(BODY))


BODY_WORDS = " ".join(BODY).split()


# -- text too small to see -----------------------------------------------------


@pytest.mark.parametrize("colour", ["1 g", "0 g"])
def test_labels_too_small_to_see_do_not_join_the_value_between_them(colour):
    # "184.20" is 30.6 pt wide in Helvetica at 10 pt
    page = _decode(
        _body()
        + f"{colour} {_text('Parts used (kg)', 299.1, 650, 0.13)}"
        + f"0 g {_text('184.20', 300, 650)}"
        + f"{colour} {_text('.', 330.6, 650, 0.13)}"
    )

    assert page.painted_words() == [*BODY_WORDS, "184.20"]
    assert ("184.20", "painted") in page.lines
    hidden = [text for text, visibility in page.words if visibility == "too-small"]
    assert "".join(hidden) == "Partsused(kg)."


def test_a_label_too_small_to_see_does_not_join_the_value_it_ends_at():
    page = _decode(
        _body()
        + _text("Out", 299.8, 650, 0.13)
        + _text("184.20", 300, 650)
        + _text(".", 330.6, 650, 0.13)
    )

    assert page.painted_words() == [*BODY_WORDS, "184.20"]
    assert ("184.20", "painted") in page.lines


@pytest.mark.parametrize("detect_occluded_text", [True, False])
def test_a_label_under_the_background_of_its_cell_does_not_join_the_value(
    detect_occluded_text,
):
    page = _decode(
        _body()
        + _text("Out", 299.8, 650, 0.13)
        + "1 g 290 640 60 20 re f 0 g\n"
        + _text("184.20", 300, 650)
        + _text(".", 330.6, 650, 0.13),
        options={"detect_occluded_text": detect_occluded_text},
    )

    assert page.painted_words() == [*BODY_WORDS, "184.20"]
    assert ("Out", "too-small") in page.words


def test_a_box_that_holds_only_text_too_small_to_see_intersects_no_text():
    pdf = _pdf(_body() + _text("Label", 300, 650, 0.13) + _text("184.20", 400, 650))
    page = parse_results(pdf, page_numbers=[1])[1].page

    assert not page.intersects(dp.Rect(290, 640, 350, 670), dp.ContentMask.chars)
    assert page.intersects(dp.Rect(390, 640, 450, 670), dp.ContentMask.chars)


def _described_font(ascent: int, descent: int) -> str:
    return FLAT_FONT.replace("/Ascent 0", f"/Ascent {ascent}").replace(
        "/Descent 0", f"/Descent {descent}"
    )


@pytest.mark.parametrize("size", [0.13, 0.49])
def test_a_label_in_a_font_taller_than_its_size_does_not_join_the_value(size):
    """Ascent less descent is 1.45 em, and a second label of the font is larger."""
    page = _decode(
        _body()
        + _text("Out", 299.2, 650, size, "F2")
        + _text("184.20", 300, 650)
        + _text("x", 500, 100, 0.49, "F2"),
        fonts=[HELVETICA, _described_font(1160, -288)],
    )

    assert page.painted_words() == [*BODY_WORDS, "184.20"]


def test_the_size_is_taken_through_the_text_matrix_and_the_ctm():
    page = _decode(
        _body()
        + "q 0.1 0 0 0.1 0 0 cm BT /F1 12 Tf 0.1 0 0 0.1 3000 6500 Tm (Label) Tj ET Q"
    )

    assert page.words[-1] == ("Label", "too-small")


def test_text_in_a_form_scaled_down_is_too_small():
    page = _decode(_body() + "/Fm1 Do")

    assert page.words[-1] == ("Quantity", "too-small")


def test_a_label_too_small_to_see_may_carry_an_actual_text():
    page = _decode(
        _body()
        + "/Span << /ActualText (Weight of the parts used) >> BDC "
        + _text("Parts used in kilograms", 297, 650, 0.13)
        + "EMC "
        + _text("184.20", 300, 650)
        + _text(".", 330.6, 650, 0.13)
    )

    assert page.painted_words() == [*BODY_WORDS, "184.20"]
    assert ("Weight of the parts used", "too-small") in page.words


def test_full_stops_too_small_to_see_need_no_letter_beside_them():
    page = _decode(
        _body()
        + "".join(
            _text("184.20", 300, y) + _text(".", 330.6, y, 0.13)
            for y in (650, 630, 610)
        )
    )

    assert page.painted_words() == [*BODY_WORDS, "184.20", "184.20", "184.20"]


def test_a_copy_too_small_to_see_does_not_replace_the_digit_drawn_over_it():
    page = _decode(_body() + _text("4", 300, 650, 0.13) + _text("4,110.55", 300, 650))

    assert page.painted_words()[-1] == "4,110.55"


def test_text_that_paints_nothing_keeps_its_own_reason():
    page = _decode(_body() + "BT /F1 0.13 Tf 3 Tr 300 650 Td (Label) Tj ET")

    assert page.words[-1] == ("Label", "invisible")


def test_the_editor_lists_text_too_small_to_see():
    pdf = _pdf(_body() + _text("Label", 299, 650, 0.13) + _text("184.20", 300, 650))

    with dp.PdfEditor(source=pdf) as editor, editor.page(1) as page:
        words = _cells(page, dp.CellKind.word_cells)

    assert [w for w in words if w[1] != "painted"] == [("Label", "too-small")]


# -- small text and small marks that can be seen -------------------------------


def test_punctuation_of_normal_text_is_painted():
    page = _decode(_body() + _text("-1,184.20; 'x' 3.5.", 300, 650, 6))

    assert {v for _, v in page.chars} == {"painted"}
    assert page.painted_words()[len(BODY_WORDS) :] == ["-1,184.20;", "'x'", "3.5."]


def test_superscripts_and_small_print_are_painted():
    page = _decode(
        _body(12)
        + "BT /F1 12 Tf 300 650 Td (area 12 m) Tj 4 Ts /F1 3 Tf (2) Tj ET\n"
        + _text("Printed on recycled paper.", 72, 40, 1.5)
    )

    assert {v for _, v in page.chars} == {"painted"}


def test_the_footnote_digit_of_a_figure_scaled_down_is_painted():
    """`2206.01062.pdf` p1 shows whole pages in a figure: their footnote
    digits are set in 0.97 pt beside body text of 9 pt."""
    page = _decode(
        _body() + _text("28 August", 300, 650, 1.6) + _text("1", 307, 650.6, 0.97)
    )

    assert {v for _, v in page.chars} == {"painted"}


def test_text_under_half_a_point_near_the_size_of_the_page_text_is_painted():
    """A page placed at a twentieth of its size, as on a contact sheet."""
    page = _decode(f"q 0.05 0 0 0.05 0 0 cm {_body(8)}{_text('184.20', 300, 650)}Q")

    assert {v for _, v in page.chars} == {"painted"}


def test_the_point_is_measured_in_the_user_unit_of_the_page():
    """/UserUnit 10: a 0.4 unit note is 4 pt high beside a 90 pt heading."""
    content = _text("Heading of the sheet", 30, 700, 9) + _text(
        "Note 1.5", 30, 650, 0.4
    )

    page = _decode(content, page="/UserUnit 10")

    assert {v for _, v in page.chars} == {"painted"}


def test_a_user_unit_may_be_a_fraction():
    """/UserUnit 1.5: type of 0.4 units is 0.6 pt, of 0.3 units 0.45 pt."""
    content = _body() + _text("Seen", 300, 650, 0.4) + _text("Hidden", 300, 600, 0.3)

    page = _decode(content, page="/UserUnit 1.5")

    assert page.words[-2:] == [("Seen", "painted"), ("Hidden", "too-small")]


def test_a_font_whose_descriptor_gives_no_height_is_painted():
    page = _decode(
        _body() + _text("-1,184.20", 300, 650, 10, "F2"), fonts=[HELVETICA, FLAT_FONT]
    )

    assert {v for _, v in page.chars} == {"painted"}
    assert "".join(text for text, _ in page.chars).endswith("-1,184.20")


def test_a_font_whose_glyphs_are_much_larger_than_its_size_is_painted():
    """Size 0.4, but its glyphs are 20 em high: 8 pt on the page."""
    page = _decode(
        _body() + _text("184.20", 300, 650, 0.4, "F2"),
        fonts=[HELVETICA, _described_font(16000, -4000)],
    )

    assert {v for _, v in page.chars} == {"painted"}


def test_narrow_glyphs_of_small_print_without_a_height_are_painted():
    """At 3 pt the box of `.` or `i` is flat and 0.8 pt wide: only the font
    size tells that it is not small type."""
    font = FLAT_FONT.replace("500 " * 95, "278 " * 95)
    page = _decode(
        _body() + _text("limit -15.5", 300, 650, 3, "F2"), fonts=[HELVETICA, font]
    )

    assert {v for _, v in page.chars} == {"painted"}


# -- Type 3 fonts, whose size is in the /FontMatrix ----------------------------


def _type3(glyphs: dict[str, tuple[int, int, int, int]]):
    """A bitmap-style font: one glyph space unit is one text space unit.

    `glyphs` gives the ink box of each character in 1/1000 of the em that the
    page scales it to; every glyph advances by 600.
    """
    first, last = min(map(ord, glyphs)), max(map(ord, glyphs))
    names = {ord(c): f"uni{ord(c):04X}" for c in glyphs}
    procs = []
    for c, (x0, y0, x1, y1) in glyphs.items():
        code = f"600 0 {x0} {y0} {x1} {y1} d1 {x0} {y0} {x1 - x0} {y1 - y0} re f"
        procs.append((names[ord(c)], code))
    return first, last, names, procs


def _type3_pdf(fonts: list[dict[str, tuple[int, int, int, int]]], content: str):
    """Helvetica as F1, then one Type 3 font per entry as F2, F3, ..."""
    objects: list[str | bytes] = [HELVETICA, *("" for _ in fonts)]
    resources = "/F1 5 0 R"
    for index, glyphs in enumerate(fonts):
        first, last, names, procs = _type3(glyphs)
        refs = []
        for name, code in procs:
            objects.append(stream_object("", code.encode("latin-1")))
            refs.append(f"/{name} {len(objects) + 4} 0 R")
        widths = " ".join(
            "600" if code in names else "0" for code in range(first, last + 1)
        )
        differences = " ".join(
            f"{code} /{name}" for code, name in sorted(names.items())
        )
        objects[index + 1] = (
            "<< /Type /Font /Subtype /Type3 /FontBBox [0 0 0 0] "
            f"/FontMatrix [1 0 0 1 0 0] /FirstChar {first} /LastChar {last} "
            f"/Widths [{widths}] /Encoding << /Type /Encoding "
            f"/Differences [{differences}] >> /CharProcs << {' '.join(refs)} >> "
            "/Resources << >> >>"
        )
        resources += f" /F{index + 2} {index + 6} 0 R"
    return simple_page_pdf(
        content,
        resources=f"/Font << {resources} >>",
        media_box="[0 0 612 792]",
        extra_objects=objects,
    )


def _type3_chars(fonts, content: str) -> list[tuple[str, str]]:
    page = parse_results(_type3_pdf(fonts, content), page_numbers=[1])[1].page
    chars = _cells(page, dp.CellKind.char_cells)
    names = [c.font_name for c in page.cells(dp.CellKind.char_cells)]
    return [
        char
        for char, name in zip(chars, names)
        if name != "/Helvetica" and char[0].strip()
    ]


DIGIT = (50, 0, 550, 700)
POINT = (250, 0, 350, 100)


def _type3_text(text: str, x: float, y: float, em: float, font: str) -> str:
    scale = em / 1000
    return f"BT /{font} 1 Tf {scale} 0 0 {scale} {x} {y} Tm ({text}) Tj ET\n"


def test_the_decimal_point_of_a_type3_font_of_its_own_is_painted():
    """Its font size is 0.006 and its ink 0.6 pt: neither says how large it is."""
    chars = _type3_chars(
        [dict.fromkeys("0248", DIGIT), {".": POINT}],
        _body()
        + _type3_text("84", 300, 650, 6, "F2")
        + _type3_text(".", 307.2, 650, 6, "F3")
        + _type3_text("20", 310.8, 650, 6, "F2"),
    )

    assert chars == [(c, "painted") for c in "84.20"]


def test_the_decimal_point_of_a_type3_font_with_digits_is_painted():
    chars = _type3_chars(
        [{**dict.fromkeys("0248", DIGIT), ".": POINT}],
        _body() + _type3_text("84.20", 300, 650, 6, "F2"),
    )

    assert chars == [(c, "painted") for c in "84.20"]
