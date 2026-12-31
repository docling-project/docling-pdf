#!/usr/bin/env python
"""Form-field widget appearance streams (PDF 32000-1, 12.5.5 and 12.7).

A widget's /AP normal appearance draws the field: its frame, its background,
and whatever mark the field's value puts inside it. The frame is form chrome
rather than page content, and painting it is visible damage on real documents
-- a producer that cannot embed a glyph is free to leave a bordered
placeholder button in its place, and those pages come out peppered with empty
squares that no viewer draws. pdfium paints none of it, even with the form
environment initialised and form drawing requested.

What the field draws *inside* itself is content and has to survive; a checkbox
whose tick disappeared would be a worse bug than the one being fixed. These
tests pin both halves of that split.
"""

from __future__ import annotations

import pytest

from tests.pdf_builder import (
    build_pdf,
    content_stream,
    render_page,
    render_results,
    stream_object,
)
from tests.rendering_regression import (
    assert_color_near,
    average_color,
    coverage_ratio,
    region_image,
)

# the widget sits well inside the page so its frame has empty margin around it
RECT = (60.0, 60.0, 140.0, 140.0)
SIDE = RECT[2] - RECT[0]

# region_image takes top-left coordinates; the page is 200pt tall
FRAME_BAND = (58.0, 58.0, 142.0, 72.0)
INSIDE = (80.0, 80.0, 120.0, 120.0)


def _widget_pdf(appearance: bytes) -> bytes:
    """One page whose only mark is a widget annotation's normal appearance."""
    return build_pdf(
        [
            "<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [5 0 R] >> >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] "
            "/Contents 4 0 R /Annots [5 0 R] >>",
            content_stream(""),
            "<< /Type /Annot /Subtype /Widget /FT /Btn /F 4 "
            f"/Rect [{RECT[0]} {RECT[1]} {RECT[2]} {RECT[3]}] "
            "/T (field0) /MK << /BC [0 0 0] >> /AP << /N 6 0 R >> >>",
            stream_object(
                f"/Type /XObject /Subtype /Form /BBox [0 0 {SIDE} {SIDE}]",
                appearance,
            ),
        ]
    )


def _frame_appearance() -> bytes:
    """Exactly what the placeholder buttons carry: a stroked border, nothing else."""
    return f"0 G\n1 w\n0.5 0.5 {SIDE - 1} {SIDE - 1} re s\n".encode("latin-1")


def test_widget_frame_is_not_painted():
    """The border a field draws around itself does not reach the page."""
    page = render_page(_widget_pdf(_frame_appearance()))

    coverage = coverage_ratio(region_image(page, FRAME_BAND))
    assert coverage < 0.02, (
        f"the widget's frame painted ({coverage:.3f} coverage along its top "
        "edge); an empty field must leave the page as it was"
    )


def test_widget_background_fill_is_not_painted():
    """A field that fills its whole rectangle is background, not content."""
    appearance = f"0.5 g\n0 0 {SIDE} {SIDE} re f\n".encode("latin-1")
    page = render_page(_widget_pdf(appearance))

    coverage = coverage_ratio(region_image(page, INSIDE))
    assert coverage < 0.02, (
        f"the widget's background fill painted ({coverage:.3f} coverage); it "
        "covers the field rectangle and is chrome like the frame"
    )


def test_widget_mark_inside_the_frame_is_kept():
    """A checkbox tick is the field's value and has to survive.

    Drawn together with the frame, so this also pins that dropping the frame
    does not take the rest of the appearance stream with it.
    """
    quarter = SIDE / 4
    appearance = (
        f"0 G\n1 w\n0.5 0.5 {SIDE - 1} {SIDE - 1} re s\n"
        f"4 w\n{quarter} {quarter} m\n{SIDE - quarter} {SIDE - quarter} l\ns\n"
    ).encode("latin-1")
    page = render_page(_widget_pdf(appearance))

    assert coverage_ratio(region_image(page, INSIDE)) > 0.02, (
        "the mark drawn inside the field did not paint; only the frame is chrome"
    )
    frame = coverage_ratio(region_image(page, FRAME_BAND))
    assert frame < 0.06, (
        f"the frame still painted ({frame:.3f} coverage) when a mark was drawn "
        "alongside it"
    )


