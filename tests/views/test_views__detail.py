from unittest.mock import patch

from django import forms
from django.contrib.auth.models import Permission, User
from django.db import models
from django.template import RequestContext, Template
from django.test import TestCase, override_settings
from django.urls import path

from material.forms import Caption, FieldSet, FormSet, Layout, ModelForm, Row, Value
from material.urls import (
    Application,
    DeleteViewMixin,
    DetailViewMixin,
    ModelViewset,
    Site,
    route,
)
from material.utils import viewprop
from material.views import Action, DetailModelView, UpdateModelView


class DetailAuthor(models.Model):
    name = models.CharField(max_length=50)

    def __str__(self):
        return self.name


class DetailTag(models.Model):
    name = models.CharField(max_length=50, primary_key=True)

    def __str__(self):
        return self.name


class DetailShelf(models.Model):
    author = models.ForeignKey(DetailAuthor, models.CASCADE)

    def __str__(self):
        return "Shelf"


class DetailLetter(models.Model):
    author = models.ForeignKey(DetailAuthor, models.CASCADE)


class DetailBook(models.Model):
    title = models.CharField(max_length=50)
    created_at = models.DateTimeField(auto_now_add=True)
    notes = models.TextField(blank=True)
    pages = models.IntegerField(null=True)
    printed = models.BooleanField(default=False)
    shop = models.URLField(blank=True)
    cover = models.FileField(blank=True)
    author = models.ForeignKey(DetailAuthor, models.CASCADE)
    editor = models.ForeignKey(
        DetailAuthor, models.CASCADE, null=True, related_name="edited"
    )
    shelf = models.ForeignKey(DetailShelf, models.CASCADE, null=True)
    tags = models.ManyToManyField(DetailTag)


class BookForm(ModelForm):
    extra = forms.CharField()

    layout = Layout(Row("author", "title"), "extra")

    class Meta:
        model = DetailBook
        fields = ["author", "title"]


class LetterViewset(ModelViewset):
    model = DetailLetter
    parent_field = "author"


class AuthorViewset(DetailViewMixin, DeleteViewMixin, ModelViewset):
    icon = "person"
    model = DetailAuthor
    letters_path = route("<int:author>/letters/", LetterViewset())


class TagViewset(DetailViewMixin, ModelViewset):
    model = DetailTag


class ShelfViewset(DetailViewMixin, ModelViewset):
    model = DetailShelf
    list_filter_fields = ["author"]


class BookViewset(DetailViewMixin, ModelViewset):
    model = DetailBook
    list_filter_fields = ["author", "tags"]
    form_layout = Layout(
        "title",
        FieldSet("In {braces}", Row("author", "pages"), Caption("More"), "tags"),
        FieldSet("Password", Row("password1", "password2")),
        FormSet("chapters"),
    )

    def get_queryset(self, request):
        return DetailBook.objects.exclude(title="Secret").order_by("title")


class FormBookViewset(BookViewset):
    app_name = "formbook"
    form_layout = DetailViewMixin.detail_layout
    form_class = BookForm


class ShortBookViewset(FormBookViewset):
    app_name = "shortbook"
    detail_fields = ("pages", "title", "tags")


class ByRequestViewset(BookViewset):
    app_name = "byrequest"

    def get_update_form_class(self, request):
        if not request.user.is_superuser:
            raise AssertionError("The edit form is only available to editors")
        return BookForm


class TotalView(DetailModelView):
    def get_object_data(self):
        yield from super().get_object_data()
        yield None, "Total", 5

    def get_object_actions(self):
        if self.request.user.is_superuser:
            yield Action("Print & preview", url=f"/print/{self.object.pk}/")


class OwnBookViewset(BookViewset):
    app_name = "ownbook"
    detail_layout = Layout("shop")
    detail_view_class = TotalView


class EditBook(UpdateModelView):
    @viewprop
    def layout(self):
        record = [Row(Value("title"), Value("author")), Value("created_at")]
        if self.request.user.is_superuser and not self.object.printed:
            record.append(Value(lambda book: f"Draft {book.title}", label="Status"))
        return Layout(FieldSet("Record", *record), Row("pages", Value("printed")))


