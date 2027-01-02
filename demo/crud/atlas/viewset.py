from django.apps import apps
from django.db import connections
from django.db.models import Case, Count, Prefetch, Sum, When, prefetch_related_objects
from django.urls import NoReverseMatch, path
from django.utils import formats
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from import_export.resources import ModelResource

from material.contrib.history import AdminHistoryMixin
from material.contrib.import_export import ExportViewsetMixin, ImportViewsetMixin
from material.forms import (
    AjaxModelSelect,
    FieldSet,
    Layout,
    Row,
    Value,
)
from material.urls import (
    Application,
    DetailViewMixin,
    DeleteViewMixin,
    ModelViewset,
    ReadonlyModelViewset,
    UpdateViewMixin,
    route,
)
from material.utils import Icon, viewprop
from material.views import Action, Column, ListModelView, NoCountPaginator, display
from material.views.search import get_search_results

from . import models, filters, forms
from .api import AtlasAPI


class AtlasListView(ListModelView):
    """Keep the previews on the continent page compact."""

    def get_paginate_by(self, queryset):
        return 5 if self.table_only else super().get_paginate_by(queryset)

    def get_columns(self):
        return self.table_columns if self.table_only else super().get_columns()


class CityListView(AtlasListView):
    title = None
    table_columns = (
        "name",
        Column(view="country"),
        Column("population", priority=1, formatter="{:,}".format),
    )

    @display(description=_("Country"), ordering="country__name")
    def country(self, city):
        site = getattr(self.request.resolver_match, "site", None)
        try:
            if isinstance(self.viewset.parent, ContinentViewset):
                countries = self.viewset.parent.countries_path.viewset
                url = countries.get_object_url(self.request, city.country)
            else:
                url = site and site.get_absolute_url(self.request, city.country)
        except NoReverseMatch:
            url = None
        if url:
            return format_html('<a href="{}">{}</a>', url, city.country)
        return city.country


class CityViewset(
    AdminHistoryMixin,
    ExportViewsetMixin,
    DetailViewMixin,
    DeleteViewMixin,
    ModelViewset,
):
    """
    A viewset for displaying, editing, deleting, and exporting city instances.

    Attributes:
        icon (Icon): An icon representing the viewset in the UI.
        model (models.City): The model class this viewset works with.
        list_columns (tuple): Columns to display in the list view.
        list_filterset_class: Filters for the city list.
        list_search_fields (list): Fields to provide search capabilities in the list view.
        queryset: The queryset used for list, detail, and other actions, optimized with select_related.
        form_widgets (dict, optional): Custom form widgets to use in forms. Uses AjaxModelSelect for country field to
                                       enable AJAX based selection.

    """

    icon = "location_city"
    model = models.City
    list_view_class = CityListView
    list_columns = ("name", Column(view="country"), "population", "country__code")
    list_filterset_class = filters.CityFilterSet
    list_filter_counts = ("is_capital", "country")
    list_view_kwargs = {"max_show_all": 200, "show_full_result_count": True}
    list_search_fields = ["name"]
    queryset = model._default_manager.select_related("country")
    form_widgets = {"country": AjaxModelSelect(lookups=["name__istartswith"])}
    form_related_fields = ("country",)

    def get_create_form_class(self, request):
        """
        Custom form class that restricts capital city creation to admin users
        """
        from material.forms import ModelForm

        class CityCreateForm(ModelForm):
            class Meta:
                model = self.model
                fields = ["name", "country", "population", "is_capital"]

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                # Only admin users can create capital cities
                if not request.user.is_superuser:
                    self.fields["is_capital"].disabled = True
                    self.fields["is_capital"].help_text = _(
                        "Only administrators can create capital cities"
                    )

        return CityCreateForm


class CityDirectory(CityViewset):
    """Offer a second view of the same cities, filters and actions."""

    def get_list_page_actions(self, request, *actions):
        actions = super().get_list_page_actions(request, *actions)
        if request.resolver_match.url_name == "by_country":
            # Keep the totals visible under the rightmost column.
            for action in actions:
                action.fab = False
        return actions

    @property
    def by_country_path(self):
        options = self.get_list_view_kwargs(
            columns=(
                "name",
                "is_capital",
                Column(
                    "population",
                    priority=1,
                    formatter=lambda value: formats.number_format(
                        value, force_grouping=True
                    ),
                ),
            ),
            title=_("Cities by country"),
            group_by="country",
            groups_collapsed=True,
            group_accordion=True,
            paginate_by_group=True,
            paginate_by=15,
            group_aggregates={"cities": Count("pk"), "population": Sum("population")},
            ordering=("-population",),
        )
        return path(
            "by-country/", self.list_view_class.as_view(**options), name="by_country"
        )


