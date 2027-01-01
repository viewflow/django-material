import re
from datetime import date
from decimal import Decimal
from importlib.util import find_spec
from unittest import skipUnless

import html5lib
from django import forms
from django.contrib.auth.models import Group
from django.db import models
from django.http import QueryDict
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone, translation
from django.utils.safestring import mark_safe

from demo.crud.atlas.models import Ocean
from material.forms import (
    FieldSet,
    Form,
    FormField,
    FormSetField,
    InlineCalendar,
    Layout,
    RichTextWidget,
    Row,
    SlugInput,
    Span,
    Tabs,
    TabularFormSet,
)
from material.forms.renderers import AUTO, FormLayout, WidgetRenderer, _children_sizes

USERNAME_ERROR = (
    '<material-textfield required="required" id="id_username" name="username"'
    ' label="Username" type="text" error="error"'
    ' error-text="This field is required."></material-textfield>'
)


@override_settings(USE_TZ=True)
class PickerTimeZoneTests(SimpleTestCase):
    class Booking(forms.Form):
        starts = forms.DateTimeField(
            widget=forms.DateTimeInput(format="%d.%m.%Y %H:%M"),
            help_text="Arrival",
        )
        ends = forms.SplitDateTimeField()
        reminder = forms.TimeField()
        day = forms.DateField(widget=InlineCalendar)

    def render(self, data=None):
        form = self.Booking(data=data, prefix="row-3")
        return html5lib.parseFragment(
            FormLayout().render(form), namespaceHTMLElements=False
        )

    def test_active_zone_and_prefixed_split_fields(self):
        with timezone.override("Pacific/Auckland"):
            tree = self.render()
        for tag in ("datetime-field", "date-field", "time-field", "calendar"):
            self.assertEqual(
                tree.find(f".//material-{tag}").get("time-zone"), "Pacific/Auckland"
            )
        self.assertEqual(
            [
                (el.get("name"), el.get("data-time-zone"))
                for el in tree.findall(".//*[@data-time-zone]")
            ],
            [
                ("row-3-starts", "Pacific/Auckland"),
                ("row-3-ends_1", "Pacific/Auckland"),
            ],
        )
        start = tree.find(".//material-datetime-field")
        self.assertEqual(start.get("format"), "%d.%m.%Y %H:%M")
        self.assertEqual(start.get("help-text"), "Arrival")

    def test_unparseable_and_precise_values_keep_the_hint_and_original_text(self):
        with timezone.override(timezone.get_fixed_timezone(345)):
            tree = self.render({"row-3-starts": "tomorrow", "row-3-ends_1": "10:30:15"})
        start, end = tree.findall(".//material-textfield[@data-time-zone]")
        self.assertEqual(start.get("value"), "tomorrow")
        self.assertEqual(end.get("value"), "10:30:15")
        self.assertEqual(end.get("data-time-zone"), "+05:45")
        self.assertEqual(tree.find(".//material-calendar").get("time-zone"), "+05:45")

    @override_settings(USE_TZ=False)
    def test_naive_forms_use_the_browser_clock_without_a_hint(self):
        tree = self.render()
        self.assertEqual(tree.findall(".//*[@data-time-zone]"), [])
        self.assertEqual(
            [el.get("time-zone") for el in tree.findall(".//*[@time-zone]")],
            ["local"] * 5,
        )


class HelpLinkTests(SimpleTestCase):
    class Agreement(forms.Form):
        agree = forms.BooleanField(
            help_text='Read <a href="/old/">the terms</a>.',
            widget=forms.CheckboxInput(
                attrs={"help-link": "/terms/?a=1&b=2#fees", "help-link-label": "Terms"}
            ),
        )

    def test_only_the_configured_link_is_markup(self):
        form = self.Agreement()
        label = mark_safe('<img src=x onerror="alert(1)"> & fees')
        form.fields["agree"].widget.attrs["help-link-label"] = label
        tree = html5lib.parseFragment(
            FormLayout().render(form), namespaceHTMLElements=False
        )
        checkbox = tree.find(".//material-checkbox")
        self.assertEqual(checkbox.get("help-text"), "Read the terms.")
        self.assertNotIn("help-link", checkbox.attrib)
        self.assertNotIn("help-link-label", checkbox.attrib)
        (link,) = tree.findall(".//a")
        self.assertEqual(link.get("slot"), "help-link")
        self.assertEqual(link.get("href"), "/terms/?a=1&b=2#fees")
        self.assertEqual(link.get("target"), "_blank")
        self.assertIn("noopener", link.get("rel").split())
        self.assertEqual(link.text, label)
        self.assertEqual(len(link), 0)

    def test_missing_or_invalid_settings_leave_the_plain_hint(self):
        for url in (
            None,
            "",
            "terms/",
            "//example.org",
            "///example.org",
            "/\\example.org",
            "/terms\nnext",
            "/a b",
            "/%zz",
            '/" onclick="alert(1)',
            "javascript:alert(1)",
            "data:text/html,test",
            "http://example.org",
            "https:///terms",
            "https://user@example.org/",
            "https://example.org:99999/",
            "https://[invalid",
            "https://example.org\\@evil.org/",
        ):
            with self.subTest(url=url):
                form = self.Agreement()
                form.fields["agree"].widget.attrs["help-link"] = url
                (checkbox,) = FormLayout().render_form(form)
                self.assertEqual(checkbox.get("help-text"), "Read the terms.")
                self.assertIsNone(checkbox.find("a"))
        form = self.Agreement()
        form.fields["agree"].widget.attrs["help-link-label"] = "  "
        self.assertNotIn("help-link", FormLayout().render(form))

    def test_translated_link_once_per_date_even_with_errors(self):
        class Trip(forms.Form):
            start = forms.DateField(widget=forms.SelectDateWidget, help_text="Date")
            end = forms.SplitDateTimeField(help_text="Date and time")

        form = Trip(data={}, prefix="trip")
        label = translation.gettext_lazy("January")
        url = "https://example.org/calendar#january"
        for field in form.fields.values():
            field.widget.attrs.update({"help-link": url, "help-link-label": label})
        with translation.override("fr"):
            group, split = FormLayout().render_form(form)
            for field in (group, split):
                (link,) = field.findall(".//a")
                self.assertEqual(link.get("href"), url)
                self.assertEqual(link.text, translation.gettext("January"))
        error, hint = group.findall("p")
        self.assertEqual(
            group.get("aria-describedby").split(), [error.get("id"), hint.get("id")]
        )
        self.assertEqual(error.get("role"), "alert")
        self.assertIsNotNone(hint.find("a"))
        self.assertIsNotNone(split.find(".//material-date-field/a"))


