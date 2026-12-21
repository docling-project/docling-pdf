#!/usr/bin/env python
"""A font whose descriptor and font box give no height still gets cells with height.

With /Ascent 0, /Descent 0 and /FontBBox [0 0 0 0], every cell of the font had
zero height. Such a cell is not drawn, so the text was lost (#545).
"""

import pytest

import docling_pdf as dp
from tests.pdf_builder import cell_box, parse_page, simple_page_pdf


def _page_pdf(base_font: str) -> bytes:
    font = f"<< /Type /Font /Subtype /Type1 /BaseFont /{base_font} /FontDescriptor 6 0 R >>"
    descriptor = (
        f"<< /Type /FontDescriptor /FontName /{base_font} /Flags 32 "
        "/FontBBox [0 0 0 0] /ItalicAngle 0 /Ascent 0 /Descent 0 /CapHeight 0 /StemV 0 >>"
    )
    return simple_page_pdf(
        "BT /F1 20 Tf 50 100 Td (Hello) Tj ET\n",
        resources="/Font << /F1 5 0 R >>",
        extra_objects=[font, descriptor],
    )


@pytest.mark.parametrize(
    ("base_font", "bottom", "top"),
    [
        # Helvetica is a standard font: its own metrics, 718 and -207 at 20 pt.
        ("Helvetica", 100 - 0.207 * 20, 100 + 0.718 * 20),
        # An unknown font gets the default 0.75 em / -0.25 em.
        ("UnknownZeroMetrics", 100 - 0.25 * 20, 100 + 0.75 * 20),
    ],
)
def test_zero_metrics_give_cells_a_height(base_font, bottom, top) -> None:
    pdf = _page_pdf(base_font)
    page = parse_page(pdf)

    cells = list(page.cells(dp.CellKind.char_cells))
    assert "".join(c.text for c in cells) == "Hello"
    for cell in cells:
        box = cell_box(cell)
        assert box.height > 0
        assert box.b == pytest.approx(bottom)
        assert box.t == pytest.approx(top)