class CountryListView(AtlasListView):
    """Preview the largest cities in each country on the current page."""

    table_columns = ("name", "tld", "independence_day")

    def get_page_data(self, page):
        if self.table_only:
            return super().get_page_data(page)
        user = self.request.user
        cities = self.viewset.cities_path.viewset
        if cities.has_view_permission(user):
            page = list(page)
            countries = [obj for obj in page if self.has_view_permission(user, obj)]
            queryset = (
                cities.get_queryset(self.request)
                if hasattr(cities, "get_queryset")
                else cities.queryset
            )
            prefetch_related_objects(
                countries,
                Prefetch(
                    "cities",
                    queryset=queryset.order_by("-population", "name")[:3],
                    to_attr="largest_cities",
                ),
            )
            for country in countries:
                country.largest_cities = [
                    city
                    for city in country.largest_cities
                    if cities.has_view_permission(user, city)
                ]
        return super().get_page_data(page)


class CountryViewset(DetailViewMixin, DeleteViewMixin, ModelViewset):
    icon = "nature_people"
    list_view_class = CountryListView
    cities_path = route(
        "<int:country_pk>/cities/",
        CityViewset(
            parent_field="country",
            list_columns=("name", Column("population", editable=True), "is_capital"),
            list_paginate_by=10,
            list_filterset_class=None,
            list_filter_fields=("is_capital",),
            list_filter_counts=("is_capital",),
        ),
    )
    update_form_class = forms.CountryForm
    model = models.Country
    list_date_hierarchy = "independence_day"
    list_view_kwargs = {"paginator_class": NoCountPaginator}
    list_columns = (
        "tld",
        Column("name", priority=1),
        "independence_day",
        "continent",
        "became_independent_in_20_century",
        "democratic_status",
    )
    list_filter_fields = (
        "continent",
        "independence_day",
    )
    list_object_link_columns = ("tld", "name")
    queryset = model._default_manager.select_related("continent").order_by("name")

    def get_search_results(self, request, queryset, search_term):
        """Search by country name or by a domain suffix such as .dk."""
        if search_term.startswith("."):
            return queryset.filter(code__iexact=search_term[1:])
        return queryset.filter(name__icontains=search_term)

    @display(description="TLD")
    def tld(self, country):
        return "." + country.code.lower()

    @display(description=_("Became independent in XX century"), boolean=True)
    def became_independent_in_20_century(self, country):
        if country.independence_day:
            return 1900 <= country.independence_day.year <= 2000


class ContinentResource(ModelResource):
    class Meta:
        model = models.Continent
        import_id_fields = ["name"]


class ContinentViewset(
    ImportViewsetMixin, ExportViewsetMixin, DetailViewMixin, ModelViewset
):
    """
    A viewset for displaying and editing continent instances.

    Provides capabilities to list, create, and edit continents along with export and import.

    Attributes:
        icon (Icon): An icon representing the viewset in the UI.
        model (models.Continent): The model class this viewset works with.
        list_columns (tuple): Columns to display in the list view.
        list_filter_fields (tuple): Fields to provide filtering capabilities in the list view.
        create_form_layout (Layout): Defines the layout of the form used for creating a continent.
        form_layout (Layout): Defines the layout of the form used for editing a continent.

    Methods:
        surrounded_oceans: Returns a string listing the names of oceans surrounding a continent.
    """

    icon = "terrain"
    model = models.Continent
    countries_path = route(
        "<material_pk:continent_pk>/countries/",
        CountryViewset(
            parent_field="continent", list_filter_fields=("independence_day",)
        ),
    )
    cities_path = route(
        "<material_pk:continent_pk>/cities/",
        CityViewset(
            parent_field="country__continent",
            list_ordering_fields=("-population",),
            list_filterset_class=None,
            list_filter_fields=("is_capital",),
            list_filter_counts=("is_capital",),
            form_related_fields=(),
        ),
    )
    resource_classes = [ContinentResource]
    list_columns = (
        "name",
        "surrounded_oceans",
        "countries_count",
        "area",
        "population",
    )
    list_filter_fields = ("oceans",)
    update_form_class = forms.ContinentForm
    create_form_layout = Layout(
        "name",
        FieldSet(
            _("Details"),
            "area",
            Row("oceans", "hemisphere"),
            Row("population", "population_density"),
        ),
    )
    form_layout = Layout(
        Row(Value("name"), Value(models.Continent.countries_count)),
        FieldSet(
            _("Details"),
            "area",
            Row("oceans", "hemisphere"),
            Row("population", "population_density"),
        ),
        FieldSet(
            _("Fun facts"),
            Row("largest_country", "biggest_mountain"),
            Row("biggest_city", "longest_river"),
        ),
    )

    @display(description=_("Surrounded oceans"))
    def surrounded_oceans(self, continent):
        return ", ".join(ocean.name for ocean in continent.oceans.all())