class CheckboxSelectMultipleTests(SimpleTestCase):
    class Palette(forms.Form):
        colors = forms.MultipleChoiceField(
            choices=[
                ("white", "White"),
                ("Warm", [("red", "Red"), ("orange", "Orange")]),
                ("gray", "Gray"),
                ("Cool", [("blue", "Blue")]),
            ],
            initial=["red", "gray"],
            widget=forms.CheckboxSelectMultiple,
            help_text="Choose a color",
        )

    def test_mixed_choices_keep_their_groups_and_order(self):
        (field,) = FormLayout().render_form(self.Palette())
        self.assertEqual(field.findtext("legend"), "Colors *")
        self.assertEqual(
            [group.findtext("legend") for group in field.findall("fieldset")],
            ["Warm", "Cool"],
        )
        self.assertEqual(
            [box.get("value") for box in field.findall("material-checkbox")],
            ["white", "gray"],
        )
        boxes = field.findall(".//material-checkbox")
        self.assertEqual(
            [box.get("value") for box in boxes],
            ["white", "red", "orange", "gray", "blue"],
        )
        self.assertEqual({box.get("name") for box in boxes}, {"colors"})
        self.assertEqual(
            [box.get("value") for box in boxes if box.get("checked")], ["red", "gray"]
        )
        self.assertEqual(field.findtext("p"), "Choose a color")

    def test_table_headings_replace_only_the_field_label(self):
        class Project(Form):
            palettes = FormSetField(forms.formset_factory(self.Palette, extra=2))

        root = Layout(TabularFormSet("palettes")).render_form(Project())
        table = root.find(".//table")
        self.assertEqual([th.text for th in table.iter("th")], ["Colors"])
        self.assertIsNone(table.find(".//material-icon-button"))
        groups = table.findall("tbody/tr/td/fieldset")
        self.assertEqual(
            [g.get("aria-label") for g in groups], ["Colors 1", "Colors 2"]
        )
        self.assertIsNone(groups[0].find("legend"))
        self.assertEqual(groups[0].findtext("fieldset/legend"), "Warm")
        self.assertEqual(groups[0].find("material-checkbox").get("label"), "White")

    def test_columns_keep_groups_and_disabled_options(self):
        class PaletteWidget(forms.CheckboxSelectMultiple):
            def create_option(self, *args, **kwargs):
                option = super().create_option(*args, **kwargs)
                if option["value"] == "orange":
                    option["attrs"]["disabled"] = True
                return option

        form = self.Palette()
        colors = form.fields["colors"]
        colors.widget = PaletteWidget(attrs={"columns": 2}, choices=colors.choices)
        (field,) = FormLayout().render_form(form)
        warm, cool = field.findall("div/fieldset")
        self.assertEqual(
            [warm.findtext("legend"), cool.findtext("legend")], ["Warm", "Cool"]
        )
        red, orange = warm.findall("div/material-checkbox")
        self.assertEqual(red.get("value"), "red")
        self.assertIn("checked", red.attrib)
        self.assertNotIn("disabled", red.attrib)
        self.assertIn("disabled", orange.attrib)
        self.assertIsNone(field.find(".//*[@columns]"))
        self.assertEqual(field.findtext("p"), "Choose a color")

    def test_bound_choices_and_error_stay_on_one_field(self):
        form = self.Palette({"colors": ["orange", "blue", "unknown"]})
        form.fields["colors"].widget.attrs["columns"] = 3
        (field,) = FormLayout().render_form(form)
        self.assertEqual(field.get("aria-invalid"), "true")
        self.assertIsNone(field.find(".//material-checkbox[@error]"))
        self.assertEqual(
            [
                box.get("value")
                for box in field.findall(".//material-checkbox[@checked]")
            ],
            ["orange", "blue"],
        )
        (error,) = field.findall(".//p")
        self.assertEqual(error.get("role"), "alert")
        self.assertEqual(field.get("aria-describedby"), error.get("id"))
        self.assertEqual(error.text, form.errors["colors"][0])


class SelectQueryTests(TestCase):
    def test_model_choices_without_a_blank_option_are_read_once(self):
        Group.objects.create(name="Crew")
        desk = Group.objects.create(name="Desk")

        class Assignment(forms.Form):
            team = forms.ModelChoiceField(
                queryset=Group.objects.order_by("name"), empty_label=None
            )

        form = Assignment(initial={"team": desk.pk})
        with self.assertNumQueries(1):
            (control,) = FormLayout().render_form(form)
        self.assertIn("required", control.attrib)
        self.assertEqual([option.text for option in control], ["Crew", "Desk"])
        self.assertEqual(control.find("material-option[@selected]").text, "Desk")

    def test_callable_choices_are_fresh_on_each_render(self):
        class Assignment(forms.Form):
            team = forms.ChoiceField(
                choices=lambda: Group.objects.values_list("pk", "name"),
                required=False,
            )

        form = Assignment()
        for name in ("Crew", "Desk"):
            Group.objects.create(name=name)
            with self.assertNumQueries(1):
                (control,) = FormLayout().render_form(form)
            self.assertNotIn("required", control.attrib)
            self.assertIn(name, [option.text for option in control])


