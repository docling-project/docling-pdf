"""Round-trip and rendering checks for form values and appearances."""

from io import BytesIO

import pypdf
import pytest
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    RectangleObject,
)

import docling_pdf as dp
from docling_pdf import PdfEditor
from tests import editor_reads as er
from tests.pdf_builder import build_pdf, stream_object
from tests.test_unit_pdf_editor import BLUE, FORM, THREE, color_at, rendered
from tests.test_unit_pdf_editor_safety import nested_form_pdf


def read(editor):
    return pypdf.PdfReader(BytesIO(editor.to_bytes()))


def acroform(pdf):
    return pdf.trailer["/Root"]["/AcroForm"]


def first_field(pdf):
    return acroform(pdf)["/Fields"][0].get_object()


def shared_checkbox(second_state):
    return build_pdf(
        [
            "<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [5 0 R] >> >>",
            "<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 /MediaBox [0 0 200 200] >>",
            "<< /Type /Page /Parent 2 0 R /Annots [6 0 R] >>",
            "<< /Type /Page /Parent 2 0 R /Annots [7 0 R] >>",
            "<< /FT /Btn /T (shared) /V /Off /Kids [6 0 R 7 0 R] >>",
            "<< /Subtype /Widget /Parent 5 0 R /P 3 0 R /Rect [20 30 40 50] "
            "/AS /Off /AP << /N << /Yes 8 0 R /Off 9 0 R >> >> >>",
            "<< /Subtype /Widget /Parent 5 0 R /P 4 0 R /Rect [20 30 40 50] "
            f"/AS /Off /AP << /N << /{second_state} 8 0 R /Off 9 0 R >> >> >>",
            stream_object(
                "/Type /XObject /Subtype /Form /BBox [0 0 20 20]", b"0 g 0 0 20 20 re f"
            ),
            stream_object("/Type /XObject /Subtype /Form /BBox [0 0 20 20]", b""),
        ]
    )


def test_form_presence_and_widget_bboxes():
    with PdfEditor(source=shared_checkbox("Yes")) as editor:
        er.add_blank_page(editor, 200, 200)
        assert editor.has_form()
        assert not editor.has_xfa()
        assert editor.has_form_on_page(page_no=1)
        assert editor.has_form_on_page(page_no=2)
        assert not editor.has_form_on_page(page_no=3)
        with pytest.raises(dp.InvalidArgumentError, match="page_no 0 out of range"):
            editor.has_form_on_page(page_no=0)

        editor.add_radio_group(
            page_no=3,
            name="plan",
            buttons={"basic": (20, 30, 40, 50), "premium": (60, 30, 80, 50)},
            selected="basic",
        )
        assert editor.has_form_on_page(page_no=3)
        fields = er.fields(editor)
        assert fields["shared"]["pages"] == [1, 2]
        assert fields["shared"]["rects"] == [[20, 30, 40, 50]] * 2
        assert fields["plan"]["pages"] == [3]
        assert fields["plan"]["rects"] == [[20, 30, 40, 50], [60, 30, 80, 50]]


@pytest.mark.parametrize("second_state", ["Yes", "YesLocal"])
def test_shared_checkbox_updates_all_widgets(second_state):
    pdfium = pytest.importorskip("pypdfium2")
    with PdfEditor(source=shared_checkbox(second_state)) as editor:
        assert editor.update_form_field_values(fields={"shared": True}) == 1
        data = bytes(editor.to_bytes())
        pdf = pypdf.PdfReader(BytesIO(data))
        field = first_field(pdf)
        assert field["/V"] == "/Yes"
        assert [widget.get_object()["/AS"] for widget in field["/Kids"]] == [
            "/Yes",
            "/" + second_state,
        ]
        with pdfium.PdfDocument(data) as document:
            document.init_forms()
            for page in document:
                image = page.render(scale=1).to_pil().convert("RGB")
                assert color_at(image, 30, 40) == (0, 0, 0)

        assert editor.update_form_field_values(fields={"shared": False}) == 1
        field = first_field(read(editor))
        assert field["/V"] == "/Off"
        assert all(widget.get_object()["/AS"] == "/Off" for widget in field["/Kids"])


def choice_form(flags, value, indices):
    return build_pdf(
        [
            "<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [4 0 R] >> >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 /MediaBox [0 0 200 200] >>",
            "<< /Type /Page /Parent 2 0 R /Annots [4 0 R] >>",
            "<< /Type /Annot /Subtype /Widget /FT /Ch /T (choice) /P 3 0 R "
            f"/Ff {flags} /V {value} /I {indices} /DV [(a) (c)] "
            "/Opt [[(a) (Alpha)] [(b) (Beta)] [(c) (Gamma)]] /Rect [20 60 180 100] >>",
        ]
    )