class OceanViewset(ExportViewsetMixin, UpdateViewMixin, ReadonlyModelViewset):
    """Editors can update existing atlas entries."""

    icon = "directions_boat"
    model = models.Ocean
    list_columns = (
        "name",
        Column(viewset="map", desktop=2, tablet=2, mobile=1),
        Column("area", priority=1),
    )
    list_filterset_class = filters.OceanFilterSet
    detail_fields = ("area", "map_url", "description")
    update_form_class = forms.OceanForm
    update_form_layout = Layout(Row("area", "slug"), "map_url", "description")

    def map(self, ocean):
        """Local globes projected from Natural Earth land polygons at 1:110m."""
        if ocean.name in ("Arctic", "Atlantic", "Indian", "Pacific", "Southern"):
            return f"atlas/oceans/{ocean.name.lower()}.webp"

    def get_search_results(self, request, queryset, search_term):
        """Search the permitted, filtered oceans. A name match ranks above a mention."""
        if connections[queryset.db].vendor == "postgresql":
            from .postgres import search_oceans

            return search_oceans(queryset, search_term)
        return get_search_results(queryset, ("name", "description"), search_term)

    def get_detail_page_object_actions(self, request, obj, *actions):
        if url := obj.get_absolute_url():
            actions = (
                *actions,
                Action(_("View on site"), url=url, icon=Icon("public")),
            )
        return super().get_detail_page_object_actions(request, obj, *actions)


def ranked_matches(queryset, keys):
    """Keep the first rank of each key and let the scoped queryset drop stale hits."""
    keys = list(dict.fromkeys(keys))
    if not keys:
        return queryset.none()
    # One WHEN per hit is practical for a small catalog like this one.
    rank = Case(*(When(pk=pk, then=i) for i, pk in enumerate(keys)))
    return queryset.filter(pk__in=keys).order_by(rank)


class HaystackOceanViewset(OceanViewset):
    """Reuse the Atlas index for both the list and the export."""

    def get_search_results(self, request, queryset, search_term):
        from haystack.query import SearchQuerySet

        hits = SearchQuerySet().models(queryset.model).auto_query(search_term)
        # Reading hit.object would fetch each row separately and bypass the scope.
        return ranked_matches(queryset, (hit.pk for hit in hits))


class DocumentOceanViewset(OceanViewset):
    """Search the application's existing document, including hits beyond page one."""

    list_paginate_by = 2

    def get_search(self, search_term):
        from .documents import OceanDocument

        return (
            OceanDocument.search()
            .query("multi_match", query=search_term, fields=["name^3", "description"])
            .source(False)
            .params(allow_partial_search_results=False)
        )

    def get_search_results(self, request, queryset, search_term):
        # The unique name breaks score ties across independent page requests.
        search = self.get_search(search_term).sort("_score", "name.raw")
        return ranked_matches(queryset, (hit.meta.id for hit in self.iter_hits(search)))


class ElasticsearchOceanViewset(DocumentOceanViewset):
    def iter_hits(self, search):
        return search.extra(size=2).iterate()


class OpenSearchOceanViewset(DocumentOceanViewset):
    def iter_hits(self, search):
        # scan() otherwise replaces the score and name sort with index order.
        return search.params(size=2, preserve_order=True).scan()


class SeaViewset(DetailViewMixin, DeleteViewMixin, ModelViewset):
    icon = "beach_access"
    model = models.Sea
    list_columns = (
        "name",
        "parent_sea",
        "ocean",
        "sea_area",
    )
    list_filterset_class = filters.SeaFilterSet
    form_related_fields = ("basin_countries",)
    form_layout = Layout(
        "ocean",
        Row("name", "parent"),
        Row("area", "avg_depth", "max_depth"),
        "basin_countries",
    )
    form_class = forms.SeaForm

    def parent_sea(self, sea):
        return sea.parent

    @display(
        description=_("Area"), ordering="area", empty_value="—", column_type="numeric"
    )
    def sea_area(self, sea):
        return None if sea.area == 0 else sea.area

    def get_queryset(self, request):
        return self.model._default_manager.select_related("ocean", "parent")

    # @property
    # def list_filterset_initial(self):
    #     ocean = models.Ocean.objects.filter(name="Atlantic").first()
    #     if ocean:
    #         return {"ocean": ocean.pk}
    #     return None


def ocean_viewset():
    if apps.is_installed("django_opensearch_dsl"):
        return OpenSearchOceanViewset()
    if apps.is_installed("django_elasticsearch_dsl"):
        return ElasticsearchOceanViewset()
    if apps.is_installed("haystack"):
        return HaystackOceanViewset()
    return OceanViewset()


class AtlasApp(Application):
    title = "CRUD sample"
    icon = "extension"
    app_name = "atlas"
    permission = "atlas.can_view_city"

    @viewprop
    def viewsets(self):
        # Each demo site needs its own nested country and city routes.
        return [
            CityDirectory(),
            ContinentViewset(),
            CountryViewset(),
            ocean_viewset(),
            SeaViewset(),
            AtlasAPI(),
        ]
