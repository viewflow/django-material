from django import forms
from django.contrib.auth import get_user_model
from django.core.validators import MinValueValidator, RegexValidator

from demo.crud.atlas.models import City, Country
from material.forms import (
    AjaxModelSelect,
    Column,
    DependentModelSelect,
    FieldSet,
    Form,
    FormField,
    FormSet,
    FormSetField,
    FormSetPermissionsMixin,
    InlineCalendar,
    InlineFormSetField,
    JSONEditorWiget,
    Layout,
    ModelForm,
    RichTextWidget,
    Row,
    SlugInput,
    Span,
    Tabs,
    TabularFormSet,
    TotalCounterWidget,
    Value,
)

from .models import Address, Agenda, Topic

SIZES = [("S", "Small"), ("M", "Medium"), ("L", "Large")]

COUNTRIES = [
    ("Asia", [("kz", "Kazakhstan"), ("jp", "Japan")]),
    ("Europe", [("de", "Germany"), ("fr", "France"), ("es", "Spain")]),
]


class StarRating(forms.RadioSelect):
    """Django renders this widget with its own template and media."""

    template_name = "forms/star_rating.html"

    class Media:
        css = {"all": ("forms/star_rating.css",)}


class WidgetsForm(Form):
    """Every widget of Django and of the package."""

    char = forms.CharField(label="Text", max_length=50, help_text="Up to 50 characters")
    slug = forms.SlugField(
        widget=SlugInput("char"),
        max_length=50,
        allow_unicode=True,
        required=False,
        help_text="Suggested from Text until you edit it",
    )
    email = forms.EmailField()
    password = forms.CharField(widget=forms.PasswordInput)
    integer = forms.IntegerField(min_value=0, max_value=10, initial=3)
    decimal = forms.DecimalField(max_digits=8, decimal_places=2, required=False)
    float = forms.FloatField(required=False)
    volume = forms.IntegerField(
        min_value=0,
        max_value=100,
        step_size=5,
        initial=40,
        widget=forms.NumberInput(attrs={"type": "range"}),
    )
    text = forms.CharField(widget=forms.Textarea, required=False)

    date = forms.DateField(required=False)
    select_date = forms.DateField(widget=forms.SelectDateWidget, required=False)
    time = forms.TimeField(required=False)
    date_time = forms.DateTimeField(required=False)
    duration = forms.DurationField(required=False)
    split = forms.SplitDateTimeField(label="Date and time", required=False)
    calendar = forms.DateField(widget=InlineCalendar, required=False)

    select = forms.ChoiceField(choices=[("", "---------"), *COUNTRIES], required=False)
    select_multiple = forms.MultipleChoiceField(
        choices=COUNTRIES, required=False, initial=["kz"]
    )
    radio = forms.ChoiceField(choices=SIZES, widget=forms.RadioSelect, initial="M")
    rating = forms.TypedChoiceField(
        choices=[(n, "1 star" if n == 1 else f"{n} stars") for n in range(1, 6)],
        coerce=int,
        widget=StarRating,
        initial=4,
        required=False,
    )
    checkboxes = forms.MultipleChoiceField(
        choices=COUNTRIES,
        widget=forms.CheckboxSelectMultiple,
        required=False,
        initial=["kz"],
    )
    boolean = forms.BooleanField(
        help_text="Required checkbox.",
        widget=forms.CheckboxInput(
            attrs={
                "help-link": "https://docs.djangoproject.com/en/stable/ref/forms/fields/#booleanfield",
                "help-link-label": "BooleanField reference",
            }
        ),
    )
    null_boolean = forms.NullBooleanField(required=False)

    file = forms.FileField(required=False)
    html = forms.CharField(
        widget=RichTextWidget(
            toolbar="p h1 h2 h3 blockquote bold italic ul ol link unlink clear undo redo"
        ),
        required=False,
    )
    json = forms.JSONField(widget=JSONEditorWiget, required=False)

    layout = Layout(
        FieldSet(
            "Text and numbers",
            Row("char", "slug"),
            Row("email", "password"),
            Row("integer", "decimal", "float"),
            "volume",
            "text",
        ),
        FieldSet(
            "Dates",
            Row("date", "time", "date_time"),
            "select_date",
            Row("split", "calendar"),
            "duration",
        ),
        FieldSet(
            "Choices",
            Row("select", "select_multiple"),
            Row(
                Column("radio", "boolean", "null_boolean"),
                Column("checkboxes", "rating"),
            ),
        ),
        FieldSet("Files and rich text", "file", "html", "json"),
    )


