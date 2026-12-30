from importlib.util import find_spec
from unittest import skipUnless

import html5lib
from django import forms
from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import include, path
from django.utils.html import format_html

from material.forms import FieldSet, Form, FormLayout, FormSetField, Layout, Row


class DocumentInput(forms.TextInput):
    """A widget that returns its own controls without calling the renderer."""

    def render(self, name, value, attrs=None, renderer=None):
        return format_html(
            '<input type="hidden" name="{}" value="{}"><button type="button">Pick</button>',
            name,
            value or "",
        )


class ReferenceInput(forms.TextInput):
    template_name = "tests/reference_input.html"


class RequestForm(forms.Form):
    reference = forms.CharField(widget=ReferenceInput, help_text="Order number")
    document = forms.CharField(widget=DocumentInput, required=False)
    notes = forms.CharField(required=False)


@skipUnless("taggit" in settings.INSTALLED_APPS, "Run with uv run --with django-taggit")
class TagWidgetTests(TestCase):
    def test_tag_queryset_round_trips_through_the_material_textfield(self):
        from taggit.forms import TagField
        from taggit.models import Tag

        class ArticleForm(forms.Form):
            tags = TagField()

        names = ["New York", "notes, maps", "travel"]
        for name in names:
            Tag.objects.create(name=name)
        form = ArticleForm(initial={"tags": Tag.objects.all()})
        html = FormLayout().render_field(form["tags"])
        root = html5lib.parseFragment(html, namespaceHTMLElements=False)
        value = root.find(".//material-textfield[@name='tags']").get("value")
        self.assertEqual(value, '"New York", "notes, maps", travel')
        bound = ArticleForm({"tags": value})
        self.assertTrue(bound.is_valid(), bound.errors)
        self.assertCountEqual(bound.cleaned_data["tags"], names)


