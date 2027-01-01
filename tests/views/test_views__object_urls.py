import uuid
from unittest.mock import patch
from urllib.parse import urlencode

from django.contrib.auth.models import Group, User
from django.contrib.messages import get_messages
from django.db import models
from django.template import RequestContext, Template
from django.test import TestCase, override_settings
from django.urls import include, path, reverse

from material.urls import (
    DeleteViewMixin,
    DetailViewMixin,
    ModelViewset,
    ReadonlyModelViewset,
    Site,
    route,
)


class Product(models.Model):
    code = models.CharField(max_length=64, primary_key=True)
    name = models.CharField(max_length=64)

    def __str__(self):
        return self.name


class Parcel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    product = models.ForeignKey(Product, on_delete=models.CASCADE)


class ProductViewset(DetailViewMixin, DeleteViewMixin, ModelViewset):
    model = Product
    list_ordering_fields = ["code"]


class PersonalViewset(ProductViewset):
    def reverse(self, viewname, args=None, kwargs=None, current_app=None):
        url = super().reverse(
            viewname, args=args, kwargs=kwargs, current_app=current_app
        )
        if viewname == "detail" and kwargs == {"shelf": 7, "pk": "ABC"}:
            return f"{url}?source=catalog"
        return url


class StockViewset(ProductViewset):
    def get_route_kwargs(self, match, /, **kwargs):
        if "pk" in kwargs:
            kwargs.setdefault("shop", "main")
        return super().get_route_kwargs(match, **kwargs)


class EntryViewset(ProductViewset):
    form_save_actions = ("continue", "add_another", "save_as_new")

    def has_add_permission(self, user):
        return not Product.objects.filter(code="last").exists()

    def has_change_permission(self, user, obj=None):
        return obj is None or obj.name not in ("Published", "Archived")

    def has_view_permission(self, user, obj=None):
        return obj is None or obj.name != "Archived"


class Catalog(Site):
    entry_path = route("entry/<int:shelf>/", EntryViewset(app_name="entry"))
    stock_path = route("stock/<str:shop>/", StockViewset(app_name="stock"))
    personal_path = route("personal/<int:shelf>/", PersonalViewset(app_name="personal"))
    shelf_path = route(
        "shops/<str:shop>/<int:shelf>/", ProductViewset(app_name="shelf")
    )
    parcels_path = route(
        "shops/<str:shop>/<int:shelf>/parcels/",
        ReadonlyModelViewset(model=Parcel, list_filter_fields=["product"]),
    )
    viewsets = [
        ProductViewset(),
        ReadonlyModelViewset(model=Group),
    ]


catalog = Catalog()
urlpatterns = [path("", catalog.urls)]


