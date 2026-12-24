# SPDX-License-Identifier: MIT
"""Per-page operation budget and mid-page cancellation (docling-pdf#539)."""

from __future__ import annotations

import threading
import time
import zlib

import pytest

from docling_pdf import _native as dp
from tests.pdf_builder import build_pdf, stream_object

STROKE_UNIT = b"0 0 m 1 1 l S\n"  # 3 operators per repetition


def _stroke_pdf(repeats: int) -> bytes:
    """Build a one-page PDF repeating `0 0 m 1 1 l S` `repeats` times."""
    content = STROKE_UNIT * repeats
    return build_pdf(
        [
            "<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R >>",
            stream_object("", content),
        ]
    )


def _nested_form_pdf(form_repeats: int, draws: int) -> bytes:
    """Build a one-page PDF that invokes a Form XObject `draws` times."""
    page_content = (b"/F1 Do\n") * draws
    form_content = STROKE_UNIT * form_repeats
    return build_pdf(
        [
            "<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] "
            "/Resources << /XObject << /F1 5 0 R >> >> /Contents 4 0 R >>",
            stream_object("", page_content),
            stream_object(
                "/Type /XObject /Subtype /Form /BBox [0 0 200 200]",
                form_content,
            ),
        ]
    )


def test_max_page_operations_rejects_below_minus_one() -> None:
    source = dp.Source.from_bytes(_stroke_pdf(1))
    with dp.Parser(threads=1) as parser:
        doc = parser.load(source)
        with pytest.raises(dp.InvalidArgumentError):
            parser.run([dp.PageRequest.all(doc, max_page_operations=-2)])
    with dp.PdfEditor(source=source) as editor:
        with pytest.raises(dp.InvalidArgumentError):
            editor.page(1, max_page_operations=-2)


def test_max_page_operations_exact_boundary_and_blank_page() -> None:
    # 10 repetitions * 3 operators (m, l, S) = 30 operators.
    source = dp.Source.from_bytes(_stroke_pdf(10))
    with dp.Parser(threads=1) as parser:
        doc = parser.load(source)

        with parser.run([dp.PageRequest.all(doc, max_page_operations=30)]) as run:
            result = run.next()
            assert result is not None and bool(result)
            assert run.next() is None

        with parser.run([dp.PageRequest.all(doc, max_page_operations=29)]) as run:
            result = run.next()
            assert result is not None and not bool(result)
            assert isinstance(result.error, dp.OverLimitError)
            assert result.error.page_number == 1
            assert run.next() is None

        with parser.run([dp.PageRequest.all(doc, max_page_operations=0)]) as run:
            result = run.next()
            assert result is not None and not bool(result)
            assert isinstance(result.error, dp.OverLimitError)
            assert run.next() is None

    blank = dp.Source.from_bytes(_stroke_pdf(0))
    with dp.Parser(threads=1) as parser:
        doc = parser.load(blank)
        with parser.run([dp.PageRequest.all(doc, max_page_operations=0)]) as run:
            result = run.next()
            assert result is not None and bool(result)
            assert run.next() is None


def test_max_page_operations_stops_huge_page_quickly() -> None:
    # 2,000,000 repetitions = 6,000,000 operators.
    source = dp.Source.from_bytes(_stroke_pdf(2_000_000))
    with dp.Parser(threads=1) as parser:
        doc = parser.load(source)
        start = time.monotonic()
        with parser.run([dp.PageRequest.all(doc, max_page_operations=10_000)]) as run:
            result = run.next()
            elapsed = time.monotonic() - start
            assert result is not None and not bool(result)
            assert isinstance(result.error, dp.OverLimitError)
            assert result.error.page_number == 1
            assert run.next() is None
        assert elapsed < 1.0, f"budgeted decode took {elapsed:.3f}s"

    with dp.PdfEditor(source=source) as editor:
        start = time.monotonic()
        with pytest.raises(dp.OverLimitError):
            editor.page(1, max_page_operations=10_000)
        elapsed = time.monotonic() - start
        assert elapsed < 1.0, f"budgeted editor decode took {elapsed:.3f}s"


def test_default_unlimited_still_decodes() -> None:
    source = dp.Source.from_bytes(_stroke_pdf(20_000))
    with dp.Parser(threads=1) as parser:
        doc = parser.load(source)
        with parser.run([dp.PageRequest.all(doc)]) as run:
            result = run.next()
            assert result is not None and bool(result)
            assert len(result.page.shapes()) == 20_000
            assert run.next() is None


def test_nested_form_xobjects_share_page_operation_budget() -> None:
    # 20 draws * (1 Do + 100 * 3 ops inside /F1) = 6,020 operators.
    source = dp.Source.from_bytes(_nested_form_pdf(form_repeats=100, draws=20))
    with dp.Parser(threads=1) as parser:
        doc = parser.load(source)

        with parser.run([dp.PageRequest.all(doc, max_page_operations=500)]) as run:
            result = run.next()
            assert result is not None and not bool(result)
            assert isinstance(result.error, dp.OverLimitError)
            assert run.next() is None

        with parser.run([dp.PageRequest.all(doc)]) as run:
            result = run.next()
            assert result is not None and bool(result)
            assert run.next() is None