def test_list_selection_indices_follow_replacement_options():
    with PdfEditor(source=choice_form(0, "(a)", "[0]")) as editor:
        original = bytes(editor.to_bytes())
        with pytest.raises(dp.Error, match="not one of the options"):
            editor.update_form_field_values(fields={"choice": "Beta"})
        assert bytes(editor.to_bytes()) == original

        editor.update_form_field_values(fields={"choice": "b"})
        assert first_field(read(editor))["/I"] == [1]
        assert er.fields(editor)["choice"]["value"] == "b"

        editor.update_form_field(name="choice", options=["b", "a"])
        assert first_field(read(editor))["/I"] == [0]
        editor.update_form_field(name="choice", options=["c"])
        field = first_field(read(editor))
        assert "/V" not in field
        assert "/I" not in field


def test_combo_uses_export_value_and_displays_label():
    with PdfEditor(source=choice_form(1 << 17, "(a)", "[0]")) as editor:
        with pytest.raises(dp.Error, match="not one of the options"):
            editor.update_form_field_values(fields={"choice": "unlisted"})
        editor.update_form_field_values(fields={"choice": "b"})
        field = first_field(read(editor))
        assert field["/V"] == "b"
        assert "/I" not in field
        editor.update_form_field_values(fields={}, flatten=True)
        assert "Beta" in er.text(editor, 1)


def test_multi_select_values_survive_read_and_rejected_writes():
    with PdfEditor(source=choice_form(1 << 21, "[(a) (c)]", "[0 2]")) as editor:
        field = er.fields(editor)["choice"]
        assert field["value"] == field["default_value"] == ["a", "c"]
        before = bytes(editor.to_bytes())
        with pytest.raises(dp.UnsupportedError, match="multi-select"):
            editor.update_form_field_values(fields={"choice": "b"})
        with pytest.raises(dp.UnsupportedError, match="multi-select"):
            editor.update_form_field(name="choice", options=["a", "b"], read_only=True)
        assert bytes(editor.to_bytes()) == before
        assert first_field(read(editor))["/I"] == [0, 2]


def test_unencodable_value_is_kept_for_viewer_regeneration():
    with PdfEditor(source=FORM) as editor:
        editor.update_form_field_values(fields={"name": "李", "agree": True})
        pdf = read(editor)
        assert first_field(pdf)["/V"] == "李"
        assert "/AP" not in first_field(pdf)
        assert acroform(pdf)["/NeedAppearances"]
        assert pdf.pages[0]["/Annots"][1].get_object()["/AS"] == "/Yes"
        before = bytes(editor.to_bytes())
        with pytest.raises(dp.UnsupportedError, match="usable appearance"):
            editor.update_form_field_values(fields={"agree": False}, flatten=True)
        assert bytes(editor.to_bytes()) == before
        assert er.fields(editor)["agree"]["value"] == "/Yes"


def test_authored_unicode_field_is_left_for_viewer_regeneration():
    with PdfEditor(source=THREE) as editor:
        editor.add_text_field(
            page_no=1, name="name", value="李", rect=(20, 20, 120, 40)
        )
        pdf = read(editor)
        assert first_field(pdf)["/V"] == "李"
        assert acroform(pdf)["/NeedAppearances"]
        assert b"(?)" not in first_field(pdf)["/AP"]["/N"].get_data()


def form_with_square():
    writer = pypdf.PdfWriter(clone_from=BytesIO(FORM))
    writer.add_blank_page(width=200, height=200)
    appearance = DecodedStreamObject()
    appearance.set_data(b"0 0 1 rg 0 0 30 30 re f")
    appearance.update(
        {
            NameObject("/Type"): NameObject("/XObject"),
            NameObject("/Subtype"): NameObject("/Form"),
            NameObject("/BBox"): RectangleObject((0, 0, 30, 30)),
        }
    )
    writer.add_annotation(
        1,
        DictionaryObject(
            {
                NameObject("/Subtype"): NameObject("/Square"),
                NameObject("/Rect"): RectangleObject((20, 20, 50, 50)),
                NameObject("/AP"): DictionaryObject(
                    {NameObject("/N"): writer._add_object(appearance)}
                ),
            }
        ),
    )
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_form_flatten_generates_missing_prefilled_appearance_and_retains_square():
    with PdfEditor(source=form_with_square()) as editor:
        assert "/AP" not in first_field(read(editor))
        assert "/NeedAppearances" not in acroform(read(editor))
        assert editor.update_form_field_values(fields={}, flatten=True) == 0
        pdf = read(editor)
        assert "/AcroForm" not in pdf.trailer["/Root"]
        assert "/Annots" not in pdf.pages[0]
        assert "Ada" in pdf.pages[0].extract_text()
        (square,) = pdf.pages[1]["/Annots"]
        assert square.get_object()["/Subtype"] == "/Square"
        assert color_at(rendered(editor.to_bytes(), 1), 30, 30) == BLUE

        editor.flatten_annotations()
        assert "/Annots" not in read(editor).pages[1]
        assert color_at(rendered(editor.to_bytes(), 1), 30, 30) == BLUE