class TransferTests(TestCase):
    def test_only_choices_from_the_field_queryset_can_be_shown_and_saved(self):
        crew = Group.objects.create(name="Stage crew")
        desk = Group.objects.create(name="Welcome desk")
        staff = Group.objects.create(name="Staff")

        class Membership(forms.Form):
            teams = forms.ModelMultipleChoiceField(
                queryset=Group.objects.filter(pk__in=[crew.pk, desk.pk]).order_by("pk"),
                widget=forms.SelectMultiple(attrs={"tag": "material-transfer"}),
                help_text="Choose your teams",
            )

        data = QueryDict(f"rows-0-teams={crew.pk}&rows-0-teams={desk.pk}", mutable=True)
        form = Membership(data, prefix="rows-0")
        self.assertTrue(form.is_valid())
        self.assertEqual(list(form.cleaned_data["teams"]), [crew, desk])
        (control,) = FormLayout().render_form(form)
        self.assertEqual(control.tag, "material-transfer")
        self.assertEqual(control.get("name"), "rows-0-teams")
        self.assertEqual(control.get("label"), "Teams")
        self.assertEqual(control.get("help-text"), "Choose your teams")
        self.assertIn("required", control.attrib)

        data.appendlist("rows-0-teams", str(staff.pk))
        form = Membership(data, prefix="rows-0")
        self.assertTrue(form.has_error("teams", "invalid_choice"))
        (control,) = FormLayout().render_form(form)
        self.assertEqual(control.get("error-text"), form.errors["teams"][0])
        self.assertEqual(
            [item.text for item in control], ["Stage crew", "Welcome desk"]
        )
        self.assertTrue(all("selected" in item.attrib for item in control))

    def test_disabled_selection_uses_initial_values_and_custom_panel_labels(self):
        class Membership(forms.Form):
            teams = forms.MultipleChoiceField(
                choices=[("stage", "Stage crew"), ("desk", "Welcome desk")],
                initial=["desk"],
                disabled=True,
                widget=forms.SelectMultiple(
                    attrs={
                        "tag": "material-transfer",
                        "available-label": "Other teams",
                        "chosen-label": "My teams",
                    }
                ),
            )

        form = Membership({"teams": ["stage"]})
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data["teams"], ["desk"])
        (control,) = FormLayout().render_form(form)
        self.assertIn("disabled", control.attrib)
        self.assertEqual(control.get("available-label"), "Other teams")
        self.assertEqual(control.get("chosen-label"), "My teams")
        self.assertEqual(
            control.find("material-option[@selected]").get("value"), "desk"
        )


class MultiWidgetTests(SimpleTestCase):
    class Parts(forms.MultiWidget):
        def decompress(self, value):
            return value or [None] * len(self.widgets)

    def test_nested_widgets_keep_django_names_and_only_one_error(self):
        widget = self.Parts(
            {"start": forms.SplitDateTimeWidget, "end": forms.SplitDateTimeWidget},
            attrs={"aria-label": "Opening hours"},
        )
        form = forms.Form(
            prefix="shop",
            data={
                "shop-hours_start_0": "2026-12-15",
                "shop-hours_start_1": "08:00",
                "shop-hours_end_0": "2026-12-15",
                "shop-hours_end_1": "07:30",
            },
        )
        form.fields["hours"] = forms.CharField(widget=widget, help_text="Local time")
        form.add_error("hours", "End must follow start.")
        (group,) = FormLayout().render_form(form)
        self.assertEqual(group.get("aria-label"), "Opening hours")
        self.assertEqual(
            [g.get("aria-label") for g in group.findall("./div/div[@role='group']")],
            ["Start", "End"],
        )
        parts = group.findall(".//*[@name]")
        self.assertEqual([p.get("name") for p in parts], list(form.data))
        self.assertEqual([p.get("value") for p in parts], list(form.data.values()))
        self.assertEqual(len({p.get("id") for p in parts}), 4)
        self.assertEqual(
            [p.tag for p in parts], ["material-date-field", "material-time-field"] * 2
        )
        self.assertEqual(
            [p.get("error-text") for p in parts if p.get("error-text")],
            ["End must follow start."],
        )
        self.assertEqual(len(group.findall(".//*[@help-text]")), 1)

    def test_first_visible_part_gets_the_message_and_link(self):
        widget = self.Parts(
            {"id": forms.HiddenInput, "": forms.TextInput},
            attrs={"help-link": "/terms/", "help-link-label": "Terms"},
        )
        form = forms.Form(data={"code_id": "36", "code": ""})
        form.fields["code"] = forms.MultiValueField(
            fields=[forms.IntegerField(), forms.CharField()],
            widget=widget,
            help_text="Enter the code",
        )
        (group,) = FormLayout().render_form(form)
        hidden = group.find(".//input[@name='code_id']")
        self.assertEqual(hidden.get("value"), "36")
        self.assertNotIn("required", hidden.attrib)
        control = group.find(".//material-textfield[@name='code']")
        self.assertEqual(control.get("label"), "Code")
        self.assertEqual(control.get("error-text"), "This field is required.")
        self.assertEqual(control.get("help-text"), "Enter the code")
        self.assertEqual(control.find("a").get("href"), "/terms/")

    def test_all_parts_hidden_at_runtime_report_the_error_above_the_form(self):
        form = forms.Form(data={"key_0": "bad", "key_1": ""})
        widget = self.Parts([forms.HiddenInput, forms.TextInput])
        widget.widgets[1].attrs["type"] = "hidden"
        form.fields["key"] = forms.MultiValueField(
            fields=[forms.CharField(), forms.CharField()],
            widget=widget,
            error_messages={"required": "Verification failed."},
        )
        root = Layout(FieldSet("Check", "key", collapsed=True)).render_form(form)
        self.assertEqual(
            [p.text for p in root.findall("./div[@role='alert']/p")],
            ["Verification failed."],
        )
        self.assertIsNone(root.find(".//details"))
        self.assertEqual(
            [el.get("name") for el in root.iter("input")], ["key_0", "key_1"]
        )

    def test_five_unnamed_parts_do_not_require_an_even_grid(self):
        form = forms.Form()
        form.fields["key"] = forms.CharField(widget=self.Parts([forms.TextInput] * 5))
        (group,) = FormLayout().render_form(form)
        self.assertEqual(
            [part.get("label") for part in group.findall(".//material-textfield")],
            [f"Key {i}" for i in range(1, 6)],
        )

    def test_split_hidden_datetime_keeps_both_hidden_inputs(self):
        class Trip(forms.Form):
            start = forms.SplitDateTimeField(widget=forms.SplitHiddenDateTimeWidget)

        data = {"start_0": "2026-12-01", "start_1": "10:45:00"}
        form = Trip(data)
        self.assertTrue(form.is_valid(), form.errors)
        root = FormLayout().render_form(form)
        self.assertEqual(
            {
                el.get("name"): el.get("value")
                for el in root.findall(".//input[@type='hidden']")
            },
            data,
        )

    @skipUnless(find_spec("djmoney"), "Run with uv run --with django-money")
    def test_money_field_round_trip(self):
        from djmoney.forms import MoneyField
        from djmoney.money import Money

        class Invoice(forms.Form):
            total = MoneyField(
                max_digits=10,
                decimal_places=2,
                default_currency="USD",
                currency_choices=[("USD", "Dollar"), ("EUR", "Euro")],
            )

        price = Money("12.30", "EUR")
        (group,) = FormLayout().render_form(
            Invoice(prefix="order", initial={"total": price})
        )
        amount = group.find(".//material-number-field")
        currency = group.find(".//material-select")
        self.assertEqual(
            (amount.get("label"), currency.get("label")), ("Total", "Currency")
        )
        data = {
            amount.get("name"): amount.get("value"),
            currency.get("name"): currency.find("material-option[@selected]").get(
                "value"
            ),
        }
        form = Invoice(data, prefix="order")
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["total"], price)

        data["order-total_0"] = "12.345"
        invalid = Invoice(data, prefix="order")
        self.assertFalse(invalid.is_valid())
        (group,) = FormLayout().render_form(invalid)
        amount = group.find(".//material-textfield")
        self.assertEqual(amount.get("value"), "12.345")
        self.assertEqual(amount.get("error-text"), invalid.errors["total"][0])
        self.assertEqual(
            group.find(".//material-option[@selected]").get("value"), "EUR"
        )