class CheckoutForm(Form):
    """Rows of different width."""

    first_name = forms.CharField()
    last_name = forms.CharField()
    company = forms.CharField(required=False)
    address = forms.CharField()
    city = forms.CharField()
    zip_code = forms.CharField(max_length=10)
    country = forms.ChoiceField(choices=COUNTRIES)
    delivery = forms.ChoiceField(
        choices=[("courier", "Courier"), ("pickup", "Pick up at the store")],
        widget=forms.RadioSelect,
        initial="courier",
    )

    layout = Layout(
        Row("first_name", "last_name"),
        "company",
        FieldSet(
            "Shipping",
            "address",
            Row(
                Span("city", desktop=5, tablet=4, mobile=4),
                Span("zip_code", desktop=3, tablet=4, mobile=4),
                Span("country", desktop=4, tablet=8, mobile=4),
            ),
            "delivery",
        ),
    )


validate_us_zip = RegexValidator(
    r"^[0-9]{5}(?:-[0-9]{4})?\Z", "Enter a ZIP code like 02139 or 02139-1234."
)


class AddressForm(Form):
    street = forms.CharField(label="Street address")
    unit = forms.CharField(label="Apt. or suite", required=False)
    city = forms.CharField()
    state = forms.CharField()
    zip_code = forms.CharField(
        label="ZIP code", help_text="Five digits or ZIP+4", validators=[validate_us_zip]
    )

    layout = Layout("street", "unit", Row("city", "state", "zip_code"))


SAMPLE_ADDRESS = {
    "street": "17 Demo Lane",
    "city": "Cambridge",
    "state": "Massachusetts",
    "zip_code": "02139",
}


class PersonForm(forms.Form):
    username = forms.CharField(initial="sam.rivera")
    first_name = forms.CharField(initial="Sam")
    last_name = forms.CharField(initial="Rivera")


class ProfileForm(Form, PersonForm):
    """A festival volunteer's profile with contact details and team memberships."""

    email = forms.EmailField(initial="sam.rivera@example.org")
    phone = forms.CharField(initial="+1 617 555 0142")
    preferred_contact = forms.ChoiceField(
        label="Preferred contact method",
        choices=[("email", "Email"), ("phone", "Phone"), ("mail", "Mail")],
        widget=forms.RadioSelect(attrs={"orientation": "horizontal"}),
        initial="email",
    )
    address = FormField(AddressForm, label="US mailing address", initial=SAMPLE_ADDRESS)
    teams = forms.MultipleChoiceField(
        label="Festival teams",
        choices=[
            ("artists", "Artist hospitality"),
            ("tickets", "Box office"),
            ("camping", "Campground"),
            ("kids", "Children’s workshops"),
            ("food", "Food stalls"),
            ("photos", "Photography"),
            ("production", "Sound and lighting"),
            ("stage", "Stage crew"),
            ("transport", "Transport"),
            ("welcome", "Welcome desk"),
        ],
        initial=["artists", "welcome"],
        widget=forms.SelectMultiple(attrs={"tag": "material-transfer", "size": 5}),
        help_text="Use the arrow keys to highlight a team and Enter to move it between lists.",
        required=False,
    )
    emergency_name = forms.CharField(label="Name", required=False)
    emergency_phone = forms.CharField(label="Phone", required=False)
    layout = Layout(
        "username",
        Row("first_name", "last_name"),
        FieldSet(
            "Contact details",
            Row("email", "phone"),
            "preferred_contact",
            "address",
            collapsed=True,
        ),
        FieldSet(
            "Emergency contact",
            Row("emergency_name", "emergency_phone"),
            collapsed=True,
        ),
        "teams",
    )


class EmailForm(Form):
    email = forms.EmailField()
    description = forms.CharField(required=False)


class BaseEmailFormSet(forms.BaseFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        seen = set()
        for form in self.forms:
            data = form.cleaned_data
            if not data or data.get("DELETE"):
                continue
            email = data["email"].casefold()
            if email in seen:
                raise forms.ValidationError("Enter each email address only once.")
            seen.add(email)


class CityChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, city):
        return city.name


