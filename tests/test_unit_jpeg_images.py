#!/usr/bin/env python
"""A four-component JPEG under a colour space that cannot describe it.

`jpeg_retry_logic.pdf` declares /DeviceRGB over a four-component Adobe JPEG.
ISO 32000-1, 8.9.5.1 does not allow that, and it breaks the decode twice over:
libjpeg refuses to convert YCCK to RGB at all ("Unsupported color conversion
request"), and once the data is decoded in its own colour space there is
nothing left in the dictionary to say which way its four bytes read.

For a /DeviceCMYK image there is no such doubt -- the samples are ink amounts
mapped by /Decode, and `test_unit_colorspaces.py::test_cmyk_jpeg_keeps_its_ink`
holds that line, since the corpus has Adobe APP14 JPEGs with transform 2 in
both polarities and the marker settles nothing. It is only here, where the file
has already contradicted itself, that the APP14 marker becomes the one
statement about the samples on offer: Adobe stores 255 minus the ink.
"""

from __future__ import annotations

import io
import zlib

import pytest
from PIL import Image

from tests.pdf_builder import (
    parse_results,
    render_page,
    simple_page_pdf,
    stream_object,
)
from tests.rendering_regression import (
    center_color,
    page_bitmap_artifacts,
    region_image,
)

# The image covers the middle 100x100 points of a 200x200 page; this box sits
# well inside it. (left, top, right, bottom) in points from the top-left.
PATCH = (90.0, 90.0, 110.0, 110.0)

# The ink model behind /DeviceCMYK does not send full black to exactly (0,0,0)
# nor blank paper to exactly (255,255,255), so these are the two ends of the
# range rather than exact colours. Reading the samples the wrong way round
# swaps them, which is the failure under test.
DARK = 80.0
LIGHT = 200.0


def adobe_inverted_cmyk_jpeg(ink: tuple[int, int, int, int]) -> bytes:
    """A solid four-component JPEG holding 255 minus the ink, as Adobe writes.

    Pillow saves a "CMYK" image through libjpeg with rawmode "CMYK;I" and an
    APP14 Adobe marker, which is exactly the polarity of the logo in
    `jpeg_retry_logic.pdf`: blank paper comes back out of libjpeg as
    (255, 255, 255, 255).
    """
    buffer = io.BytesIO()
    Image.new("CMYK", (16, 16), ink).save(buffer, format="JPEG", quality=95)

    payload = buffer.getvalue()
    assert b"Adobe" in payload[:256], "the fixture wants an APP14 Adobe marker"
    return payload


def jpeg_page(payload: bytes) -> bytes:
    """One JPEG over the middle of a 200x200 page, declared /DeviceRGB.

    The mismatch is the point: it is what jpeg_retry_logic.pdf says, and it is
    what leaves the samples' polarity to the APP14 marker.
    """
    image = stream_object(
        "/Type /XObject /Subtype /Image /Width 16 /Height 16 "
        "/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode",
        payload,
    )

    return simple_page_pdf(
        "q\n100 0 0 100 50 50 cm\n/Im0 Do\nQ\n",
        resources="/XObject << /Im0 5 0 R >>",
        extra_objects=[image],
    )


def brightness(rgb: tuple[int, int, int]) -> float:
    return sum(rgb) / 3.0


@pytest.mark.parametrize(
    "ink, what, floor, ceiling",
    [
        ((0, 0, 0, 0), "blank paper", LIGHT, 255.0),
        ((0, 0, 0, 255), "full black", 0.0, DARK),
    ],
)
def test_mismatched_colorspace_reads_adobe_polarity(
    ink: tuple[int, int, int, int], what: str, floor: float, ceiling: float
):
    """Blank paper stays light and full ink stays dark under /DeviceRGB.

    Reading these samples as ink is what turned the logo on page 1 of
    jpeg_retry_logic.pdf into a black box: blank paper decodes out of libjpeg
    as (255, 255, 255, 255), which is every ink at full strength.
    """
    rendered = center_color(
        region_image(render_page(jpeg_page(adobe_inverted_cmyk_jpeg(ink))), PATCH)
    )

    assert floor <= brightness(rendered) <= ceiling, (
        f"{what} rendered as {rendered}; the four bytes of an Adobe JPEG under "
        "a three-component /ColorSpace hold 255 minus the ink"
    )


# --- the encoded bytes of a CMYK image ---------------------------------------

RED_INK = (0, 255, 255, 0)
INVERTED_INK = (255, 0, 0, 255)
INVERTS = " /Decode [1 0 1 0 1 0 1 0]"
ICC_4 = stream_object("/N 4 /Alternate /DeviceCMYK", b"no profile")
TINT_4 = stream_object(
    "/FunctionType 4 /Domain [0 1 0 1 0 1 0 1] /Range [0 1 0 1 0 1 0 1]", b"{}"
)
DEVICE_N_4 = "[/DeviceN [/Cyan /Magenta /Yellow /Black] /DeviceCMYK 6 0 R]"