RED = (255, 0, 0)
GREEN = (0, 255, 0)
BLUE = (0, 0, 255)
WHITE = (255, 255, 255)


def _assert_painted(page, box, color: tuple[int, int, int], what: str) -> None:
    actual = average_color(region_image(page, box))
    assert_color_near(actual, color, tolerance=8, what=what)


def _image(color: tuple[int, int, int]) -> bytes:
    """A one-pixel image XObject."""
    return stream_object(
        "/Type /XObject /Subtype /Image /Width 1 /Height 1 "
        "/ColorSpace /DeviceRGB /BitsPerComponent 8",
        bytes(color),
    )


def _resource_widget_pdf(
    appearance: str,
    *,
    rect: tuple[float, float, float, float] = RECT,
    field: str = "/FT /Btn",
    bbox: str = f"/BBox [0 0 {SIDE} {SIDE}]",
    resources: str = "",
    page_resources: str = "",
    objects: list[bytes] | None = None,
) -> bytes:
    """One widget whose appearance has its own resources; `objects` start at 7."""
    return build_pdf(
        [
            "<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [5 0 R] >> >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] "
            f"/Resources << {page_resources} >> /Contents 4 0 R /Annots [5 0 R] >>",
            content_stream(""),
            f"<< /Type /Annot /Subtype /Widget {field} /F 4 "
            f"/Rect [{rect[0]} {rect[1]} {rect[2]} {rect[3]}] "
            "/T (field0) /AP << /N 6 0 R >> >>",
            stream_object(
                f"/Type /XObject /Subtype /Form {bbox} /Resources << {resources} >>",
                appearance.encode("latin-1"),
            ),
            *(objects or []),
        ]
    )


@pytest.mark.parametrize(
    "page_resources",
    ["", "/XObject << /Im0 8 0 R >>"],
    ids=["unknown to the page", "another image on the page"],
)
def test_widget_image_comes_from_its_own_resources(page_resources):
    """An image that the appearance names is painted and listed with the page's images."""
    page = render_page(
        _resource_widget_pdf(
            "q 40 0 0 40 20 20 cm /Im0 Do Q",
            resources="/XObject << /Im0 7 0 R >>",
            page_resources=page_resources,
            objects=[_image(BLUE), _image(RED)],
        )
    )

    _assert_painted(page, (85, 85, 115, 115), BLUE, "the widget's own image")
    (image,) = page.page.images()
    assert (image.x0, image.y0, image.x1, image.y1) == pytest.approx((80, 80, 120, 120))


@pytest.mark.parametrize(
    "field, color",
    [("/FT /Btn /Ff 65536", BLUE), ("/FT /Sig", WHITE)],
    ids=["push button", "signature"],
)
def test_widget_form_is_not_an_image_of_the_page(field, color):
    """The appearance names a form. The page's image with the same name is another object.

    The forms of a signature are its layers. They are left out, see
    `test_signature_widget_local_form_keeps_page_text_unchanged`.
    """
    form = stream_object(
        f"/Type /XObject /Subtype /Form /BBox [0 0 {SIDE} {SIDE}]",
        b"0 0 1 rg 20 20 40 40 re f",
    )
    page = render_page(
        _resource_widget_pdf(
            "/Im0 Do",
            field=field,
            resources="/XObject << /Im0 7 0 R >>",
            page_resources="/XObject << /Im0 8 0 R >>",
            objects=[form, _image(RED)],
        )
    )

    _assert_painted(page, (85, 85, 115, 115), color, "the widget")
    assert len(page.page.images()) == 0