def test_form_flatten_preserves_nested_shared_widget_appearances():
    with PdfEditor(source=nested_form_pdf()) as editor:
        editor.update_form_field_values(fields={}, flatten=True)
        pdf = read(editor)
        assert "/AcroForm" not in pdf.trailer["/Root"]
        for page_index, page in enumerate(pdf.pages):
            assert "/Annots" not in page
            assert color_at(rendered(editor.to_bytes(), page_index), 40, 40) == BLUE


@pytest.mark.parametrize("unsupported", ["xfa", "empty-rect"])
def test_form_flatten_failure_leaves_values_and_widgets_intact(unsupported):
    writer = pypdf.PdfWriter(clone_from=BytesIO(FORM))
    if unsupported == "xfa":
        template = DecodedStreamObject()
        template.set_data(b"<template/>")
        writer.root_object["/AcroForm"][NameObject("/XFA")] = writer._add_object(
            template
        )
    else:
        annotations = writer.pages[0]["/Annots"]
        widget = annotations[0].get_object()
        widget[NameObject("/Rect")] = RectangleObject((0, 0, 0, 0))
        appearance = annotations[1].get_object()["/AP"]["/N"]["/Yes"]
        appearance.pop("/Subtype")
        # Prepare a paintable widget before reaching the unusable one.
        annotations[0], annotations[1] = annotations[1], annotations[0]
    output = BytesIO()
    writer.write(output)

    with PdfEditor(source=output.getvalue()) as editor:
        assert editor.has_xfa() == (unsupported == "xfa")
        before = bytes(editor.to_bytes())
        with pytest.raises(dp.UnsupportedError, match=r"XFA|usable appearance"):
            editor.update_form_field_values(fields={"agree": True}, flatten=True)
        assert bytes(editor.to_bytes()) == before
        assert er.fields(editor)["agree"]["value"] == "/Off"
        assert len(read(editor).pages[0]["/Annots"]) == 2
        if unsupported == "empty-rect":
            # Force a fresh write so a cached snapshot cannot hide a live edit.
            editor.add_metadata(infos={"Subject": "After rejected flatten"})
            checkbox = read(editor).pages[0]["/Annots"][0].get_object()
            assert "/Subtype" not in checkbox["/AP"]["/N"]["/Yes"]


def copied_form():
    """Every field twice: one copy is below /Fields, the other is on page 2."""
    text = "<< /Type /Annot /Subtype /Widget /FT /Tx"
    box = "/AS /Off /AP << /N << /Yes 17 0 R /Off 18 0 R >> >>"
    agree = f"<< /Type /Annot /Subtype /Widget /FT /Btn /T (agree) /V /Off {box}"
    name = f"{text} /T (name) /V (old) /DA (/Helv 10 Tf 0 g) /Rect [20 150 120 170] >>"
    city = f"{text} /T (city) /Parent 7 0 R /Rect [20 120 120 140] >>"
    soup = "<< /Type /Annot /Subtype /Widget /Parent 14 0 R /Rect [20 60 40 80] "
    soup += "/AS /Off /AP << /N << /soup 17 0 R /Off 18 0 R >> >> >>"
    fish = "<< /Type /Annot /Subtype /Widget /Parent 14 0 R /Rect [60 60 80 80] "
    fish += "/AS /Off /AP << /N << /fish 17 0 R /Off 18 0 R >> >> >>"
    return build_pdf(
        [
            "<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields "
            "[11 0 R 7 0 R 13 0 R 14 0 R] /DR << /Font << /Helv 19 0 R >> >> >> >>",
            "<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 /MediaBox [0 0 200 200] >>",
            "<< /Type /Page /Parent 2 0 R >>",
            "<< /Type /Page /Parent 2 0 R /Annots [5 0 R 6 0 R 8 0 R 9 0 R 10 0 R] >>",
            name,
            city,
            "<< /T (group) /Kids [12 0 R] >>",
            f"{agree} /Rect [20 90 40 110] >>",
            soup,
            fish,
            name,
            city,
            f"{agree} /Rect [20 90 40 110] >>",
            "<< /FT /Btn /Ff 32768 /T (meal) /V /Off /Kids [15 0 R 16 0 R] >>",
            soup,
            fish,
            stream_object(
                "/Type /XObject /Subtype /Form /BBox [0 0 20 20]", b"0 g 0 0 20 20 re f"
            ),
            stream_object("/Type /XObject /Subtype /Form /BBox [0 0 20 20]", b""),
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        ]
    )