class EditBookViewset(ModelViewset):
    app_name = "editbook"
    model = DetailBook
    update_view_class = EditBook
    create_form_layout = Layout(
        "title",
        "author",
        FieldSet(
            "Record",
            Value("created_at"),
            Value(lambda book: book.tags.count(), label="Tags"),
        ),
    )


site = Site(
    title="Test",
    viewsets=[
        Application(
            app_name="books",
            viewsets=[
                BookViewset(),
                FormBookViewset(),
                ShortBookViewset(),
                ShortBookViewset(
                    app_name="groupedbook", detail_layout=Layout(Row("title", "author"))
                ),
                ByRequestViewset(),
                ByRequestViewset(app_name="custom", detail_layout=Layout("shop")),
                OwnBookViewset(),
                EditBookViewset(),
                AuthorViewset(),
                TagViewset(),
            ],
        ),
        Application(
            app_name="closed", permission="tests.nobody", viewsets=[ShelfViewset()]
        ),
    ],
)

urlpatterns = [path("", site.urls)]


@override_settings(ROOT_URLCONF=__name__)
class Test(TestCase):
    def setUp(self):
        self.author = DetailAuthor.objects.create(name="Tom & <b>Jerry</b>")
        self.book = DetailBook.objects.create(title="A <i>", author=self.author)
        self.client.force_login(User.objects.create_superuser("admin"))

    def login(self, *models):
        user = User.objects.create_user("john")
        names = [f"view_{model._meta.model_name}" for model in models]
        user.user_permissions.set(Permission.objects.filter(codename__in=names))
        self.client.force_login(user)

    def get(self, name="detailbook", obj=None, page="detail"):
        obj = obj or self.book
        response = self.client.get(f"/books/{name}/{obj.pk}/{page}/")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        return html[html.index('<header class="mf-header">') :]

    def value(self, label):
        return self.get().split(f"<span>{label}</span><div>")[1].split("</div>")[0]

    def lists(self, name, obj):
        return self.get(name, obj).split("<material-list-item ")[1:]

    def test_header(self):
        html = self.get("detailauthor", self.author)
        self.assertRegex(html, r'<span class="mf-icon"><span [^>]+>person</span>')
        self.assertIn('<h1 id="title">Tom &amp; &lt;b&gt;Jerry&lt;/b&gt;</h1>', html)
        self.assertIn(
            '<a data-list-link href="/books/detailauthor/">Detail authors</a>', html
        )

    def test_form_has_the_same_header(self):
        detail = self.get("detailauthor", self.author).split("</div>")[0]
        name = "Tom &amp; &lt;b&gt;Jerry&lt;/b&gt;"
        link = f'<a href="/books/detailauthor/{self.author.pk}/detail/">{name}</a>'
        for page in ("change", "delete"):
            html = self.get("detailauthor", self.author, page).split("</div>")[0]
            self.assertIn(link, html)
            self.assertHTMLEqual(html.replace(link, name) + "</div>", detail + "</div>")

    def test_values_are_where_the_form_has_the_fields(self):
        html = self.get()

        order = ["Title", "In {braces}", "Author", "Pages", "More", "Tags", "mf-rest"]
        found = [html.index(text) for text in [*order, "Notes", "Printed", "Shop"]]
        self.assertEqual(found, sorted(found))
        self.assertEqual(html.count("mf-desktop-6 "), 2)
        for label in ("Title", "Author", "Pages", "Tags", "Notes", "Printed"):
            self.assertEqual(html.count(f"<span>{label}</span>"), 1, label)

    def test_group_without_values_is_left_out(self):
        self.assertNotIn("Password", self.get())

    def test_values_on_change_use_the_same_format_and_links_as_detail(self):
        response = self.client.get(f"/books/editbook/{self.book.pk}/change/")
        self.assertEqual(list(response.context["form"].fields), ["pages"])
        for label in ("Title", "Author", "Created at", "Printed"):
            self.assertContains(
                response, f"<span>{label}</span><div>{self.value(label)}</div>"
            )
        self.assertContains(response, "<span>Status</span><div>Draft A &lt;i&gt;</div>")

        user = User.objects.create_user("editor")
        user.user_permissions.add(Permission.objects.get(codename="change_detailbook"))
        self.client.force_login(user)
        response = self.client.get(f"/books/editbook/{self.book.pk}/change/")
        self.assertContains(
            response, "<span>Author</span><div>Tom &amp; &lt;b&gt;Jerry&lt;/b&gt;</div>"
        )
        self.assertNotContains(response, "<span>Status</span>")

    def test_values_are_not_inputs_even_on_invalid_post(self):
        url = f"/books/editbook/{self.book.pk}/change/"
        data = {"title": "Forged", "author": "123", "created_at": "", "printed": "on"}
        response = self.client.post(url, {**data, "pages": "bad"})
        self.assertIn("pages", response.context["form"].errors)
        self.assertContains(response, "<span>Status</span><div>Draft A &lt;i&gt;</div>")
        self.assertNotContains(response, "Forged")

        response = self.client.post(url, {**data, "pages": "45"})
        self.assertEqual(response.status_code, 302)
        book = DetailBook.objects.get(pk=self.book.pk)
        self.assertEqual(book.pages, 45)
        self.assertEqual(book.title, self.book.title)
        self.assertEqual(book.author, self.author)
        self.assertEqual(book.created_at, self.book.created_at)
        self.assertFalse(book.printed)

    def test_values_are_omitted_until_the_object_exists(self):
        url = "/books/editbook/add/"
        for response in (self.client.get(url), self.client.post(url, {})):
            self.assertEqual(list(response.context["form"].fields), ["title", "author"])
            self.assertNotContains(response, "mf-value")
            self.assertNotContains(response, "mf-fieldset")

    def test_custom_form_cannot_change_a_display_only_field(self):
        class EditForm(ModelForm):
            layout = Layout(Row(Value("title"), "pages"))

            class Meta:
                model = DetailBook
                fields = ["title", "pages"]

        form = EditForm({"title": "Forged", "pages": 12}, instance=self.book)
        self.assertNotIn("title", form.fields)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().title, "A <i>")

    def test_layout_of_the_form_class(self):
        html = self.get("formbook")
        self.assertLess(html.index(">Author<"), html.index(">Title<"))
        self.assertNotIn("Extra", html)

    def test_detail_fields_limit_the_page_and_card_but_leave_the_form_intact(self):
        self.book.tags.add(DetailTag.objects.create(name="Reference"))
        url = f"/books/shortbook/{self.book.pk}/detail/"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertLess(html.index(">Pages<"), html.index(">Title<"))
        self.assertIn(">Reference</a>", html)
        self.assertNotIn(">Author<", html)
        self.assertNotIn(">Notes<", html)
        template = Template(
            '{% load material %}{% object_card book "title" "author" %}'
        )
        card = template.render(
            RequestContext(response.wsgi_request, {"book": self.book})
        )
        self.assertIn(">Title<", card)
        self.assertNotIn(">Author<", card)
        self.assertNotIn(">Pages<", card)
        sheet = self.client.get(
            url, headers={"HX-Target": "material-side-sheet#mf-related"}
        )
        self.assertContains(sheet, ">Title<")
        self.assertNotContains(sheet, ">Author<")
        self.assertIn('name="author"', self.get("shortbook", page="change"))

    def test_explicit_detail_layout_can_only_place_selected_fields(self):
        html = self.get("groupedbook")
        self.assertLess(html.index(">Title<"), html.index(">Pages<"))
        self.assertNotIn(">Author<", html)
        self.assertNotIn(">Notes<", html)

    def test_unselected_fields_are_not_read(self):
        book = DetailBook.objects.only("title").get(pk=self.book.pk)
        for fields in ((), ("title",)):
            with self.subTest(fields=fields), self.assertNumQueries(0):
                view = DetailModelView(fields=fields)
                view.object = book
                self.assertEqual(
                    tuple(f.name for f, _, _ in view.get_object_data()), fields
                )

    def test_detail_follows_the_form_selected_for_this_request(self):
        edit = self.get("byrequest", page="change")
        self.assertLess(edit.index('name="author"'), edit.index('name="title"'))
        detail = self.get("byrequest")
        self.assertLess(detail.index(">Author<"), detail.index(">Title<"))
        self.assertNotIn("In {braces}", detail)
        self.assertNotIn("Extra", detail)

        self.login(DetailBook)
        detail = self.get("byrequest")
        self.assertIn("In {braces}", detail)
        self.assertLess(detail.index(">Title<"), detail.index(">Author<"))

    def test_detail_override_skips_the_edit_form_factory(self):
        with patch.object(ByRequestViewset, "get_update_form_class") as factory:
            detail = self.get("custom")
            factory.assert_not_called()
        self.assertLess(detail.index(">Shop<"), detail.index("mf-rest"))

    def test_object_card_uses_the_request_layout_for_only_the_selected_values(self):
        template = Template(
            '{% load material %}{% object_card book "title" "author" %}'
        )
        with patch.object(BookForm, "__init__", side_effect=AssertionError):
            response = self.client.get(f"/books/byrequest/{self.book.pk}/detail/")
            html = template.render(
                RequestContext(response.wsgi_request, {"book": self.book})
            )
        self.assertLess(html.index(">Author<"), html.index(">Title<"))
        self.assertNotIn(">Pages<", html)
        self.assertNotIn("<input", html)

    def test_own_layout_and_value(self):
        html = self.get("ownbook")
        self.assertLess(html.index(">Shop<"), html.index("mf-rest"))
        self.assertGreater(html.index(">Title<"), html.index("mf-rest"))
        self.assertIn("<span>Total</span><div>5</div>", html)

    def test_two_cards_with_their_own_records_fields_and_links(self):
        request = self.client.get(
            f"/books/detailbook/{self.book.pk}/detail/"
        ).wsgi_request
        self.book.title = "Unsaved change"
        template = Template(
            '{% load material %}{% object_card book "title" "author" %}'
            "{% object_card author actions=True %}"
        )
        html = template.render(
            RequestContext(request, {"book": self.book, "author": self.author})
        )
        self.assertEqual(html.count("<h2"), 2)
        self.assertNotIn("<h1", html)
        self.assertNotIn("<form", html)
        self.assertIn("<span>Title</span><div>A &lt;i&gt;</div>", html)
        self.assertNotIn("Unsaved change", html)
        self.assertNotIn("<span>Pages</span>", html)
        self.assertIn("In {braces}", html)
        self.assertIn(f'href="/books/detailbook/{self.book.pk}/detail/"', html)
        self.assertNotIn(f'href="/books/detailbook/{self.book.pk}/change/"', html)
        self.assertIn(f'href="/books/detailauthor/{self.author.pk}/change/"', html)
        link = f'<a href="/books/detailauthor/{self.author.pk}/detail/">Tom &amp; &lt;b&gt;Jerry&lt;/b&gt;</a>'
        self.assertEqual(html.count(link), 2)

    def test_card_uses_the_active_detail_overrides_and_checks_permissions(self):
        template = Template(
            '{% load material %}{% object_card book "shop" "Total" actions=True %}'
        )
        path = f"/books/ownbook/{self.book.pk}/"
        response = self.client.get(path + "detail/")
        html = template.render(
            RequestContext(response.wsgi_request, {"book": self.book})
        )
        self.assertIn("<span>Total</span><div>5</div>", html)
        self.assertNotIn("<span>Title</span>", html)
        self.assertIn(f'href="{path}change/"', html)
        action = f'href="/print/{self.book.pk}/">Print &amp; preview</material-button>'
        self.assertContains(response, action)
        self.assertIn(action, html)

        self.login(DetailBook)
        request = self.client.get(path + "detail/").wsgi_request
        html = template.render(RequestContext(request, {"book": self.book}))
        self.assertIn(f'href="{path}detail/"', html)
        self.assertNotIn("<material-button", html)
        self.assertNotIn("/change/", html)

    def test_card_hides_inaccessible_or_missing_objects(self):
        secret = DetailBook.objects.create(title="Secret", author=self.author)
        shelf = DetailShelf.objects.create(author=self.author)
        self.login(DetailBook, DetailShelf)
        self.assertEqual(
            self.client.get(f"/books/detailbook/{secret.pk}/detail/").status_code, 404
        )
        request = self.client.get(
            f"/books/detailbook/{self.book.pk}/detail/"
        ).wsgi_request
        template = Template("{% load material %}{% object_card item actions=True %}")
        # Outside the queryset, missing model permission, closed app, new and absent.
        for item in (secret, self.author, shelf, DetailBook(), None):
            with self.subTest(item=item):
                html = template.render(RequestContext(request, {"item": item}))
                self.assertEqual(html.strip(), "")

    def test_text_is_escaped(self):
        self.assertEqual(self.value("Title"), "A &lt;i&gt;")
        self.assertIn(">Tom &amp; &lt;b&gt;Jerry&lt;/b&gt;</a>", self.value("Author"))

    def test_values(self):
        self.assertEqual(self.value("Pages"), "—")
        self.assertEqual(self.value("Notes"), "—")
        self.assertEqual(self.value("Tags"), "—")
        self.assertEqual(self.value("Cover"), "—")
        self.assertTrue(self.value("Printed").endswith("</span> No"))

        self.book.pages, self.book.printed = 0, True
        self.book.shop, self.book.cover = "https://example.com/?a=1&b=2", "cover.pdf"
        self.book.save()
        self.book.tags.set([DetailTag.objects.create(name=name) for name in "xy"])
        self.assertEqual(self.value("Pages"), "0")
        self.assertRegex(self.value("Tags"), r"^<a [^>]+>x</a>, <a [^>]+>y</a>$")
        self.assertTrue(self.value("Printed").endswith("</span> Yes"))
        self.assertIn('href="https://example.com/?a=1&amp;b=2"', self.value("Shop"))
        self.assertIn(">cover.pdf</a>", self.value("Cover"))

    def test_link_to_an_object_needs_its_permission(self):
        self.book.shelf = DetailShelf.objects.create(author=self.author)
        self.book.save()
        url = f'href="/books/detailauthor/{self.author.pk}/detail/"'
        self.assertIn(url, self.value("Author"))
        self.assertIn('<a href="/closed/', self.value("Shelf"))

        self.login(DetailBook, DetailShelf)
        self.assertEqual(self.value("Author"), "Tom &amp; &lt;b&gt;Jerry&lt;/b&gt;")
        self.assertEqual(self.value("Shelf"), "Shelf")

    def test_lists_that_refer_to_the_object(self):
        other = DetailAuthor.objects.create(name="Other")
        for title in ("B", "Secret"):
            DetailBook.objects.create(title=title, author=self.author, editor=other)

        items = self.get("detailauthor", self.author)
        url = f"/books/detailbook/?author={self.author.pk}"
        self.assertIn(f'supporting-text="Author" trailing-text="2" href="{url}"', items)
        self.assertEqual(self.client.get(url).context["paginator"].count, 2)

        # A dedicated child route works even without an author filter.
        url = f"/books/detailauthor/{self.author.pk}/letters/"
        self.assertIn(f'trailing-text="0" href="{url}"', items)
        self.assertEqual(items.count("data-add-related="), 1)
        self.assertIn(f'data-add-related="{url}add/"', items)
        own = DetailLetter.objects.create(author=self.author)
        foreign = DetailLetter.objects.create(author=other)
        self.assertEqual(list(self.client.get(url).context["object_list"]), [own])
        self.assertEqual(self.client.get(f"{url}{foreign.pk}/change/").status_code, 404)
        (letters,) = self.lists("detailauthor", other)
        self.assertIn(
            f'trailing-text="1" href="/books/detailauthor/{other.pk}/letters/"', letters
        )

    def test_list_by_a_key_with_special_characters(self):
        tag = DetailTag.objects.create(name="C++ & co")
        self.book.tags.add(tag)

        (item,) = self.lists("detailtag", tag)
        url = "/books/detailbook/?tags=C%2B%2B+%26+co"
        self.assertIn(f'label="Detail books" trailing-text="1" href="{url}"', item)
        self.assertEqual(self.client.get(url).context["paginator"].count, 1)

    def test_lists_need_permission(self):
        DetailShelf.objects.create(author=self.author)
        self.assertEqual(len(self.lists("detailauthor", self.author)), 3)

        self.login(DetailAuthor, DetailBook, DetailShelf)
        (item,) = self.lists("detailauthor", self.author)
        self.assertIn("Detail books", item)

        self.client.logout()
        User.objects.all().delete()
        self.login(DetailAuthor)
        self.assertEqual(self.lists("detailauthor", self.author), [])