def test_push_button_icon_in_a_nested_form_is_painted():
    """Acrobat puts the icon of a push button into a form inside the appearance."""
    layer = stream_object(
        f"/Type /XObject /Subtype /Form /BBox [0 0 {SIDE} {SIDE}] "
        "/Resources << /XObject << /Im0 8 0 R >> >>",
        b"q 40 0 0 40 20 20 cm /Im0 Do Q",
    )
    page = render_page(
        _resource_widget_pdf(
            "/FRM Do",
            field="/FT /Btn /Ff 65536",
            resources="/XObject << /FRM 7 0 R >>",
            objects=[layer, _image(BLUE)],
        )
    )

    _assert_painted(page, (85, 85, 115, 115), BLUE, "the icon")
    assert len(page.page.images()) == 1


def test_widget_inline_image_is_painted():
    page = render_page(
        _resource_widget_pdf(
            "q 40 0 0 40 20 20 cm BI /W 1 /H 1 /CS /RGB /BPC 8 /F /AHx ID 0000FF> EI Q"
        )
    )

    _assert_painted(page, (85, 85, 115, 115), BLUE, "the inline image")
    assert len(page.page.images()) == 1


def test_widget_image_keeps_its_place_in_the_paint_order():
    """The image covers the red box drawn before it, the green box covers the image."""
    page = render_page(
        _resource_widget_pdf(
            "1 0 0 rg 10 10 60 60 re f\n"
            "q 40 0 0 40 20 20 cm /Im0 Do Q\n"
            "0 1 0 rg 35 35 10 10 re f",
            resources="/XObject << /Im0 7 0 R >>",
            objects=[_image(BLUE)],
        )
    )

    _assert_painted(page, (72, 72, 78, 78), RED, "the box under the image")
    _assert_painted(page, (83, 83, 92, 92), BLUE, "the image")
    _assert_painted(page, (97, 97, 103, 103), GREEN, "the box over the image")


def test_widget_tiling_pattern_fills_its_shape():
    """A pattern is found without a /Shading entry next to it, and tiles over the whole shape."""
    pattern = stream_object(
        "/Type /Pattern /PatternType 1 /PaintType 1 /TilingType 1 "
        "/BBox [0 0 10 10] /XStep 10 /YStep 10 /Resources << >>",
        b"0 0 1 rg 0 0 5 10 re f",
    )
    page = render_page(
        _resource_widget_pdf(
            "/Pattern cs /P0 scn 20 20 40 40 re f",
            resources="/Pattern << /P0 7 0 R >>",
            objects=[pattern],
        )
    )

    # blue stripes of 5 points, 5 points apart
    for left in (80, 90, 100, 110):
        _assert_painted(page, (left + 1, 85, left + 4, 115), BLUE, "a stripe")
        _assert_painted(page, (left + 6, 85, left + 9, 115), WHITE, "a gap")


@pytest.mark.parametrize("field", ["/FT /Btn", "/FT /Tx /V (value)"])
@pytest.mark.parametrize("bbox", ["", f"/BBox [0 0 {SIDE} {SIDE}]"])
@pytest.mark.parametrize("order", [(2, 1, 0, 3), (0, 3, 2, 1), (2, 3, 0, 1)])
def test_widget_rect_corners_may_come_in_any_order(field, bbox, order):
    """/Rect names two opposite corners. Which ones, and in which order, changes nothing."""
    appearance = f"0 G 1 w 0.5 0.5 {SIDE - 1} {SIDE - 1} re S 0 0 1 rg 20 20 40 40 re f"
    rect = tuple(RECT[i] for i in order)
    ordered, swapped = (
        render_results(
            _resource_widget_pdf(appearance, rect=r, field=field, bbox=bbox),
            scale=2.0,
            display_widgets=True,
        )[1]
        for r in (RECT, rect)
    )

    assert coverage_ratio(region_image(ordered, (85, 85, 115, 115))) > 0.9
    assert swapped.get_image().tobytes() == ordered.get_image().tobytes()