def test_cancel_run_interrupts_active_page_decode() -> None:
    # 2,000,000 repetitions = 6,000,000 operators.
    source = dp.Source.from_bytes(_stroke_pdf(2_000_000))
    with dp.Parser(threads=2) as parser:
        doc = parser.load(source)
        with parser.run([dp.PageRequest.all(doc)]) as run:
            seen: list[dp.PageResult | None] = []

            def consumer() -> None:
                seen.append(run.next())

            thread = threading.Thread(target=consumer)
            thread.start()
            time.sleep(0.1)

            cancel_start = time.monotonic()
            run.cancel()
            thread.join(timeout=5.0)
            assert not thread.is_alive(), "consumer thread did not wake after cancel()"
            # Closing the run joins the C++ worker threads.
            run.close()
            cancel_elapsed = time.monotonic() - cancel_start

        assert seen == [None], f"expected cancelled run (None), got {seen!r}"
        assert cancel_elapsed < 2.0, (
            f"worker took {cancel_elapsed:.3f}s to stop after cancel()"
        )


def test_cancel_document_interrupts_active_page_decode() -> None:
    huge = dp.Source.from_bytes(_stroke_pdf(2_000_000))
    small = dp.Source.from_bytes(_stroke_pdf(10))
    with dp.Parser(threads=2) as parser:
        doc_huge = parser.load(huge)
        doc_small = parser.load(small)
        with parser.run(
            [dp.PageRequest.all(doc_huge), dp.PageRequest.all(doc_small)]
        ) as run:
            seen: list[dp.PageResult] = []
            done = threading.Event()

            def consumer() -> None:
                while True:
                    item = run.next()
                    if item is None:
                        break
                    seen.append(item)
                done.set()

            thread = threading.Thread(target=consumer)
            thread.start()
            time.sleep(0.1)

            cancel_start = time.monotonic()
            run.cancel_document(doc_huge)
            assert done.wait(timeout=5.0), (
                "consumer did not finish after cancel_document()"
            )
            thread.join(timeout=5.0)
            run.close()
            cancel_elapsed = time.monotonic() - cancel_start

        small_results = [r for r in seen if r.document == doc_small]
        assert len(small_results) == 1 and bool(small_results[0])
        huge_errors = [r for r in seen if r.document == doc_huge and not bool(r)]
        assert not huge_errors, f"cancelled doc returned error: {huge_errors!r}"
        assert cancel_elapsed < 2.0, (
            f"worker took {cancel_elapsed:.3f}s to stop after cancel_document()"
        )


def _image_xobjects_pdf(count: int, side: int = 2000) -> bytes:
    """Build a one-page PDF with `count` distinct compressed RGB image XObjects.

    Each draw uses only 4 operators (`q ... cm /ImN Do Q`), keeping the total
    operator count low while each image decode is expensive.
    """
    compressed = zlib.compress(bytes(side * side * 3), level=1)
    xobj_entries = " ".join(f"/Im{i} {5 + i} 0 R" for i in range(count))
    page_content = "".join(
        f"q 100 0 0 100 0 0 cm /Im{i} Do Q\n" for i in range(count)
    ).encode("ascii")
    objects: list[str | bytes] = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] "
        f"/Resources << /XObject << {xobj_entries} >> >> /Contents 4 0 R >>",
        stream_object("", page_content),
    ]
    img_dict = (
        f"/Type /XObject /Subtype /Image /Width {side} /Height {side} "
        f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode"
    )
    for _ in range(count):
        objects.append(stream_object(img_dict, compressed))
    return build_pdf(objects)


def test_cancel_run_interrupts_low_operator_expensive_page() -> None:
    # 40 distinct 2000x2000 RGB image XObjects = only 160 operators total.
    source = dp.Source.from_bytes(_image_xobjects_pdf(40, side=2000))
    with dp.Parser(threads=2) as parser:
        doc = parser.load(source)
        with parser.run([dp.PageRequest.all(doc, renderable=True)]) as run:
            seen: list[dp.PageResult | None] = []

            def consumer() -> None:
                seen.append(run.next())

            thread = threading.Thread(target=consumer)
            thread.start()
            time.sleep(0.1)

            cancel_start = time.monotonic()
            run.cancel()
            thread.join(timeout=5.0)
            assert not thread.is_alive(), "consumer thread did not wake after cancel()"
            run.close()
            cancel_elapsed = time.monotonic() - cancel_start

        assert seen == [None], f"expected cancelled run (None), got {seen!r}"
        assert cancel_elapsed < 2.0, (
            f"worker took {cancel_elapsed:.3f}s to stop after cancel() on low-op page"
        )
