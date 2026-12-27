# Copyright (c) 2017-2023, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

from django import forms
from django.forms import widgets


class InlineCalendar(widgets.DateInput):
    """
    InlineCalendar: A full-sized month calendar widget for Django forms.

    Attributes:
        format (str): Date format for the widget.

    Usage:

    .. code-block:: python

        from material.forms import InlineCalendar

        class InlineCalendarForm(forms.Form):
            start_date = forms.DateField(
                help_text="custom input format",
                initial=date(1969, 7, 21),
                input_formats=["%d.%m.%Y"],
                widget=InlineCalendar(format="%d.%m.%Y"),
            )

    """


class FormWidget(forms.Widget):
    template_name = "material/formfield.html"
    value_context_name = "form"

    def format_value(self, value):
        return value


class FormSetWidget(forms.Widget):
    template_name = "material/formsetfield.html"
    value_context_name = "formset"

    def format_value(self, value):
        return value


class AjaxModelSelect(forms.TextInput):
    """
    A widget for ModelChoiceField providing AJAX-based autocomplete functionality.

    Parameters:
        lookups (list): Fields on the associated model to be queried for suggestions.
            For example, `lookups=['name__istartswith']` will provide suggestions where
            the `name` starts with the entered query.
        page_size (int): Number of matches to load at a time, 25 by default.
            For large tables, scope and order the field's queryset and choose
            lookups backed by an index. The browser cannot increase this limit.

    Usage:
        To integrate `AjaxModelSelect` in a Django form:

        .. code-block:: python

            from material.forms import AjaxModelSelect

            class AddressForm(ModelForm):
                class Meta:
                    model = models.Address
                    fields = '__all__'
                    widgets = {
                        'country': AjaxModelSelect(
                            lookups=['name__istartswith'], page_size=20
                        )
                    }

    How it works:
        The field asks the URL of the page it is on:
        `?_autocomplete=<field name>&q=<text>`. When the response includes
        `pagination.more`, scrolling to the end requests the same query with
        `&page=2`, then `&page=3` and so on. The final page needs only `results`.

        .. code-block:: json

            {
                "results": [
                    { "value": "1", "label": "Chicago Blackhawks" },
                    { "value": "2", "label": "Chicago Bulls" }
                ]
            }

    Utility Mixin:
        The create and edit pages of a viewset can answer. For your own view, use
        `FormAjaxCompleteMixin`:

        .. code-block:: python

            from material.forms import FormAjaxCompleteMixin

            class UpdateAddressView(FormAjaxCompleteMixin, generic.UpdateView):
                form_class = AddressForm

    """

    def __init__(self, *args, page_size=25, **kwargs):
        self.lookups = kwargs.pop("lookups", None)
        if not self.lookups:
            raise ValueError("AjaxModelSelect need `lookups` to be provided")
        if not isinstance(page_size, int) or page_size < 1:
            raise ValueError("page_size must be a positive integer")
        self.page_size = page_size
        super().__init__(*args, **kwargs)


class AjaxMultipleModelSelect(AjaxModelSelect):
    """
    A widget designed for `ModelMultipleChoiceField` that introduces AJAX-based autocomplete
    functionality for multiple selections.

    This widget is suitable for forms where users might need to select multiple entries
    from a model, with the convenience of autocomplete suggestions as they type.

    Use the same `lookups` and `page_size` as `AjaxModelSelect`. Selections
    from earlier pages remain selected while searching for more entries.

    Usage:
        To integrate `AjaxModelSelect` in a Django form:

        .. code-block:: python

            class CountryForm(forms.Form):
                cities = forms.ModelMultipleChoiceField(
                    queryset=City.objects.all(),
                    widget=widgets.AjaxMultipleModelSelect(lookups=["name__istartswith"]),
                    help_text="default",
                )

    See Also:
        For a similar widget focused on singular model choice, refer to:
        :class:`material.forms.AjaxModelSelect`.
    """

    def value_from_datadict(self, data, files, name):
        try:
            getter = data.getlist
        except AttributeError:
            getter = data.get
        return getter(name)


class SlugInput(forms.TextInput):
    """Suggest a slug from sibling fields until the user edits it.

    For example, `forms.SlugField(widget=SlugInput("title", "subtitle"))`.
    The field supplies `allow_unicode` and `max_length`.
    """

    def __init__(self, source, *sources, attrs=None):
        super().__init__(attrs)
        self.sources = (source, *sources)