class SignupAddressForm(ModelForm):
    country = forms.ModelChoiceField(
        queryset=Country.objects.filter(cities__isnull=False).distinct(),
        widget=AjaxModelSelect(
            lookups=["name__istartswith", "code__iexact"], attrs={"clearable": True}
        ),
    )
    city = CityChoiceField(
        queryset=City.objects.all(),
        widget=DependentModelSelect(
            depends_on="country",
            queryset=lambda country: City.objects.filter(country=country),
        ),
    )
    layout = Layout("country", "city", "street", "unit", "state", "zip_code")

    class Meta:
        model = Address
        fields = ["country", "city", "street", "unit", "state", "zip_code"]

    def clean_zip_code(self):
        code = self.cleaned_data["zip_code"]
        country = self.cleaned_data.get("country")
        if country and country.code == "US":
            validate_us_zip(code)
        return code


class SignupForm(ModelForm, PersonForm):
    """Email rows and address cards with independent formsets."""

    date_of_birth = forms.DateField(initial="1991-05-12")
    emails = FormSetField(
        forms.formset_factory(
            EmailForm,
            formset=BaseEmailFormSet,
            extra=1,
            can_delete=True,
            can_order=True,
        ),
        initial=[{"email": "sam@example.org", "description": "Personal"}],
    )
    addresses = InlineFormSetField(
        model=Address, form=SignupAddressForm, extra=2, can_order=True
    )
    layout = Layout(
        "username",
        Row("first_name", "last_name", "date_of_birth"),
        Tabs("emails", FormSet("addresses", card_desktop=6)),
    )

    class Meta:
        model = get_user_model()
        fields = ["username", "first_name", "last_name"]


class ContactForm(Form):
    name = forms.CharField()
    phone = forms.CharField()


class QuestionnaireForm(Form):
    """Volunteer registration for a fictional music festival."""

    name = forms.CharField(label="Full name")
    email = forms.EmailField()
    phone = forms.CharField(required=False)
    days = forms.MultipleChoiceField(
        label="Available days",
        choices=[("sat", "Saturday"), ("sun", "Sunday")],
        initial=["sat"],
        widget=forms.CheckboxSelectMultiple,
    )
    roles = forms.MultipleChoiceField(
        label="Volunteer roles",
        choices=[
            ("welcome", "Welcome desk"),
            ("stage", "Stage crew"),
            ("artists", "Artist support"),
            ("food", "Food stalls"),
            ("kids", "Children’s workshops"),
            ("photos", "Photography"),
            ("cleanup", "Cleanup crew"),
        ],
        widget=forms.CheckboxSelectMultiple(attrs={"columns": 3}),
    )
    equipment = forms.MultipleChoiceField(
        label="Equipment you can bring",
        choices=[
            ("tent", "A canopy for the outdoor welcome desk"),
            ("table", "A folding table"),
            ("cart", "A cart for moving instruments between stages"),
            ("chairs", "Folding chairs"),
            ("lights", "Battery-powered lights for the evening shows"),
        ],
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={"columns": 2}),
    )
    contacts = FormSetField(
        forms.formset_factory(ContactForm, extra=1, can_delete=True),
        label="Emergency contacts",
    )

    layout = Layout(
        FieldSet(
            "Willow Creek Music Festival",
            Row(Column("name", Row("email", "phone"), desktop=8), "days"),
        ),
        "roles",
        "equipment",
        "contacts",
    )


class ItemForm(Form):
    product = forms.CharField()
    price = forms.DecimalField(decimal_places=2, max_digits=8, initial=10)
    quantity = forms.IntegerField(validators=[MinValueValidator(1)], initial=1)


class OrderForm(Form):
    """An order with a running total across its line items."""

    customer = forms.CharField()
    items = FormSetField(
        forms.formset_factory(ItemForm, extra=2, can_delete=True, max_num=5)
    )
    total = forms.DecimalField(
        widget=TotalCounterWidget(expression="sum(items.price*items.quantity)", round=2)
    )


class HireItems(FormSetPermissionsMixin, forms.BaseFormSet):
    """Staff can remove confirmed bookings. Anyone can discard an extra line."""

    def has_delete_permission(self, item):
        return self.request.user.is_staff


