import re

from django import forms
from django.test import TestCase
from material.forms import Form, FormField, FormSetField
from material.forms.renderers import AUTO, FormLayout, WidgetRenderer, _children_sizes

USERNAME_ERROR = (
    '<material-textfield required="required" id="id_username" name="username"'
    ' label="Username" type="text" error="error"'
    ' error-text="This field is required."></material-textfield>'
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
            r'<fieldset class="mf-group" id="id_toppings"'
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