class CustomWidgetTests(SimpleTestCase):
    def test_html_and_template_widgets_keep_their_place_and_escape_data(self):
        value = '"><b>{draft}</b> & <mf-value></mf-value>'
        form = RequestForm(
            prefix="row-2", initial={"document": value, "reference": value}
        )
        layout = Layout(Row("document", "reference"), "notes")
        html = layout.render(form)
        root = html5lib.parseFragment(html, namespaceHTMLElements=False)
        self.assertEqual(
            [el.get("name") for el in root.findall(".//*[@name]")],
            ["row-2-document", "row-2-reference", "row-2-notes"],
        )
        self.assertEqual(root.findtext(".//button"), "Pick")
        self.assertEqual(root.findtext(".//output"), value)
        self.assertEqual(root.find(".//input").get("value"), value)
        self.assertIsNone(root.find(".//b"))
        self.assertIsNotNone(root.find(".//material-textfield[@name='row-2-notes']"))

    def test_standalone_field_has_a_label_help_and_validation(self):
        form = RequestForm(prefix="r")
        field = form["reference"]
        html = FormLayout().render_field(field)
        root = html5lib.parseFragment(html, namespaceHTMLElements=False)
        self.assertEqual(
            root.findtext(".//label[@for='id_r-reference']"), "Reference *"
        )
        control = root.find(".//input")
        self.assertIn("required", control.attrib)
        self.assertEqual(control.get("id"), field.auto_id)
        self.assertEqual(len(root.findall(".//*[@id='id_r-reference']")), 1)
        description = control.get("aria-describedby")
        self.assertEqual(root.findtext(f".//*[@id='{description}']"), "Order number")

        form = RequestForm({}, prefix="r")
        html = Layout(FieldSet("Order", "reference", collapsed=True)).render(form)
        root = html5lib.parseFragment(html, namespaceHTMLElements=False)
        self.assertIn("open", root.find(".//details").attrib)
        self.assertEqual(root.find(".//input").get("aria-invalid"), "true")
        self.assertEqual(
            root.findtext(".//*[@role='alert']"), "This field is required."
        )

    def test_formset_renders_both_rows_and_the_empty_template(self):
        class Batch(Form):
            orders = FormSetField(forms.formset_factory(RequestForm, extra=2))

        html = FormLayout().render(Batch())
        for index in ("0", "1", "__prefix__"):
            for field in ("document", "reference"):
                self.assertEqual(
                    html.count(f'name="formset-orders-{index}-{field}"'), 1
                )
        self.assertEqual(html.count(">Pick</button>"), 3)

    def test_custom_id_and_disabled_state_reach_the_widget_and_its_label(self):
        field = RequestForm()["reference"]
        field.field.widget.attrs["id"] = "order-number"
        field.field.disabled = True
        html = FormLayout().render_field(field)
        root = html5lib.parseFragment(html, namespaceHTMLElements=False)
        self.assertIn("disabled", root.find(".//fieldset").attrib)
        self.assertEqual(root.find(".//label").get("for"), "order-number")
        control = root.find(".//input")
        self.assertEqual(control.get("id"), "order-number")
        self.assertEqual(control.get("aria-describedby"), "order-number_text")

    def test_multiwidget_reuses_the_formatted_context_and_keeps_regular_parts(self):
        class Code(ReferenceInput):
            def format_value(self, value):
                return f"#{value}"

        class PlainInput(forms.TextInput):
            pass

        form = forms.Form(initial={"order": ["42", "draft"]})
        widget = forms.MultiWidget({"code": Code, "status": PlainInput})
        form.fields["order"] = forms.CharField(widget=widget)
        html = FormLayout().render(form)
        root = html5lib.parseFragment(html, namespaceHTMLElements=False)
        self.assertEqual(root.findtext(".//output"), "#42")
        self.assertEqual(root.find(".//input").get("name"), "order_code")
        self.assertEqual(root.find(".//material-textfield").get("name"), "order_status")

    def test_plain_strings_from_a_render_method_are_escaped(self):
        class Echo(forms.TextInput):
            def render(self, name, value, attrs=None, renderer=None):
                return value

        form = forms.Form(initial={"echo": "<b>{}</b>"})
        form.fields["echo"] = forms.CharField(widget=Echo)
        self.assertIn("&lt;b&gt;{}&lt;/b&gt;", FormLayout().render(form))

    def test_explicit_renderer_wins_and_settings_changes_are_reversible(self):
        key = f"{__name__}.ReferenceInput"
        config = {"WIDGET_RENDERERS": {key: "material.forms.renderers.InputRenderer"}}
        field = RequestForm()["reference"]
        self.assertIn("<output>", FormLayout().render_field(field))
        with override_settings(MATERIAL=config):
            self.assertIn("<material-textfield", FormLayout().render_field(field))
        self.assertIn("<output>", FormLayout().render_field(field))

    @skipUnless(find_spec("s3direct"), "Run with uv run --with django-s3direct")
    def test_s3direct_model_field_keeps_its_upload_controls_and_media(self):
        from s3direct.fields import S3DirectField

        class URLs:
            urlpatterns = [path("uploads/", include("s3direct.urls"))]

        class Upload(forms.Form):
            document = S3DirectField(dest="reports").formfield()

        with override_settings(
            ROOT_URLCONF=URLs, INSTALLED_APPS=[*settings.INSTALLED_APPS, "s3direct"]
        ):
            form = Upload(
                prefix="order", initial={"document": "https://example.org/sales.csv"}
            )
            html = FormLayout().render(form)
            self.assertIn('class="s3direct"', html)
            self.assertIn('data-policy-url="/uploads/get_upload_params/"', html)
            self.assertIn('name="order-document"', html)
            self.assertIn('value="reports"', html)
            self.assertIn(">sales.csv</a>", html)
            self.assertNotIn("<material-textfield", html)
            self.assertIn("s3direct/dist/index.js", str(form.media))