class SelectDateWidgetTests(SimpleTestCase):
    class Trip(forms.Form):
        departure = forms.DateField(
            widget=forms.SelectDateWidget(
                years=[2000, 2001],
                months={1: "Jan", 2: "Feb"},
                empty_label=("Choose year", "Choose month", "Choose day"),
            ),
            help_text="Departure date",
            required=False,
        )

    def test_local_order_labels_and_choices(self):
        with translation.override("ru"):
            (field,) = FormLayout().render_form(self.Trip())
        self.assertEqual(field.findtext("legend"), "Departure")
        self.assertEqual(field.findtext("p"), "Departure date")
        day, month, year = field.findall(".//material-select")
        self.assertEqual(
            [(part.get("name"), part.get("label")) for part in (day, month, year)],
            [
                ("departure_day", "День"),
                ("departure_month", "Месяц"),
                ("departure_year", "Год"),
            ],
        )
        self.assertEqual(day[0].text, "Choose day")
        self.assertEqual([opt.text for opt in month], ["Choose month", "Jan", "Feb"])
        self.assertEqual([opt.text for opt in year], ["Choose year", "2000", "2001"])

    def test_initial_date_round_trips_with_prefix(self):
        leap_day = date(2000, 2, 29)
        form = self.Trip(prefix="trip", initial={"departure": leap_day})
        (field,) = FormLayout().render_form(form)
        data = {
            part.get("name"): part.find("material-option[@selected]").get("value")
            for part in field.findall(".//material-select")
        }
        posted = self.Trip(data, prefix="trip")
        self.assertTrue(posted.is_valid(), posted.errors)
        self.assertEqual(posted.cleaned_data["departure"], leap_day)

    def test_required_date_with_a_shared_accessible_name(self):
        class Booking(forms.Form):
            arrival = forms.DateField(
                label="",
                widget=forms.SelectDateWidget(attrs={"aria-label": "Arrival date"}),
            )

        (field,) = FormLayout().render_form(Booking({}))
        self.assertEqual(field.get("aria-label"), "Arrival date")
        parts = field.findall(".//material-select")
        self.assertEqual(
            [part.get("label") for part in parts], ["Month", "Day", "Year"]
        )
        for part in parts:
            self.assertNotIn("aria-label", part.attrib)
            self.assertIn("required", part.attrib)
            self.assertNotIn("error-text", part.attrib)
        (error,) = field.findall(".//p")
        self.assertEqual(field.get("aria-describedby"), error.get("id"))
        self.assertEqual(error.text, "This field is required.")

    def test_disabled_date_keeps_initial_selections(self):
        form = self.Trip({}, initial={"departure": date(2001, 1, 15)})
        form.fields["departure"].disabled = True
        (field,) = FormLayout().render_form(form)
        parts = field.findall(".//material-select")
        self.assertEqual(
            [part.find("material-option[@selected]").text for part in parts],
            ["Jan", "15", "2001"],
        )
        for part in parts:
            self.assertIn("disabled", part.attrib)