def page_widgets(pdf):
    """The widgets on page 2 by field name; the radio buttons have no name."""
    return {
        widget.get("/T"): widget
        for widget in (item.get_object() for item in pdf.pages[1]["/Annots"])
    }


def test_copies_of_a_field_are_read_as_one_field_with_its_page():
    with PdfEditor(source=copied_form()) as editor:
        fields = er.fields(editor)
        assert {name: field["pages"] for name, field in fields.items()} == {
            "agree": [2],
            "group.city": [2],
            "meal": [2],
            "name": [2],
        }
        assert fields["name"]["rects"] == [[20, 150, 120, 170]]
        assert fields["meal"]["rects"] == [[20, 60, 40, 80], [60, 60, 80, 80]]
        assert fields["meal"]["states"] == ["/fish", "/soup"]
        assert not editor.has_form_on_page(page_no=1)
        assert editor.has_form_on_page(page_no=2)
        shown = editor.get_pages_showing_field(name="group.city")
        assert [page.page_no for page in shown] == [2]


def test_a_value_reaches_every_copy_of_a_field():
    values = {"name": "Ada", "agree": True, "city": "Bern", "meal": "fish"}
    with PdfEditor(source=copied_form()) as editor:
        assert editor.update_form_field_values(fields=values) == 4
        fields = er.fields(editor)
        assert {name: field["value"] for name, field in fields.items()} == {
            "agree": "/Yes",
            "group.city": "Bern",
            "meal": "/fish",
            "name": "Ada",
        }
        pdf = read(editor)
        name, group, agree, meal = (f.get_object() for f in acroform(pdf)["/Fields"])
        shown = page_widgets(pdf)
        assert name["/V"] == shown["name"]["/V"] == "Ada"
        assert b"Ada" in shown["name"]["/AP"]["/N"].get_data()
        assert group["/Kids"][0]["/V"] == shown["city"]["/V"] == "Bern"
        assert agree["/AS"] == shown["agree"]["/AS"] == "/Yes"
        buttons = [w.get_object()["/AS"] for w in pdf.pages[1]["/Annots"][3:]]
        assert buttons == [w.get_object()["/AS"] for w in meal["/Kids"]]
        assert buttons == ["/Off", "/fish"]


def test_flattening_paints_the_new_value_of_a_copied_field():
    with PdfEditor(source=copied_form()) as editor:
        editor.update_form_field_values(
            fields={"name": "Ada", "group.city": "Bern"}, flatten=True
        )
        assert not editor.has_form()
        text = er.text(editor, 2)
        assert "Ada" in text
        assert "Bern" in text
        assert "old" not in text


def test_an_update_changes_every_copy_of_a_field():
    with PdfEditor(source=copied_form()) as editor:
        editor.update_form_field(
            name="name",
            new_name="full_name",
            rect=(30, 150, 130, 170),
            read_only=True,
            tooltip="Your name",
        )
        fields = er.fields(editor)
        assert sorted(fields) == ["agree", "full_name", "group.city", "meal"]
        assert fields["full_name"]["rects"] == [[30, 150, 130, 170]]
        assert fields["full_name"]["read_only"]
        pdf = read(editor)
        for copy in (first_field(pdf), page_widgets(pdf)["full_name"]):
            assert copy["/T"] == "full_name"
            assert copy["/TU"] == "Your name"
            assert copy["/Ff"] == 1
            assert copy["/Rect"] == [30, 150, 130, 170]


@pytest.mark.parametrize("name", ["name", "group.city", "agree", "meal"])
def test_removing_a_field_removes_every_copy(name):
    with PdfEditor(source=copied_form()) as editor:
        editor.remove_form_field(name=name)
        left = {"name", "group.city", "agree", "meal"} - {name}
        assert set(er.fields(editor)) == left
        annotations = read(editor).pages[1]["/Annots"]
        assert len(annotations) == (3 if name == "meal" else 4)


@pytest.mark.parametrize("whole_page", [False, True])
def test_removing_the_shown_widgets_removes_their_hidden_copies(whole_page):
    with PdfEditor(source=copied_form()) as editor:
        if whole_page:
            editor.remove_page(page_no=2)
        else:
            assert editor.remove_annotations(subtypes="/Widget") == 5
        assert er.fields(editor) == {}
        assert not acroform(read(editor))["/Fields"]
