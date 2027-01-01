# SPDX-License-Identifier: MIT

"""Drop disjoint shapes without clipping or reordering visible geometry."""

import time

import pytest

import docling_pdf as dp
from tests.pdf_builder import (
    build_pdf,
    content_stream,
    parse_results,
    simple_page_objects,
    table_boxes,
)

_INSIDE = "100 120 m 140 120 l S"
_ABOVE_CROP = "100 260 m 140 260 l S"
_ABOVE_MEDIA = "100 320 m 140 320 l S"
_FULL_BLEED = "40 30 320 220 re f"
_EDGE_RULE = "50 80 m 50 110 l S"


_EVERYWHERE = dp.Rect(-1000, -1000, 1000, 1000)


def _page(ops: str, boundary_type: dp.PageBoundary, rotate: int = 0) -> dp.Page:
    pdf = build_pdf(
        [
            "<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 300]"
            f" /CropBox [50 40 350 240] /Rotate {rotate} /Contents 4 0 R >>",
            content_stream(ops),
        ]
    )
    return parse_results(pdf, page_boundary=boundary_type)[1].page


def _shape_bounds(
    ops: str, boundary_type: dp.PageBoundary
) -> list[tuple[float, float, float, float]]:
    shapes = _page(ops, boundary_type).shapes()
    return [
        (min(x), min(y), max(x), max(y))
        for x, y in zip(
            (v.tolist() for v in shapes.x()), (v.tolist() for v in shapes.y())
        )
    ]


def test_crop_box_drops_disjoint_shapes_and_preserves_order_and_coordinates():
    # All four corners of the full-bleed rectangle are outside the crop box.
    # The overlap still matters, and even a zero-width rule on the edge stays.
    assert _shape_bounds(
        "\n".join([_ABOVE_CROP, _INSIDE, _ABOVE_MEDIA, _FULL_BLEED, _EDGE_RULE]),
        dp.PageBoundary.crop,
    ) == [(50, 80, 90, 80), (-10, -10, 310, 210), (0, 40, 0, 70)]


def test_media_box_keeps_shapes_outside_only_the_crop_box():
    assert _shape_bounds(
        "\n".join([_ABOVE_MEDIA, _ABOVE_CROP]), dp.PageBoundary.media
    ) == [(100, 260, 140, 260)]


def _boxes(table: dp.BoxTable) -> list[tuple[float, float, float, float]]:
    return [
        tuple(round(v, 6) for v in (b.l, b.b, b.r, b.t)) for b in table_boxes(table)
    ]


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
@pytest.mark.parametrize(
    "ops",
    [
        _ABOVE_CROP,
        _ABOVE_MEDIA,
        "100 260 40 20 re f",
        # two subpaths on opposite sides: their common box covers the page
        "100 10 m 140 10 l 100 260 m 140 260 l S",
        # the control points reach into the page, the curve does not
        "100 280 m 110 220 130 280 140 280 c S",
    ],
)
def test_queries_leave_out_the_shapes_the_table_drops(ops: str, rotate: int) -> None:
    page = _page(ops, dp.PageBoundary.crop, rotate)

    assert len(page.shapes()) == 0
    assert _boxes(page.shape_lines()) == []
    assert _boxes(page.connected_shape_bounds()) == []
    assert not page.intersects(_EVERYWHERE, dp.ContentMask.shapes)


def test_queries_keep_the_part_of_a_path_that_is_on_the_page() -> None:
    page = _page("100 120 m 140 120 l 100 260 m 140 260 l S", dp.PageBoundary.crop)

    assert len(page.shapes()) == 1
    assert _boxes(page.shape_lines()) == [(50, 80, 90, 80)]
    # padded by half the line width
    assert _boxes(page.connected_shape_bounds()) == [(49.5, 79.5, 90.5, 80.5)]
    assert not page.intersects(dp.Rect(0, 100, 300, 1000), dp.ContentMask.shapes)


def test_queries_use_the_boundary_of_the_config() -> None:
    page = _page("\n".join([_ABOVE_MEDIA, _ABOVE_CROP]), dp.PageBoundary.media)

    assert len(page.shapes()) == 1
    assert _boxes(page.shape_lines()) == [(100, 260, 140, 260)]
    assert len(_boxes(page.connected_shape_bounds())) == 1


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
def test_rules_on_the_edge_stay_on_a_rotated_page(rotate: int) -> None:
    edges = "50 40 m 50 240 l 350 40 m 350 240 l 50 40 m 350 40 l 50 240 m 350 240 l S"
    page = _page(edges, dp.PageBoundary.crop, rotate)

    assert len(page.shapes()) == 4
    assert len(_boxes(page.shape_lines())) == 4
    assert page.intersects(_EVERYWHERE, dp.ContentMask.shapes)


def test_repeated_queries_give_the_result_of_their_own_arguments() -> None:
    squares = "10 10 10 10 re f 25 10 10 10 re f 100 10 10 10 re f 5 80 m 50 80 l S"
    page = parse_results(build_pdf(simple_page_objects(squares)))[1].page

    for _ in range(2):
        assert len(_boxes(page.connected_shape_bounds())) == 4
        assert len(_boxes(page.connected_shape_bounds(tolerance=5))) == 3
        assert len(_boxes(page.shape_lines(horizontal=True, vertical=False))) == 1
        assert _boxes(page.shape_lines(horizontal=False, vertical=True)) == []


def test_connected_bounds_follow_a_chain_against_the_paint_order() -> None:
    # each square touches the next one only, and the last one is painted first
    chain = [f"{10 * i} {10 * i} 10 10 re f" for i in reversed(range(15))]
    apart = "180 5 5 5 re f"
    pdf = build_pdf(simple_page_objects("\n".join([apart, *chain])))
    page = parse_results(pdf)[1].page

    assert _boxes(page.connected_shape_bounds()) == [
        (180, 5, 185, 10),
        (0, 0, 150, 150),
    ]


def test_connected_bounds_scale_with_the_number_of_shapes() -> None:
    def seconds(side: int) -> float:
        """The best of three first calls on a page with side * side dots."""
        dots = "\n".join(
            f"{2 * i} {2 * j} 1 1 re f" for j in range(side) for i in range(side)
        )
        pdf = build_pdf(
            simple_page_objects(dots, media_box=f"[0 0 {2 * side} {2 * side}]")
        )
        times = []
        for _ in range(3):
            page = parse_results(pdf)[1].page
            start = time.perf_counter()
            assert len(page.connected_shape_bounds()) == side * side
            times.append(time.perf_counter() - start)
        return min(times)

    # 16 times the shapes: about 20 times the time, 256 times with a quadratic merge
    assert seconds(200) < 80 * seconds(50)