class SlugInputTests(TestCase):
    OceanForm = forms.modelform_factory(
        Ocean, fields=["name", "slug"], widgets={"slug": SlugInput("name")}
    )

    def test_only_new_blank_slugs_follow_the_source(self):
        form = self.OceanForm(prefix="atlas")
        _, slug = FormLayout().render_form(form)
        self.assertEqual(slug.get("data-slug-from"), "atlas-name")
        self.assertEqual(slug.get("max-length"), "50")
        self.assertNotIn("data-slug-unicode", slug.attrib)

        ocean = Ocean.objects.create(name="Pacific", area=165250000, slug="pac")
        for form, value in (
            (self.OceanForm(instance=ocean), "pac"),
            (self.OceanForm(instance=ocean, initial={"slug": ""}), ""),
            (self.OceanForm(initial={"slug": "custom"}), "custom"),
            (self.OceanForm({"name": "Indian", "slug": ""}), ""),
        ):
            with self.subTest(value=value):
                _, slug = FormLayout().render_form(form)
                self.assertNotIn("data-slug-from", slug.attrib)
                self.assertEqual(slug.get("value", ""), value)


class RichTextWidgetTests(SimpleTestCase):
    class Article(forms.Form):
        body = forms.CharField(widget=RichTextWidget(attrs={"placeholder": "Write"}))
        title = forms.CharField()

    def test_toolbar_order_and_empty_toolbar(self):
        form = self.Article()
        field = form.fields["body"]
        editor, _ = FormLayout().render_form(form)
        self.assertNotIn("toolbar", editor.attrib)
        for actions in (("italic", "bold", "link"), ()):
            field.widget = RichTextWidget(toolbar=actions)
            editor, _ = FormLayout().render_form(form)
            self.assertEqual(editor.get("toolbar"), " ".join(actions))
        with self.assertRaisesMessage(ValueError, "Unknown rich text action"):
            RichTextWidget(toolbar="bold insertHTML")

    def test_initial_html_is_a_value(self):
        html = '<p title="Note">A &amp; B</p>'
        form = self.Article(initial={"body": html})
        fragment = html5lib.parseFragment(
            FormLayout().render(form), namespaceHTMLElements=False
        )
        editor = fragment.find(".//material-rich-text")
        self.assertEqual(editor.get("name"), "body")
        self.assertEqual(editor.get("placeholder"), "Write")
        self.assertEqual(editor.get("value"), html)
        self.assertIsNone(fragment.find(".//p"))

    def test_edited_html_survives_validation(self):
        html = "<p>New <strong>text</strong></p>"
        form = self.Article({"body": html}, initial={"body": "<p>Old</p>"})
        self.assertIn("title", form.errors)
        editor, _ = FormLayout().render_form(form)
        self.assertEqual(editor.get("value"), html)
        posted = self.Article({"title": "Note", "body": editor.get("value")})
        self.assertTrue(posted.is_valid(), posted.errors)
        self.assertEqual(posted.cleaned_data["body"], html)

    def test_disabled_editor_keeps_the_initial_html(self):
        html = "<p>Original</p>"
        form = self.Article(
            {"title": "Note", "body": "Changed"}, initial={"body": html}
        )
        form.fields["body"].disabled = True
        self.assertTrue(form.is_valid(), form.errors)
        editor, _ = FormLayout().render_form(form)
        self.assertIn("disabled", editor.attrib)
        self.assertEqual(editor.get("value"), html)
        self.assertEqual(form.cleaned_data["body"], html)


class NumberInputTests(SimpleTestCase):
    class Order(forms.Form):
        reference = models.BigIntegerField().formfield()
        amount = models.DecimalField(max_digits=18, decimal_places=2).formfield()

    def test_range_preserves_widget_bounds_and_disabled_zero(self):
        class Mixer(forms.Form):
            level = forms.IntegerField(
                label="Input level",
                help_text="Decibels",
                initial=0,
                disabled=True,
                widget=forms.NumberInput(
                    attrs={"type": "range", "min": "-20", "max": "20", "step": "2"}
                ),
            )

        (slider,) = FormLayout().render_form(Mixer(prefix="audio"))
        self.assertEqual(slider.tag, "material-slider")
        self.assertEqual(slider.get("name"), "audio-level")
        self.assertEqual(slider.get("label"), "Input level")
        self.assertEqual(slider.get("help-text"), "Decibels")
        self.assertEqual(slider.get("value"), "0")
        self.assertEqual(slider.get("min"), "-20")
        self.assertEqual(slider.get("max"), "20")
        self.assertEqual(slider.get("step"), "2")
        self.assertIn("disabled", slider.attrib)

    def test_localized_range_uses_decimal_points(self):
        class Mixer(forms.Form):
            ratio = forms.DecimalField(
                initial=Decimal("0.4"),
                localize=True,
                decimal_places=1,
                widget=forms.NumberInput(attrs={"type": "range"}),
            )

        with translation.override("de"):
            (slider,) = FormLayout().render_form(Mixer())
            self.assertEqual(slider.tag, "material-slider")
            self.assertEqual(slider.get("value"), "0.4")
            self.assertEqual(slider.get("step"), "0.1")

    def test_exact_values_at_both_integer_limits(self):
        for reference in (-(2**63), 2**63 - 1):
            with self.subTest(reference=reference):
                form = self.Order(
                    initial={
                        "reference": reference,
                        "amount": Decimal("-1234567890123456.78"),
                    }
                )
                ref, amount = FormLayout().render_form(form)
                self.assertEqual(ref.tag, "material-textfield")
                self.assertEqual(ref.get("inputmode"), "numeric")
                self.assertEqual(ref.get("value"), str(reference))
                self.assertEqual(amount.tag, "material-textfield")
                self.assertEqual(amount.get("inputmode"), "decimal")
                self.assertEqual(amount.get("value"), "-1234567890123456.78")
                posted = self.Order(
                    {el.get("name"): el.get("value") for el in (ref, amount)}
                )
                self.assertTrue(posted.is_valid(), posted.errors)
                self.assertEqual(posted.cleaned_data, form.initial)

    def test_redisplay_and_validation_keep_the_submitted_text(self):
        form = self.Order({"reference": "9007199254740993", "amount": "1.234"})
        self.assertEqual(form.errors.as_data()["amount"][0].code, "max_decimal_places")
        ref, amount = FormLayout().render_form(form)
        self.assertEqual(ref.get("value"), "9007199254740993")
        self.assertEqual(amount.get("value"), "1.234")
        self.assertIn("error-text", amount.attrib)
        form = self.Order({"reference": str(2**63), "amount": ""})
        self.assertEqual(form.errors.as_data()["reference"][0].code, "max_value")
        self.assertEqual(form.errors.as_data()["amount"][0].code, "required")

    def test_localized_decimal(self):
        class Price(forms.Form):
            amount = forms.DecimalField(max_digits=18, decimal_places=2, localize=True)

        with translation.override("de"):
            value = Decimal("1234567890123456.70")
            (amount,) = FormLayout().render_form(Price(initial={"amount": value}))
            self.assertEqual(amount.tag, "material-textfield")
            self.assertEqual(amount.get("inputmode"), "decimal")
            self.assertEqual(amount.get("value"), "1234567890123456,70")
            form = Price({"amount": amount.get("value")})
            self.assertTrue(form.is_valid(), form.errors)
            self.assertEqual(form.cleaned_data["amount"], value)

    def test_choose_control_before_the_user_types(self):
        class Numbers(forms.Form):
            large = models.PositiveBigIntegerField().formfield()
            unbounded = forms.IntegerField()
            variable = forms.DecimalField(decimal_places=2)
            rate = forms.DecimalField(max_digits=10, decimal_places=8)
            count = forms.IntegerField(min_value=0, max_value=10)
            price = forms.DecimalField(max_digits=8, decimal_places=2)
            ratio = forms.FloatField()

        fields = {el.get("name"): el for el in FormLayout().render_form(Numbers())}
        for name in ("large", "unbounded", "variable", "rate", "ratio"):
            self.assertEqual(fields[name].tag, "material-textfield", name)
        for name in ("count", "price"):
            self.assertEqual(fields[name].tag, "material-number-field", name)
        self.assertEqual(fields["price"].get("step"), "0.01")

    def test_safe_integer_and_decimal_boundaries(self):
        class Numbers(forms.Form):
            safe = forms.IntegerField(min_value=1 - 2**53, max_value=2**53 - 1)
            unsafe = forms.IntegerField(min_value=0, max_value=2**53)
            small = forms.DecimalField(max_digits=15, decimal_places=6)
            large = forms.DecimalField(max_digits=16, decimal_places=6)

        safe, unsafe, small, large = FormLayout().render_form(Numbers())
        self.assertEqual(safe.tag, "material-number-field")
        self.assertEqual(unsafe.tag, "material-textfield")
        self.assertEqual(small.tag, "material-number-field")
        self.assertEqual(large.tag, "material-textfield")


