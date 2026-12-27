import uuid

from django.contrib.auth.models import Group, User
from django.contrib.messages import get_messages
from django.db import models
from django.test import TestCase, override_settings
from django.urls import path, reverse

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


class Catalog(Site):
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


urlpatterns = [path("", Catalog().urls)]


@override_settings(ROOT_URLCONF=__name__)
class ObjectURLTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser("admin"))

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