@override_settings(ROOT_URLCONF=__name__)
class ObjectURLTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser("admin"))

    def test_model_from_another_app_under_a_namespaced_include(self):
        products = ModelViewset(model=Product)
        public = ReadonlyModelViewset(model=Product)

        class UI:
            app_name = "ui"
            urlpatterns = [path("products/", products.urls)]

        class URLs:
            urlpatterns = [
                path("catalog/", public.urls),
                path("staff/", include(UI, namespace="backoffice")),
            ]

        with self.settings(ROOT_URLCONF=URLs):
            root = "/staff/products/"
            self.assertContains(self.client.get(root), f'href="{root}add/"')
            self.assertEqual(products.reverse("add"), root + "add/")
            self.assertContains(self.client.get(root + "add/"), f'href="{root}"')
            saved = self.client.post(root + "add/", {"code": "AB", "name": "Lens"})
            self.assertRedirects(saved, root)
            self.assertContains(self.client.get(root), f'href="{root}AB/change/"')
            self.assertContains(
                self.client.get("/catalog/"), 'href="/catalog/AB/detail/"'
            )

    def test_links_and_selection_values(self):
        codes = [
            "SKU_2F144",
            "SKU/144",
            "ID_3A12",
            "ID:12",
            "品 番",
            "A/../B",
            "20%?#",
            "action",
            "~action",
            ".",
            "..",
            "~SKU_2F144",
            "A\\B",
        ]
        for code in codes:
            Product.objects.create(code=code, name=code)
        listing = self.client.get("/product/")
        for code in codes:
            with self.subTest(code=code):
                detail = reverse("product:detail", args=[code])
                change = reverse("product:change", kwargs={"pk": code})
                delete = reverse("product:delete", args=[code])
                self.assertContains(listing, f'href="{detail}"')
                self.assertContains(listing, f'<material-checkbox value="{code}"')
                self.assertRegex(detail, r"^/product/[^/]+/detail/$")
                self.assertNotIn(detail.split("/")[2], (".", ".."))
                for url in (detail, change, delete):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.context["object"].pk, code)
                    if url == detail:
                        self.assertContains(response, f'href="{change}"')
                    else:
                        self.assertContains(response, f'href="{detail}"')
                    if url != delete:
                        self.assertContains(response, f'data-href="{delete}"')

    def test_delete_only_the_selected_key(self):
        literal = Product.objects.create(code="SKU_2F144", name="literal")
        other = Product.objects.create(code="SKU/144", name="other")
        self.assertEqual(
            reverse("product:delete", args=[literal.pk]), "/product/SKU_2F144/delete/"
        )
        self.client.post("/product/SKU_2F144/delete/")
        self.assertEqual(Product.objects.get(), other)

    def test_bulk_action_uses_raw_keys(self):
        selected = Product.objects.create(code="SKU/144", name="Selected")
        other = Product.objects.create(code="SKU_2F144", name="Other")
        url = reverse("product:bulk_delete")
        response = self.client.post(url, {"pk": [selected.pk]})
        self.assertContains(response, 'value="SKU/144"')
        self.client.post(url, {"pk": [selected.pk], "_confirm": "1"})
        self.assertEqual(Product.objects.get(), other)

    def test_related_link_and_typed_keys(self):
        product = Product.objects.create(code="SKU/144", name="Related")
        parcel = Parcel.objects.create(product=product)
        group = Group.objects.create(name="Staff")
        self.assertEqual(
            reverse("group:detail", args=[group.pk]), f"/group/{group.pk}/detail/"
        )
        self.assertEqual(
            self.client.get(f"/group/{group.pk}/detail/").context["object"], group
        )
        url = reverse("parcel:detail", args=["A_2F", 7, parcel.pk])
        self.assertEqual(url, f"/shops/A_2F/7/parcels/{parcel.pk}/detail/")
        response = self.client.get(url)
        self.assertEqual(response.context["object"], parcel)
        link = reverse("product:detail", args=[product.pk])
        self.assertContains(response, f'href="{link}">Related</a>')
        self.assertEqual(self.client.get(link).context["object"], product)

    def test_nested_related_list_uses_the_raw_key_as_a_filter(self):
        product = Product.objects.create(code="SKU/144", name="Related")
        Parcel.objects.create(product=product)
        detail = reverse("shelf:detail", args=["A_2F", 7, product.pk])
        self.assertContains(
            self.client.get(detail), 'href="/shops/A_2F/7/parcels/?product=SKU%2F144"'
        )

    def test_save_redirect_and_message(self):
        code = "新品 10%/SKU_2F144"
        detail = reverse("product:detail", args=[code])
        for url in ("/product/add/", reverse("product:change", args=[code])):
            with self.subTest(url=url):
                with self.captureOnCommitCallbacks(execute=True):
                    response = self.client.post(url, {"code": code, "name": "New"})
                self.assertRedirects(response, detail)
                (message,) = get_messages(response.wsgi_request)
                self.assertIn(f'href="{detail}"', str(message))

    def test_nested_actions_and_redirects(self):
        root = "/shops/A_2F/7/"
        product = Product.objects.create(code="A/B", name="First")
        detail = reverse("shelf:detail", args=["A_2F", 7, product.pk])
        change = reverse("shelf:change", args=["A_2F", 7, product.pk])
        delete = reverse("shelf:delete", args=["A_2F", 7, product.pk])
        listing = self.client.get(root)
        self.assertContains(listing, f'href="{root}add/"')
        self.assertContains(listing, f'href="{detail}"')
        self.assertContains(listing, f'data-action="{root}action/delete/?')
        self.assertContains(self.client.get(detail), f'href="{change}"')
        form = self.client.get(change)
        self.assertContains(form, f'href="{detail}"')
        self.assertContains(form, f'data-href="{delete}"')
        response = self.client.post(change, {"code": product.code, "name": "Second"})
        self.assertRedirects(response, detail)
        product.refresh_from_db()
        self.assertEqual(product.name, "Second")
        self.assertRedirects(self.client.post(delete), root)

    def test_reverse_override_applies_to_list_form_and_redirect(self):
        Product.objects.create(code="ABC", name="First")
        detail = "/personal/7/ABC/detail/?source=catalog"
        change = "/personal/7/ABC/change/"
        self.assertContains(self.client.get("/personal/7/"), f'href="{detail}"')
        self.assertContains(self.client.get(change), f'href="{detail}"')
        response = self.client.post(change, {"code": "ABC", "name": "Second"})
        self.assertRedirects(response, detail)

    def test_save_actions_use_the_saved_key_and_enclosing_route(self):
        add = "/entry/7/add/"
        change = reverse("entry:change", args=[7, "A/B"])
        data = {"code": "A/B", "name": "First", "_list_query": "_search=A"}
        form = self.client.get(add)
        self.assertContains(form, "<material-split-button", count=1)
        self.assertContains(form, 'data-submit-name="_continue"')
        self.assertContains(form, 'data-submit-name="_addanother"')
        self.assertRedirects(self.client.post(add, {**data, "_continue": "1"}), change)
        data["name"] = "Second"
        self.assertRedirects(
            self.client.post(change, {**data, "_continue": "1"}), change
        )
        self.assertRedirects(
            self.client.post(change, {**data, "_addanother": "1"}), add
        )
        self.assertEqual(Product.objects.get().name, "Second")
        self.assertRedirects(
            self.client.post(change, data), reverse("entry:detail", args=[7, "A/B"])
        )

    def test_save_as_new_checks_the_source_and_redirects_with_the_new_key(self):
        Product.objects.create(code="A/B", name="Published")
        source = reverse("entry:change", args=[7, "A/B"])
        data = {"_saveasnew": "1", "code": "A/B", "name": "Draft"}
        # The source is readable, but cannot be edited.
        self.assertEqual(self.client.post(source, data).status_code, 200)
        self.assertEqual(Product.objects.get().name, "Published")
        data["code"] = "C/D"
        self.assertRedirects(
            self.client.post(source, data), reverse("entry:detail", args=[7, "C/D"])
        )
        self.assertEqual(Product.objects.get(pk="A/B").name, "Published")
        self.assertEqual(Product.objects.get(pk="C/D").name, "Draft")

    def test_save_actions_are_opt_in(self):
        add = "/product/add/"
        form = self.client.get(add)
        self.assertNotContains(form, 'form="mf-form"')
        self.assertNotContains(form, "<material-split-button")
        self.assertContains(form, '<material-button size="m">Save</material-button>')
        response = self.client.post(
            add, {"name": "First", "code": "ABC", "_continue": "1"}
        )
        self.assertRedirects(response, "/product/ABC/detail/")

    def test_cancel_returns_to_the_object_or_to_the_list(self):
        Product.objects.create(code="ABC", name="First")

        def cancel(response):
            form = response.content.decode().partition("<form method")[2]
            button = form.partition(">Cancel<")[0].rpartition("<material-button")[2]
            return button.partition('href="')[2].partition('"')[0]

        change = "/product/ABC/change/"
        self.assertEqual(cancel(self.client.get("/product/add/")), "/product/")
        self.assertEqual(cancel(self.client.get(change)), "/product/ABC/detail/")
        response = self.client.post(change, {"code": "", "name": "First"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(cancel(response), "/product/ABC/detail/")
        with patch.object(ProductViewset, "has_view_permission", return_value=False):
            self.assertEqual(cancel(self.client.get(change)), "/product/")

        class WithoutDetail:
            urlpatterns = [path("plain/", ModelViewset(model=Product).urls)]

        with self.settings(ROOT_URLCONF=WithoutDetail):
            self.assertEqual(cancel(self.client.get("/plain/ABC/change/")), "/plain/")

    def test_save_on_top_uses_one_form_and_only_on_add_and_change(self):
        Product.objects.create(code="ABC", name="Lens")
        with patch.object(ProductViewset, "save_on_top", True):
            for url in ("/product/add/", "/product/ABC/change/"):
                with self.subTest(url=url):
                    response = self.client.get(url)
                    self.assertContains(response, 'id="mf-form"', count=1)
                    self.assertContains(
                        response,
                        '<material-button form="mf-form">Save</material-button>',
                    )
                    self.assertContains(
                        response, '<material-button size="m">Save</material-button>'
                    )
            self.assertNotContains(
                self.client.get("/product/ABC/delete/"), 'form="mf-form"'
            )

    def test_both_save_menus_use_the_same_permissions(self):
        Product.objects.create(code="last", name="Draft")
        with patch.object(EntryViewset, "save_on_top", True):
            response = self.client.get("/entry/7/last/change/")
        self.assertContains(response, "<material-split-button", count=2)
        self.assertContains(response, 'data-submit-name="_continue"', count=2)
        self.assertNotContains(response, 'data-submit-name="_addanother"')
        self.assertNotContains(response, 'data-submit-name="_saveasnew"')

    def test_default_save_keeps_the_custom_destination_for_an_add_only_user(self):
        add = "/entry/7/add/"
        with patch.object(EntryViewset, "has_change_permission", return_value=False):
            form = self.client.get(add)
            self.assertNotContains(form, 'data-submit-name="_continue"')
            self.assertContains(form, 'data-submit-name="_addanother"')
            with patch.object(
                EntryViewset, "get_success_url", return_value="/personal/7/"
            ):
                response = self.client.post(add, {"name": "First", "code": "ABC"})
                self.assertRedirects(response, "/personal/7/")

    def test_permissions_are_checked_again_after_saving(self):
        root = "/entry/7/"
        add = root + "add/"
        data = {"code": "last", "name": "Draft"}
        response = self.client.post(add, {**data, "_addanother": "1"})
        self.assertRedirects(response, root + "last/detail/")
        change = root + "last/change/"
        form = self.client.get(change)
        self.assertNotContains(form, 'data-submit-name="_addanother"')
        self.assertContains(form, 'data-submit-name="_continue"')
        response = self.client.post(
            change, {**data, "name": "Published", "_continue": "1"}
        )
        self.assertRedirects(response, root + "last/detail/")
        self.assertEqual(self.client.get(change).status_code, 403)

    def test_unavailable_change_and_detail_fall_back_to_filtered_list(self):
        response = self.client.post(
            "/entry/7/add/",
            {
                "code": "ABC",
                "name": "Archived",
                "_continue": "1",
                "_list_query": "page=1",
            },
        )
        self.assertRedirects(response, "/entry/7/?page=1")

    def test_return_query_cannot_change_the_nested_list_route(self):
        query = urlencode(
            {"tag": ["A & B", "新品"], "next": "//example.com"}, doseq=True
        )
        product = Product.objects.create(code="ABC", name="First")
        root = "/shops/one/7/"
        data = {"code": product.code, "name": "Updated", "_list_query": query}
        saved = self.client.post(f"{root}ABC/change/", data)
        self.assertRedirects(saved, f"{root}ABC/detail/")
        deleted = self.client.post(f"{root}ABC/delete/", {"_list_query": query})
        self.assertRedirects(deleted, f"{root}?{query}")

    def test_reverse_nested_routes_without_request(self):
        viewset = catalog.shelf_path.viewset
        params = {"shop": "one", "shelf": 8, "pk": "ABC"}
        self.assertEqual(
            viewset.reverse("detail", kwargs=params),
            "/shops/one/8/ABC/detail/",
        )
        self.assertEqual(
            viewset.reverse("detail", args=["two", 9, "ABC"]),
            "/shops/two/9/ABC/detail/",
        )

    def test_route_kwargs_override_for_object_links(self):
        Product.objects.create(code="ABC", name="First")
        detail = "/stock/main/ABC/detail/"
        change = "/stock/local/ABC/change/"
        listing = self.client.get("/stock/local/")
        self.assertContains(listing, 'href="/stock/local/add/"')
        self.assertContains(listing, f'href="{detail}"')
        self.assertContains(self.client.get(change), f'href="{detail}"')
        response = self.client.post(change, {"code": "ABC", "name": "Second"})
        self.assertRedirects(response, detail)

    def test_nested_viewset_inherits_route_defaults(self):
        child = ProductViewset()
        child.parent = catalog.stock_path.viewset
        self.assertEqual(
            child.get_route_kwargs(None, match=3, pk="ABC"),
            {"shop": "main", "match": 3, "pk": "ABC"},
        )

    def test_template_fills_only_missing_route_parameters(self):
        request = self.client.get("/shops/one/7/").wsgi_request
        context = RequestContext(request, {"viewset": catalog.shelf_path.viewset})
        template = Template(
            "{% load material %}"
            "{% reverse viewset 'detail' shelf=8 pk='ABC' %} "
            "{% reverse viewset 'detail' 'ABC' %}"
        )
        self.assertEqual(
            template.render(context),
            "/shops/one/8/ABC/detail/ /shops/one/7/ABC/detail/",
        )
