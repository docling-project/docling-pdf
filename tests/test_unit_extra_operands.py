# SPDX-License-Identifier: MIT

"""Content operators with extra operands use the trailing ones.

When a PDF content operator receives more operands than it takes, readers use
the last ``num_instr`` operands (the ones closest to the operator) and ignore
the leading extras. ``pdf_state<GRPH>::verify`` already trims leading extras,
whereas ``TEXT``, ``SHAPE`` and ``GLOBAL`` kept them and read the first ones.
"""

from __future__ import annotations

import pytest

import docling_pdf as dp
from tests.pdf_builder import cell_box, parse_page, simple_page_pdf

FONT = (
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
)


def _text_box(content: str) -> tuple[float, float, float, float]:
    pdf = simple_page_pdf(
        content,
        resources="/Font << /F1 5 0 R >>",
        media_box="[0 0 300 300]",
        extra_objects=[FONT],
    )
    page = parse_page(pdf)
    (cell,) = list(page.cells(dp.CellKind.line_cells))
    assert cell.text == "A"
    box = cell_box(cell)
    return (box.l, box.b, box.r, box.t)


def _shape_bounds(content: str) -> list[tuple[float, float, float, float]]:
    pdf = simple_page_pdf(content, media_box="[0 0 300 300]")
    page = parse_page(pdf)
    return [
        (min(shape.x), min(shape.y), max(shape.x), max(shape.y))
        for shape in page.shapes()
    ]


def test_td_with_extra_leading_operand_uses_last_two() -> None:
    expected = _text_box("BT /F1 12 Tf 10 20 Td (A) Tj ET")
    actual = _text_box("BT /F1 12 Tf 99 10 20 Td (A) Tj ET")
    assert actual == pytest.approx(expected, abs=1e-6)


@pytest.mark.parametrize(
    ("with_extra", "without_extra"),
    [
        ("5 99 0 0 100 100 re f", "0 0 100 100 re f"),
        ("5 0 0 100 100 50 50 re f", "100 100 50 50 re f"),
    ],
)
def test_re_with_extra_leading_operands_uses_last_four(
    with_extra: str, without_extra: str
) -> None:
    expected = _shape_bounds(without_extra)
    actual = _shape_bounds(with_extra)
    assert len(actual) == len(expected) == 1
    assert actual[0] == pytest.approx(expected[0], abs=1e-6)


def test_cm_with_extra_leading_operand_uses_last_six() -> None:
    expected = _text_box("q 1 0 0 1 72 72 cm BT /F1 12 Tf 10 20 Td (A) Tj ET Q")
    actual = _text_box("q 9 1 0 0 1 72 72 cm BT /F1 12 Tf 10 20 Td (A) Tj ET Q")
    assert actual == pytest.approx(expected, abs=1e-6)


def test_g_with_extra_leading_operand_uses_last_one() -> None:
    def fill_rgb(content: str) -> tuple[int, int, int]:
        pdf = simple_page_pdf(content, media_box="[0 0 300 300]")
        page = parse_page(pdf)
        (shape,) = list(page.shapes())
        return (shape.rgb_filling_r, shape.rgb_filling_g, shape.rgb_filling_b)

    assert fill_rgb("99 0.5 g 0 0 100 100 re f") == fill_rgb("0.5 g 0 0 100 100 re f")


def test_too_few_operands_is_still_skipped() -> None:
    pdf = simple_page_pdf(
        "BT /F1 12 Tf 20 200 Td Tw (A) Tj ET",
        resources="/Font << /F1 5 0 R >>",
        media_box="[0 0 300 300]",
        extra_objects=[FONT],
    )
    page = parse_page(pdf)
    assert page.cells(dp.CellKind.line_cells).text() == ["A"]