class TabularOrderForm(OrderForm):
    """Equipment hire for the festival, with editable line items."""

    customer = forms.CharField(initial="Willow Creek Music Festival")
    items = FormSetField(
        forms.formset_factory(
            ItemForm,
            formset=HireItems,
            extra=0,
            can_order=True,
            can_delete=True,
            min_num=1,
            validate_min=True,
            max_num=20,
            validate_max=True,
        ),
        kwargs=lambda form: {"request": form.request},
        initial=[
            {"product": "Stage barrier, 2 m", "price": "12.50", "quantity": 12},
            {"product": "Folding table, 180 cm", "price": "8.00", "quantity": 6},
            {"product": "Stacking chair", "price": "2.50", "quantity": 40},
            {"product": "Canopy for the welcome desk", "price": "65.00", "quantity": 1},
        ],
    )
    layout = Layout(Row(Span("customer", desktop=8), "total"), TabularFormSet("items"))

    def __init__(self, *args, request, **kwargs):
        self.request = request
        super().__init__(*args, **kwargs)


class TopicForm(forms.ModelForm):
    layout = Layout(
        Row(
            Span("subject", desktop=7, tablet=8, mobile=4),
            Span("presenter", desktop=3, tablet=5, mobile=2),
            Span("minutes", desktop=2, tablet=3, mobile=2),
        )
    )

    class Meta:
        model = Topic
        fields = ["subject", "presenter", "minutes"]
        widgets = {"subject": forms.Textarea(attrs={"rows": 1, "auto-resize": True})}


class TopicFormSet(forms.BaseInlineFormSet):
    """Keep the order of this meeting's topics, including newly added ones."""

    def add_fields(self, form, index):
        super().add_fields(form, index)
        form.fields["id"].queryset = self.get_queryset()

    def clean(self):
        super().clean()
        # All existing topics must occur exactly once, even those marked
        # for deletion. New rows never supply their own ID.
        expected = {topic.pk for topic in self.get_queryset()}
        submitted = [form.instance.pk for form in self.initial_forms]
        if (
            len(submitted) != len(expected)
            or set(submitted) != expected
            or any(form["id"].data for form in self.extra_forms)
        ):
            raise forms.ValidationError(
                "The topics have changed. Reload the agenda and try again."
            )

    def save(self, commit=True):
        changed = super().save(commit=commit)
        if commit:
            # New topics now have IDs. ordered_forms omits deleted and blank rows.
            self.instance.set_topic_order(
                [form.instance.pk for form in self.ordered_forms]
            )
        return changed


class RescheduleForm(Form):
    new_start = forms.DateTimeField(
        label="New start time", widget=forms.DateTimeInput(format="%Y-%m-%d %H:%M")
    )

    def __init__(self, *args, meetings, **kwargs):
        super().__init__(*args, **kwargs)
        self.meetings = meetings

    def clean_new_start(self):
        new_start = self.cleaned_data["new_start"]
        self.starts = [new_start]
        if len(self.meetings) > 1:
            shift = new_start - self.meetings[0].starts_at
            try:
                self.starts = [meeting.starts_at + shift for meeting in self.meetings]
            except OverflowError:
                raise forms.ValidationError(
                    "Choose an earlier start time for the group."
                )
        return new_start

    def save(self):
        """Move the first meeting and keep the gaps between scheduled meetings."""
        for meeting, start in zip(self.meetings, self.starts):
            meeting.starts_at = start
        if len(self.meetings) == 1:
            self.meetings[0].save(update_fields=["starts_at"])
        else:
            Agenda.objects.bulk_update(self.meetings, ["starts_at"])


class AgendaForm(ModelForm):
    topics = InlineFormSetField(
        model=Topic, form=TopicForm, formset=TopicFormSet, can_order=True, extra=0
    )
    total_minutes = forms.IntegerField(
        required=False, widget=TotalCounterWidget(expression="sum(topics.minutes)")
    )
    details = Row(
        Span("meeting", desktop=6, tablet=8, mobile=4),
        Span("starts_at", desktop=4, tablet=5, mobile=4),
        Span("total_minutes", desktop=2, tablet=3, mobile=4),
    )
    layout = Layout(details, FormSet("topics"))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance._state.adding:
            self.fields["meeting"].help_text = self.instance.get_status_display()
            self.fields["starts_at"].help_text = (
                "Save edits before using the Actions menu."
            )
            if self.instance.review_note:
                self.layout = Layout(
                    self.details, Value("review_note"), FormSet("topics")
                )

    class Meta:
        model = Agenda
        fields = ["meeting", "starts_at"]
        widgets = {"starts_at": forms.DateTimeInput(format="%Y-%m-%d %H:%M")}
