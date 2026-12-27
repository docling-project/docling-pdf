"""Zero-width marks after a letter: collecting the line costs linear time in their number.

CI does not run this (it picks tests/test_unit_*.py); run it with `uv run pytest tests/test_measured_*.py`.
"""

import time

import docling_pdf as dp
from tests.test_unit_actualtext_marks import _parse, _text


def test_many_marks_after_one_letter_parse_in_linear_time():
    # One letter and 32,000 marks. Walking back over all of them at every mark
    # took 24 seconds on one machine and 107 on another; remembering the
    # letter takes well under a second. The copies of a mark at one spot are
    # read as one.
    content = "(P) Tj" + f" ({'T' * 200}) Tj" * 160

    started = time.monotonic()
    page = _parse(content)
    elapsed = time.monotonic() - started

    assert page.cells(dp.CellKind.line_cells).text() == [_text("PT")]
    assert elapsed < 5.0, f"parsing took {elapsed:.1f} s"