class FieldSetTests(SimpleTestCase):
    def test_only_sections_containing_an_error_open(self):
        class ContactForm(forms.Form):
            name = forms.CharField()
            city = forms.CharField()
            notes = forms.CharField(required=False)

        layout = Layout(
            FieldSet("Person", "name"),
            FieldSet(
                "Contact", FieldSet("Address", "city", collapsed=True), collapsed=True
            ),
            FieldSet("Other", "notes", collapsed=True),
        )
        root = layout.render_form(ContactForm({"name": "Sam"}))
        self.assertEqual(root.findtext("fieldset/legend"), "Person")
        self.assertEqual(
            [
                section.findtext("summary")
                for section in root.findall(".//details[@open]")
            ],
            ["Contact", "Address"],
        )
        # A closed section tells what is in it: fields and titled groups.
        self.assertEqual(
            [hint.text for hint in root.findall(".//summary/span")],
            ["Address", "City", "Notes"],
        )
        root = layout.render_form(ContactForm())
        self.assertEqual(len(root.findall(".//details")), 3)
        self.assertIsNone(root.find(".//details[@open]"))


class TabsTests(SimpleTestCase):
    class ContactForm(forms.Form):
        name = forms.CharField()
        email = forms.EmailField()
        city = forms.CharField()
        token = forms.CharField(widget=forms.HiddenInput, required=False)

    layout = Layout(
        Tabs("name", FieldSet("Private", "token"), FieldSet("Contact", "email"), "city")
    )

    def test_first_invalid_tab_opens_and_each_invalid_tab_has_a_badge(self):
        root = self.layout.render_form(self.ContactForm({"name": "Jo"}))
        tabs = root.findall(".//material-tab")
        self.assertEqual(
            [tab.get("label") for tab in tabs], ["Name", "Contact", "City"]
        )
        self.assertEqual(len(root.findall(".//input[@name='token']")), 1)
        for index, tab in enumerate(tabs):
            panel = root.find(f".//*[@id='{tab.get('panel')}']")
            self.assertEqual("selected" in tab.attrib, index == 1)
            self.assertEqual("hidden" in panel.attrib, index != 1)
            self.assertEqual(tab.find("material-badge") is not None, index != 0)

        root = self.layout.render_form(self.ContactForm(prefix="people-__prefix__"))
        self.assertIsNone(root.find(".//material-badge"))
        self.assertEqual(root.find(".//material-tab[@selected]").get("label"), "Name")
        for tab in root.findall(".//material-tab"):
            self.assertIn("people-__prefix__-", tab.get("panel"))

    def test_a_single_visible_group_keeps_its_legend_without_a_tab_bar(self):
        layout = Layout(Tabs("token", FieldSet("Contact", Row("name", "email"))))
        root = layout.render_form(self.ContactForm())
        self.assertIsNone(root.find(".//material-tabs"))
        self.assertEqual(root.findtext(".//legend"), "Contact")

    def test_an_untitled_group_needs_a_fieldset(self):
        with self.assertRaisesMessage(ValueError, "titled FieldSet"):
            Tabs(Row("name", "email"), "city")


