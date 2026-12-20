#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Peak memory of a parse-only page whose images are drawn from forms or inline.

A parse-only page does not defilter image samples (spec §6.1, b8). An image
local to a form XObject, and every inline image (#536), was defiltered anyway,
so such a page peaked at the decoded size of its images. The same images
named in the page's own /Resources were never decoded, and serve as the
reference here.

Each page is parsed in a fresh child process, and its peak RSS read with
wait4(). The children are started from a small monitor process, so on Linux
no child inherits the RSS of pytest.

CI does not run them (it picks tests/test_unit_*.py); run them with `uv run pytest tests/test_measured_*.py`.
"""

from __future__ import annotations

import json
import subprocess
import sys
import zlib
from pathlib import Path
from textwrap import dedent

import pytest

from tests.pdf_builder import build_pdf, content_stream, simple_page_pdf, stream_object

_SUPPORTED = sys.platform == "darwin" or sys.platform.startswith("linux")

N_IMAGES = 8
SIDE = 2048
DECODED_MB = SIDE * SIDE * 3 / 2**20  # one image, 12 MB

INLINE_SIDE = 3000
INLINE_DECODED_MB = INLINE_SIDE * INLINE_SIDE * 3 / 2**20  # 26 MB

_CHILD = dedent("""\
    import sys
    import docling_pdf as dp

    dp.set_log_level(dp.LogLevel.fatal)
    parser = dp.Parser(threads=1)
    doc = parser.load(dp.Source.from_file(sys.argv[1]))
    results = list(parser.run([dp.PageRequest.pages(doc, [1])]))
    assert len(results) == 1 and results[0]
    """)

_MONITOR = dedent("""\
    import json
    import os
    import sys

    # ru_maxrss is in bytes on macOS and in KiB on Linux
    unit = 1 if sys.platform == "darwin" else 1024
    peaks = {}
    for path in sys.argv[2:]:
        pid = os.posix_spawn(sys.executable, [sys.executable, "-c", sys.argv[1], path], os.environ)
        _, status, usage = os.wait4(pid, 0)
        assert os.waitstatus_to_exitcode(status) == 0, path
        peaks[path] = usage.ru_maxrss * unit / 2**20
    print(json.dumps(peaks))
    """)


def _peak_mb(*paths: Path) -> list[float]:
    names = [str(p) for p in paths]
    peaks = json.loads(
        subprocess.check_output(
            [sys.executable, "-c", _MONITOR, _CHILD, *names], text=True
        )
    )
    return [peaks[name] for name in names]


def _rgb_image(side: int, shade: int) -> bytes:
    pixels = bytes([shade, 40, 255 - shade]) * (side * side)
    return stream_object(
        f"/Type /XObject /Subtype /Image /Width {side} /Height {side} "
        "/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode",
        zlib.compress(pixels),
    )


def _eight_images_pdf(*, in_forms: bool) -> bytes:
    """N_IMAGES Flate images on one page, each in a form of its own or named by the page."""
    names = []
    draws = []
    objects: list[str | bytes] = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "",
        "",
    ]
    for i in range(N_IMAGES):
        image = len(objects) + 1
        objects.append(_rgb_image(SIDE, 20 * i))
        x, y = 20 + (i % 4) * 45, 20 + (i // 4) * 45
        if in_forms:
            form = len(objects) + 1
            objects.append(
                stream_object(
                    "/Type /XObject /Subtype /Form /BBox [0 0 40 40] "
                    f"/Resources << /XObject << /Im0 {image} 0 R >> >>",
                    b"q 40 0 0 40 0 0 cm /Im0 Do Q",
                )
            )
            names.append(f"/Fm{i} {form} 0 R")
            draws.append(f"q 1 0 0 1 {x} {y} cm /Fm{i} Do Q")
        else:
            names.append(f"/Im{i} {image} 0 R")
            draws.append(f"q 40 0 0 40 {x} {y} cm /Im{i} Do Q")
    objects[2] = (
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] "
        f"/Resources << /XObject << {' '.join(names)} >> >> /Contents 4 0 R >>"
    )
    objects[3] = content_stream("\n".join(draws))
    return build_pdf(objects)


def _inline_pdf() -> bytes:
    data = zlib.compress(bytes([200, 40, 40]) * (INLINE_SIDE * INLINE_SIDE))
    assert b"EI" not in data, "the samples would end the inline image early"
    content = (
        f"q 100 0 0 100 20 20 cm BI /W {INLINE_SIDE} /H {INLINE_SIDE} "
        "/CS /RGB /BPC 8 /F /Fl ID ".encode("latin-1")
        + data
        + b" EI Q"
    )
    return simple_page_pdf(content.decode("latin-1"))


def _xobject_pdf() -> bytes:
    return simple_page_pdf(
        "q 100 0 0 100 20 20 cm /Im0 Do Q",
        resources="/XObject << /Im0 5 0 R >>",
        extra_objects=[_rgb_image(INLINE_SIDE, 200)],
    )


@pytest.mark.skipif(not _SUPPORTED, reason="reads ru_maxrss from wait4 on macOS/Linux")
def test_parse_only_images_in_forms_cost_what_page_level_images_cost(tmp_path: Path):
    forms = tmp_path / "forms.pdf"
    page_level = tmp_path / "page_level.pdf"
    forms.write_bytes(_eight_images_pdf(in_forms=True))
    page_level.write_bytes(_eight_images_pdf(in_forms=False))

    forms_mb, page_level_mb = _peak_mb(forms, page_level)

    # Decoding them costs N_IMAGES times DECODED_MB more.
    assert forms_mb - page_level_mb < DECODED_MB, (
        f"parse-only peak: {forms_mb:.0f} MB with the images in forms, "
        f"{page_level_mb:.0f} MB with them at page level; one decoded image is {DECODED_MB:.0f} MB"
    )


@pytest.mark.skipif(not _SUPPORTED, reason="reads ru_maxrss from wait4 on macOS/Linux")
def test_parse_only_inline_image_costs_what_an_image_xobject_costs(tmp_path: Path):
    inline = tmp_path / "inline.pdf"
    xobject = tmp_path / "xobject.pdf"
    inline.write_bytes(_inline_pdf())
    xobject.write_bytes(_xobject_pdf())

    inline_mb, xobject_mb = _peak_mb(inline, xobject)

    # Defiltering it costs at least one decoded copy more (#536).
    assert inline_mb - xobject_mb < INLINE_DECODED_MB / 4, (
        f"parse-only peak: {inline_mb:.0f} MB for the inline image, "
        f"{xobject_mb:.0f} MB for the same image as an XObject; decoded it is {INLINE_DECODED_MB:.0f} MB"
    )