class RichTextWidget(forms.TextInput):
    """
    Edit HTML with material-rich-text. Pass an ordered sequence of action
    names as `toolbar`, e.g. `RichTextWidget(toolbar=("bold", "italic", "link"))`.
    Omit it for the standard toolbar or pass an empty sequence to hide it.

    The toolbar only controls the buttons. Sanitize submitted HTML on the
    server before displaying it as markup.

    Usage:
        .. code-block:: python

            from material.forms import RichTextWidget
            from material.views import CreateModelView

            class AddReviewView(CreateModelView):
                fields = ["title", "text"]
                form_widgets = {"text": RichTextWidget}
    """

    actions = (
        "p h1 h2 h3 blockquote bold italic underline strike ul ol link unlink clear undo redo"
    ).split()

    def __init__(self, attrs=None, *, toolbar=None):
        super().__init__(attrs)
        if toolbar is not None:
            names = toolbar.split() if isinstance(toolbar, str) else tuple(toolbar)
            for name in names:
                if name not in self.actions:
                    raise ValueError(f"Unknown rich text action: {name!r}")
            self.attrs["toolbar"] = " ".join(names)


class DependentModelSelect(forms.Select):
    """
    A chained select widget where choice options depend on the value selected in
    another field.

    Parameters:
        - depends_on (str): The name of the field this widget depends on.
        - queryset (callable): A lambda or function returning a queryset based
          on the parent selection.

    Usage:
        For a model named `Sea` with a field `parent` see that depends on the
        `ocean` field:

        .. code-block:: python

            class SeaViewset(DeleteViewMixin, ModelViewset):
                model = models.Sea

                form_widgets = {
                    'parent': DependentModelSelect(
                        depends_on='ocean', queryset=lambda parent:
                        models.Sea.objects.filter(ocean=parent)
                    )
                }

    How it works:
        A form has only the options for the current value of the other field. When
        it changes, the field asks the URL of the page it is on:
        `?_options=<field name>&value=<value>`. The answer is `material-option`
        tags.

    Utility Mixin:
        The create and edit pages of a viewset can answer. For your own view, use
        `FormDependentSelectMixin`:

        .. code-block:: python

            from material.forms import FormDependentSelectMixin

            class SeaView(FormDependentSelectMixin, generic.UpdateView):
                form_class = SeaForm
    """

    def __init__(self, *args, **kwargs):
        self.depends_on = kwargs.pop("depends_on", None)
        self.queryset = kwargs.pop("queryset", None)
        # TODO exclude_self option for queryset

        if not self.depends_on or self.queryset is None:
            raise ValueError(
                "DependentModelSelect need both depends_on and queryset been provided"
            )
        super().__init__(*args, **kwargs)


class TotalCounterWidget(forms.TextInput):
    """
    A widget to calculate the total for form fields based on given expressions.

    It supports basic arithmetic expressions, such as:
      - field1*field2+field3*field4

    For formsets, it can aggregate values across forms with syntax:
      - sum(formsetName.field1*formsetName.field2)
    This translates to aggregating operations across each form instance in the formset:
      - formset-form0.field1*formset-form0.field2 + formset-form1.field1*formset-form1.field2 + ...

    Parameters:
        - expression (str): The arithmetic expression used to compute the total.
        - round (int, optional): The number of decimal places to round to, if any.

    Usage:

        .. code-block:: python

            from material.forms import TotalCounterWidget

            class ShipmentForm(ModelForm):
                items = InlineFormSetField(
                    Shipment,
                    ShipmentItem,
                    fields=["name", "quantity", "cost"],
                    can_delete=False,
                    extra=1,
                )

                total = forms.CharField(
                    widget=TotalCounterWidget(expression="sum(items.quantity*items.cost)"),
                    label="",
                )

                layout = Layout(
                    "items",
                    Row(
                        Tag("h4", text="Total:", class_="md-typescale-title-medium"),
                        "total",
                    ),
                )
    """

    class Media:
        js = [widgets.Script("material/js/total-counter.js", type="module")]

    def __init__(self, *args, expression="", round=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.attrs["expression"] = expression
        self.attrs["round"] = round


class JSONEditorWiget(forms.TextInput):
    pass