class HiddenFieldTests(SimpleTestCase):
    def test_explicit_hidden_field_and_error_appear_once(self):
        form = TestForm({"promo-promocode": "invalid"}, prefix="promo")
        layout = Layout("username", FieldSet("Discount", Row(Span("promocode"))))
        self.assertHTMLEqual(layout.render(form), FormLayout().render(form))

    def test_visibility_changes_between_instances_of_the_same_layout(self):
        class ContactForm(forms.Form):
            name = forms.CharField()
            code = forms.CharField()
            layout = Layout(Row("name", "code"))

            def __init__(self, hide=False):
                super().__init__(initial={"code": "ABC"})
                if hide:
                    self.fields["code"].widget = forms.HiddenInput()

        form = ContactForm(hide=True)
        root = form.layout.render_form(form)
        self.assertEqual(len(root.findall(".//*[@name='code']")), 1)
        self.assertEqual(root.find("./div[@hidden]/input").get("value"), "ABC")
        self.assertEqual(len(root.find("./div[@class='mf-row']")), 1)

        form = ContactForm()
        root = form.layout.render_form(form)
        self.assertEqual(len(root.find("./div[@class='mf-row']")), 2)
        self.assertIsNotNone(root.find(".//material-textfield[@name='code']"))

    def test_hidden_field_preserves_other_column_widths(self):
        form = forms.Form()
        for name in "abcdef":
            form.fields[name] = forms.CharField()
        form.fields["c"].widget = forms.HiddenInput()
        root = Layout(Row(*form.fields)).render_form(form)
        row = root.find("./div[@class='mf-row']")
        self.assertEqual(len(row), 5)
        self.assertTrue(all("mf-desktop-2" in cell.get("class") for cell in row))

    def test_input_type_hidden_at_construction_or_later(self):
        class ContactForm(forms.Form):
            code = forms.CharField(widget=forms.TextInput(attrs={"type": "hidden"}))
            token = forms.CharField()

        form = ContactForm(data={"code": "ABC", "token": ""})
        form.fields["token"].widget.attrs["type"] = "hidden"
        for layout in (FormLayout(), Layout("code", "token"), Layout("code")):
            with self.subTest(layout=layout):
                root = layout.render_form(form)
                fields = root.findall("./div[@hidden]/input")
                self.assertEqual(
                    [field.get("name") for field in fields], ["code", "token"]
                )
                self.assertTrue(all(field.get("type") == "hidden" for field in fields))
                self.assertTrue(all("required" not in field.attrib for field in fields))
                self.assertIsNone(root.find(".//material-textfield"))
                self.assertEqual(
                    root.find("./div[@role='alert']/p").text, "This field is required."
                )

    def test_formset_renders_one_hidden_field_per_row_and_template(self):
        class Line(forms.Form):
            name = forms.CharField()
            token = forms.CharField(widget=forms.HiddenInput)
            layout = Layout(Row("name", "token"))

        class Order(Form):
            items = FormSetField(formset_class=forms.formset_factory(Line, extra=2))

        root = FormLayout().render_form(Order())
        self.assertEqual(
            [
                el.get("name")
                for el in root.iter("input")
                if el.get("name").endswith("-token")
            ],
            [
                "formset-items-0-token",
                "formset-items-1-token",
                "formset-items-__prefix__-token",
            ],
        )

    def test_ordering_reuses_a_hidden_widget_without_requiring_deletion(self):
        class Line(forms.Form):
            name = forms.CharField()

        class Lines(forms.BaseFormSet):
            ordering_widget = forms.HiddenInput

        class Order(Form):
            items = FormSetField(
                forms.formset_factory(Line, formset=Lines, can_order=True)
            )

        root = FormLayout().render_form(Order())
        self.assertEqual(len(root.findall(".//material-icon-button")), 2)
        for index in ("0", "__prefix__"):
            name = f"formset-items-{index}-ORDER"
            self.assertEqual(len(root.findall(f".//input[@name='{name}']")), 1)
            self.assertIsNotNone(root.find(f".//*[@data-order='{name}']"))

    def test_multiple_hidden_values_keep_their_individual_inputs(self):
        class Selection(forms.Form):
            items = forms.MultipleChoiceField(widget=forms.MultipleHiddenInput)

        root = Layout("items").render_form(Selection(initial={"items": ["a", "b"]}))
        self.assertEqual(
            [(el.get("id"), el.get("value")) for el in root.iter("input")],
            [("id_items_0", "a"), ("id_items_1", "b")],
        )


