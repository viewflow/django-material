from io import StringIO

from django import forms
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import SystemCheckError
from django.db.models import Count, F
from django.test import SimpleTestCase, override_settings
from django.urls import include, path

from demo.crud.atlas.models import City, Country, Ocean, Sea
from material.forms import (
    AjaxModelSelect,
    DependentModelSelect,
    FormSet,
    FormSetField,
    InlineFormSetField,
    Layout,
    ModelForm,
    Row,
    SlugInput,
    TabularFormSet,
    Value,
)
from material.urls import ModelViewset, ReadonlyModelViewset, Viewset, route
from material.views import Column, ListModelView


class ViewsetChecksTests(SimpleTestCase):
    """SimpleTestCase also forbids evaluating any of the configured querysets."""

    def mount(self, viewset):
        patterns, _, _ = viewset.urls

        class URLs:
            urlpatterns = [
                path("first/", include((patterns, "first"))),
                path("second/", include((patterns, "second"))),
            ]

        self.enterContext(override_settings(ROOT_URLCONF=URLs))

    def check(self, *apps):
        call_command(
            "check", *apps, tags=["urls"], stdout=StringIO(), stderr=StringIO()
        )

    def errors(self, viewset):
        self.mount(viewset)
        with self.assertRaises(SystemCheckError) as exc:
            self.check()
        return str(exc.exception)

    @override_settings(ROOT_URLCONF="demo.urls")
    def test_demo(self):
        call_command("check", stdout=StringIO(), stderr=StringIO())

    @override_settings(
        INSTALLED_APPS=[
            app for app in settings.INSTALLED_APPS if app != "django.contrib.admin"
        ]
    )
    def test_no_admin_or_registration_required(self):
        errors = self.errors(ModelViewset(model=Ocean, list_columns=["missing"]))
        self.assertIn("material.E001", errors)

    def test_group_key_must_be_single_valued(self):
        errors = self.errors(ModelViewset(model=Country, list_group_by="cities"))
        self.assertIn("material.E003", errors)
        self.assertIn("list_group_by", errors)

    def test_nested_list_names_the_setting_and_value_once(self):
        class Cities(ModelViewset):
            model = City
            list_columns = ("name", "populaton")
            list_object_link_columns = ("country",)
            list_search_fields = ("country__cod__iexact",)
            list_filter_fields = ("country__continet",)
            list_ordering_fields = ("-country__titel",)
            list_date_hierarchy = "population"

        class Atlas(Viewset):
            cities_path = route("<int:country>/cities/", Cities())

        errors = self.errors(Atlas())
        for code, setting, name in (
            ("E001", "list_columns", "populaton"),
            ("E002", "list_object_link_columns", "country"),
            ("E003", "list_search_fields", "country__cod__iexact"),
            ("E003", "list_filter_fields", "country__continet"),
            ("E003", "list_ordering_fields", "-country__titel"),
            ("E003", "list_date_hierarchy", "population"),
        ):
            with self.subTest(setting=setting):
                self.assertEqual(
                    errors.count(
                        f"Cities (atlas.City): (material.{code}) {setting} refers to {name!r}."
                    ),
                    1,
                    errors,
                )
        self.check("auth")

    def test_editable_columns_must_be_writable_unlinked_model_fields(self):
        errors = self.errors(
            ModelViewset(
                model=City,
                list_columns=("name", "id", "country__code", "population"),
                list_editable=("name", "id", "country__code", "country", "population"),
            )
        )
        for field in ("name", "id", "country__code", "country"):
            self.assertIn(f"(material.E008) list_editable refers to {field!r}", errors)
        self.assertNotIn("'population'", errors)

    def test_detail_fields_must_name_fields_on_the_model(self):
        class Countries(ReadonlyModelViewset):
            model = Country
            detail_fields = ("name", "populaton")

        errors = self.errors(Countries())
        self.assertIn("material.E009", errors)
        self.assertIn("detail_fields", errors)
        self.assertIn("populaton", errors)

    def test_detail_fields_reject_a_bare_string(self):
        errors = self.errors(ReadonlyModelViewset(model=City, detail_fields="name"))
        self.assertIn("material.E009", errors)
        self.assertIn("list or tuple", errors)

    def test_form_conflicts_widgets_and_formset_references(self):
        class Oceans(ModelViewset):
            model = Ocean
            form_layout = Layout(
                Row("name", Value("name")), "slug", "size", FormSet("seas")
            )
            form_widgets = {"slug": SlugInput("titel"), "other": forms.TextInput}

        errors = self.errors(Oceans())
        for code, setting, name in (
            ("E004", "form_layout", "size"),
            ("E005", "form_layout", "name"),
            ("E006", "form_widgets", "other"),
            ("E006", "form_widgets.slug.sources", "titel"),
            ("E007", "form_layout", "seas"),
        ):
            self.assertEqual(
                errors.count(f"(material.{code}) {setting} refers to {name!r}."),
                1,
                errors,
            )

    def test_related_columns_require_a_single_value_per_row(self):
        valid = ("country__code", "country__continent__area", "continent__name")
        invalid = ("country__bad", "name__length", "country__cities__name")
        errors = self.errors(
            ModelViewset(
                model=City, list_columns=valid + invalid, list_object_link_columns=valid
            )
        )
        self.assertEqual(errors.count("material.E001"), len(invalid))
        self.assertNotIn("material.E002", errors)
        for name in invalid:
            self.assertIn(f"list_columns refers to {name!r}", errors)

    def test_explicit_columns_check_the_chosen_source_and_key(self):
        errors = self.errors(
            ModelViewset(
                model=City,
                list_columns=[
                    Column("title", field="name"),
                    Column("broken", field="country__unknown"),
                    Column(view="country"),
                    Column("population", field="name", editable=True),
                ],
                list_object_link_columns=["title"],
            )
        )
        self.assertIn("unknown or multi-valued field 'country__unknown'", errors)
        self.assertIn("unknown view attribute 'country'", errors)
        self.assertIn("material.E008", errors)
        self.assertNotIn("material.E002", errors)

    def test_invalid_inline_and_related_widget(self):
        class OceanForm(ModelForm):
            seas = InlineFormSetField(model=Sea, fk_name="wrong", fields=["name"])
            layout = Layout("name", TabularFormSet("seas"))

            class Meta:
                model = Ocean
                fields = ["name"]

        errors = self.errors(ModelViewset(model=Ocean, update_form_class=OceanForm))
        self.assertIn("(material.E007) OceanForm refers to 'seas'", errors)
        self.assertIn("wrong", errors)
        errors = self.errors(
            ModelViewset(
                model=Sea,
                create_form_widgets={
                    "ocean": AjaxModelSelect(lookups=["naem__startswith"]),
                    "parent": DependentModelSelect(
                        depends_on="ocan", queryset=lambda _: Sea.objects.all()
                    ),
                },
            )
        )
        self.assertIn(
            "create_form_widgets.ocean.lookups refers to 'naem__startswith'", errors
        )
        self.assertIn("create_form_widgets.parent.depends_on refers to 'ocan'", errors)

    def test_static_form_fields_and_formset_classes(self):
        class OceanForm(ModelForm):
            extra = forms.CharField()
            ages = FormSetField(forms.Form)
            seas = InlineFormSetField(parent_model="Ocean", model=Sea, fields=["name"])
            layout = Layout("name", "extra", "extra", "slugg", TabularFormSet("ages"))

            class Meta:
                model = Ocean
                fields = ["name"]

        errors = self.errors(ModelViewset(model=Ocean, form_class=OceanForm))
        self.assertIn("material.E004) OceanForm.layout refers to 'slugg'", errors)
        self.assertIn("material.E005) OceanForm.layout refers to 'extra'", errors)
        self.assertIn("material.E007) OceanForm refers to 'ages'", errors)
        self.assertIn("material.E007) OceanForm refers to 'seas'", errors)

    def test_runtime_form_fields_and_different_create_and_update_fields(self):
        class DynamicForm(ModelForm):
            layout = Layout("name", "request_field")

            def __init__(self, *args, **kwargs):
                raise AssertionError

            class Meta:
                model = Ocean
                fields = ["name"]

        self.mount(
            ModelViewset(
                model=Ocean,
                create_form_class=DynamicForm,
                update_form_layout=Layout(Value("name"), "area"),
                form_widgets={"name": forms.TextInput},
            )
        )
        self.check()

    def test_computed_values_annotations_related_fields_and_lookups(self):
        class OceansList(ListModelView):
            def calculated(self, obj):
                raise AssertionError

        class Oceans(ModelViewset):
            model = Ocean
            queryset = Ocean.objects.annotate(sea_count=Count("seas"))
            list_view_class = OceansList
            list_columns = ("__str__", "formatted_area", "calculated", "custom")
            list_object_link_columns = ("custom",)
            list_ordering_fields = ("-sea_count", F("area").asc())
            list_search_fields = ("=pk", "^seas__name", "seas__area__exact")
            list_filter_fields = {"seas__name": ["icontains"]}
            form_layout = Layout(Value(lambda obj: obj.area), "slug", "name")
            form_widgets = {"slug": SlugInput("name")}

            @property
            def custom(self):
                raise AssertionError

        self.mount(Oceans())
        self.check()

    def test_column_checks_leave_request_dependent_links_to_the_view(self):
        class Cities(ListModelView):
            @property
            def object_link_columns(self):
                raise AssertionError

        self.mount(
            ModelViewset(
                model=City,
                list_view_class=Cities,
                list_columns=("name", Column("population", editable=True)),
            )
        )
        self.check()

    def test_dynamic_configuration_is_not_called_or_guessed(self):
        class DynamicList(ListModelView):
            def get_columns(self):
                raise AssertionError

        class Countries(ModelViewset):
            model = Country
            list_view_class = DynamicList
            list_object_link_columns = ("runtime_column",)
            list_ordering_fields = ("score",)
            list_search_fields = ("index_field",)
            form_layout = Layout("runtime_field")

            def get_search_results(self, request, queryset, term):
                raise AssertionError

            def get_queryset(self, request):
                raise AssertionError

            def get_form_class(self, request):
                raise AssertionError

        self.mount(Countries())
        self.check()