def cmyk_page(
    colorspace: str, filter_name: str, payload: bytes, decode: str, *extra: bytes
) -> bytes:
    """One 16x16 image over the middle of a 200x200 page."""
    image = stream_object(
        "/Type /XObject /Subtype /Image /Width 16 /Height 16 "
        f"/ColorSpace {colorspace} /BitsPerComponent 8 /Filter {filter_name}{decode}",
        payload,
    )
    return simple_page_pdf(
        "q\n100 0 0 100 50 50 cm\n/Im0 Do\nQ\n",
        resources="/XObject << /Im0 5 0 R >>",
        extra_objects=[image, *extra],
    )


def flate(samples: tuple[int, int, int, int]) -> bytes:
    return zlib.compress(bytes(samples) * 256)


# Each page paints red. `adobe_inverted_cmyk_jpeg(ink)` stores 255 minus its
# argument, so the inverted ink is what makes it store plain ink.
RED_PAGES = {
    "flate": cmyk_page("/DeviceCMYK", "/FlateDecode", flate(RED_INK), ""),
    "flate-decode": cmyk_page(
        "/DeviceCMYK", "/FlateDecode", flate(INVERTED_INK), INVERTS
    ),
    "jpeg-decode": cmyk_page(
        "/DeviceCMYK", "/DCTDecode", adobe_inverted_cmyk_jpeg(RED_INK), INVERTS
    ),
    "jpeg-icc": cmyk_page(
        "[/ICCBased 6 0 R]",
        "/DCTDecode",
        adobe_inverted_cmyk_jpeg(INVERTED_INK),
        "",
        ICC_4,
    ),
    "jpeg-icc-decode": cmyk_page(
        "[/ICCBased 6 0 R]",
        "/DCTDecode",
        adobe_inverted_cmyk_jpeg(RED_INK),
        INVERTS,
        ICC_4,
    ),
    "jpeg-device-n": cmyk_page(
        DEVICE_N_4,
        "/DCTDecode",
        adobe_inverted_cmyk_jpeg(INVERTED_INK),
        "",
        TINT_4,
    ),
    # A three-component dictionary: the marker of the source decides.
    "jpeg-rgb": cmyk_page(
        "/DeviceRGB", "/DCTDecode", adobe_inverted_cmyk_jpeg(RED_INK), ""
    ),
    "jpeg-rgb-decode-3": cmyk_page(
        "/DeviceRGB",
        "/DCTDecode",
        adobe_inverted_cmyk_jpeg(RED_INK),
        " /Decode [1 0 1 0 1 0]",
    ),
    "jpeg-rgb-decode-4": cmyk_page(
        "/DeviceRGB", "/DCTDecode", adobe_inverted_cmyk_jpeg(RED_INK), INVERTS
    ),
}


def assert_red_in_an_adobe_aware_reader(encoded: bytes) -> None:
    """Pillow reads the APP14 marker, as browsers do."""
    with Image.open(io.BytesIO(encoded)) as image:
        assert image.mode == "CMYK"
        assert "adobe" in image.info
        ink = image.getpixel((8, 8))
    assert all(abs(got - want) <= 3 for got, want in zip(ink, RED_INK, strict=True)), (
        f"the exported JPEG reads as ink {ink}, the image is {RED_INK}"
    )


@pytest.mark.parametrize("pdf", RED_PAGES.values(), ids=RED_PAGES.keys())
def test_exported_cmyk_jpeg_is_not_inverted(pdf: bytes):
    """The render, `encoded_image` and the bitmap export show the same red."""
    red, green, blue = center_color(region_image(render_page(pdf), PATCH))
    assert red > green + 100 and red > blue + 100

    page = parse_results(pdf, keep_image_bytes=True)[1].page
    assert_red_in_an_adobe_aware_reader(bytes(page.encoded_image(0).bytes))

    (bitmap,), _ = page_bitmap_artifacts(render_page(pdf))
    if b"/DeviceN" in pdf:  # its tints are RGB before the export sees them
        assert bitmap["pixel_format"] == "rgb"
    else:
        assert bitmap["pixel_format"] == "cmyk"
        assert_red_in_an_adobe_aware_reader(bytes(bitmap["encoded_data"]))


def test_plain_cmyk_jpeg_is_handed_on_unchanged():
    """An 8-bit /DeviceCMYK JPEG without /Decode needs no re-encoding."""
    payload = adobe_inverted_cmyk_jpeg(INVERTED_INK)
    pdf = cmyk_page("/DeviceCMYK", "/DCTDecode", payload, "")

    page = parse_results(pdf, keep_image_bytes=True)[1].page
    assert bytes(page.encoded_image(0).bytes) == payload