class Test(TestCase):
    maxDiff = None

    def test_get_renderer_cache_does_not_leak_per_instance(self):
        # WidgetRenderer.get_renderer was @lru_cache(maxsize=None) keyed on
        # the widget *instance*. Django deep-copies widgets per form, so
        # every render created a fresh, never-evicted cache key -- pinning
        # every rendered widget/field/form from GC forever, with zero cache
        # hits.
        WidgetRenderer._get_renderer_for_class.cache_clear()

        class F(forms.Form):
            name = forms.CharField()

        for _ in range(5):
            FormLayout().render(F())

        info = WidgetRenderer._get_renderer_for_class.cache_info()
        self.assertGreater(info.hits, 0)
        self.assertLessEqual(info.currsize, 1)

    def test_grouped_select_choices_are_not_dropped(self):
        # Django's optgroups() yields (group_name, [option-dicts], index);
        # the renderer used to keep only options[0], silently dropping the
        # rest of each optgroup.
        class GroupedChoiceForm(forms.Form):
            fruit = forms.ChoiceField(
                choices=[
                    ("Fruits", [("a", "Apple"), ("b", "Banana")]),
                    ("c", "Cherry"),
                ]
            )

        html = FormLayout().render(GroupedChoiceForm())

        self.assertInHTML(
            '<material-optgroup label="Fruits">'
            '<material-option value="a">Apple</material-option>'
            '<material-option value="b">Banana</material-option>'
            "</material-optgroup>",
            html,
        )
        self.assertInHTML('<material-option value="c">Cherry</material-option>', html)

    def test_nested_form_field_does_not_leak_form_html_into_value_attribute(self):
        # FormWidgetRenderer.render read context["widget"]["value"] (the
        # nested Form instance) to render it as child markup, but never
        # cleared it before calling create_root() -- so the base
        # create_root's `if value is not None: attrs["value"] = ...`
        # also serialized it via str(form) (full default form HTML) into
        # the root element's `value` attribute, an escaped blob no one
        # reads. FormSetWidgetRenderer already clears it the same way.
        class ChildForm(Form):
            street = forms.CharField()

        class ParentForm(Form):
            address = FormField(ChildForm)

        html = FormLayout().render(ParentForm())

        self.assertIn('name="form-address-street"', html)
        self.assertNotIn("value=", html)

    def test_children_sizes_raises_instead_of_silently_leaving_a_gap(self):
        # _children_sizes checked divisibility against the *total*
        # grid_size instead of the remaining space after fixed-size
        # columns are subtracted, so an AUTO split that doesn't evenly
        # divide the remainder silently under-filled the row instead of
        # raising: Row(Column(desktop=3), "a", "b") -- bound=3, rest=9,
        # auto_count=2 -- 12 % 2 == 0 passed the old check, but 9 // 2 == 4
        # per column summed to 11/12, a 1-column gap.
        with self.assertRaises(ValueError):
            _children_sizes([3, AUTO, AUTO])

    def test_children_sizes_still_splits_evenly_when_it_divides(self):
        # Regression guard: a remainder that *does* divide evenly must
        # keep working (bound=4, rest=8, auto_count=2 -> 4 each).
        self.assertEqual(_children_sizes([4, AUTO, AUTO]), [4, 4, 4])

    def test_children_sizes_keeps_explicit_spans(self):
        # What doesn't fit a small grid goes to the next row
        self.assertEqual(_children_sizes([4, 4, 8], grid_size=8), [4, 4, 8])

    def test_children_sizes_needs_room_for_auto_columns(self):
        with self.assertRaises(ValueError):
            _children_sizes([12, AUTO])

    def test_empty_form_render(self):
        renderer = FormLayout()
        content = renderer.render(TestForm())
        self.assertHTMLEqual(
            content,
            '<div class="mf-form">'
            '<div hidden="hidden">'
            '<input type="hidden" id="id_promocode" name="promocode"></div>'
            '<material-textfield required="required" id="id_username" name="username"'
            ' label="Username" type="text"></material-textfield></div>',
        )

    def test_render_form_field_error(self):
        renderer = FormLayout()
        content = renderer.render(TestForm(data={}))
        self.assertHTMLEqual(
            content,
            '<div class="mf-form">'
            '<div class="mf-errors" role="alert" tabindex="-1"><p>Form error</p></div>'
            '<div hidden="hidden">'
            '<input type="hidden" id="id_promocode" name="promocode"></div>'
            + USERNAME_ERROR
            + "</div>",
        )

    def test_render_form_hidden_field_error(self):
        renderer = FormLayout()
        content = renderer.render(TestForm(data={"promocode": "invalid"}))
        self.assertHTMLEqual(
            content,
            '<div class="mf-form"><div class="mf-errors" role="alert" tabindex="-1">'
            "<p>Form error</p><p>Promocode must be empty</p></div>"
            '<div hidden="hidden"><input type="hidden" id="id_promocode"'
            ' name="promocode" value="invalid"></div>' + USERNAME_ERROR + "</div>",
        )

    def test_group_names_its_choices(self):
        class ToppingForm(forms.Form):
            toppings = forms.MultipleChoiceField(
                choices=[("ham", "Ham")],
                help_text="One at least",
                widget=forms.CheckboxSelectMultiple,
            )

        group = re.compile(
            r'<fieldset class="mf-group"[^>]* id="id_toppings"'
            r' aria-describedby="id_toppings_text">\s*<legend[^>]*>Toppings \*</legend>'
            r'.*<p class="mf-support( mf-error)?"[^>]* id="id_toppings_text">([^<]*)</p>',
            re.DOTALL,
        )
        content = FormLayout().render(ToppingForm())
        self.assertEqual(group.search(content).groups(), (None, "One at least"))
        content = FormLayout().render(ToppingForm(data={}))
        self.assertEqual(
            group.search(content).groups(), (" mf-error", "This field is required.")
        )

    def test_parts_of_a_field_have_different_names(self):
        class PriceWidget(forms.MultiWidget):
            def decompress(self, value):
                return [None, None]

        class TripForm(forms.Form):
            departure = forms.SplitDateTimeField()
            price = forms.MultiValueField(
                fields=[forms.CharField(label="From"), forms.CharField()],
                widget=PriceWidget([forms.TextInput, forms.TextInput]),
            )

        content = FormLayout().render(TripForm())
        self.assertEqual(
            re.findall(r' (aria-label|label)="([^"]*)"', content),
            [
                ("aria-label", "Departure"),
                ("label", "Departure"),
                ("label", "Time"),
                ("aria-label", "Price"),
                ("label", "From"),
                ("label", "Price"),
            ],
        )

    def test_forms_of_a_formset_have_different_names(self):
        class OrderForm(Form):
            items = FormSetField(formset_class=forms.formset_factory(TestForm, extra=2))

        content = FormLayout().render(OrderForm())
        self.assertEqual(
            re.findall(r'role="group" aria-label="([^"]*)"', content),
            ["Items 1", "Items 2", "Items"],
        )


class TestForm(forms.Form):
    username = forms.CharField()
    promocode = forms.CharField(widget=forms.HiddenInput, required=False)

    def clean_promocode(self):
        promo = self.cleaned_data.get("promocode", "")
        if promo:
            raise forms.ValidationError("Promocode must be empty")

    def clean(self):
        raise forms.ValidationError("Form error")
