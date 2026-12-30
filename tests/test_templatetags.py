from django import forms
from django.contrib.auth.models import AnonymousUser, Group, User
from django.tasks import TaskResultStatus
from django.template import Context, RequestContext, Template, TemplateSyntaxError
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import NoReverseMatch, path
from django.utils import translation

from material.forms import Form, FormField, FormLayout, Layout
from material.urls import Site, ModelViewset


class TaskStatusTests(SimpleTestCase):
    def render(self, state, **kwargs):
        return Template(
            "{% load material %}{% task_status state status_url progress=percent "
            "result_url=download message=label %}"
        ).render(
            Context(
                {
                    "state": state,
                    "status_url": "/report/status/",
                    "download": "/report/download/",
                    "result": "private result",
                    "traceback": "private traceback",
                    **kwargs,
                }
            )
        )

    def test_django_task_statuses_render_like_their_celery_equivalents(self):
        for status, state in (
            (TaskResultStatus.READY, "PENDING"),
            (TaskResultStatus.RUNNING, "STARTED"),
            (TaskResultStatus.SUCCESSFUL, "SUCCESS"),
            (TaskResultStatus.FAILED, "FAILURE"),
        ):
            with self.subTest(status=status):
                self.assertHTMLEqual(
                    self.render(status, percent=50), self.render(state, percent=50)
                )

    def test_progress_is_optional_and_not_localized_in_the_attribute(self):
        with translation.override("de"):
            html = self.render("PROGRESS", percent=32.5)
        self.assertIn('value="32.5"', html)
        self.assertIn("32,5%", html)
        for value in (None, "unknown", -1, 101, float("nan")):
            with self.subTest(value=value):
                html = self.render("STARTED", percent=value)
                self.assertIn("<material-linear-progress", html)
                self.assertNotIn("value=", html)
                self.assertNotIn("/report/download/", html)

    def test_terminal_and_unknown_states_never_poll_or_disclose_worker_data(self):
        for state, label in (
            ("SUCCESS", "Task completed."),
            ("FAILURE", "Task failed."),
            ("REVOKED", "Task cancelled."),
            ("UNKNOWN", "Task status unavailable."),
        ):
            with self.subTest(state=state):
                html = self.render(state, percent=80)
                self.assertIn('role="status"', html)
                self.assertIn(label, html)
                self.assertNotIn("private", html)
                self.assertNotIn("hx-get", html)
                self.assertNotIn("material-linear-progress", html)
                self.assertEqual('href="/report/download/"' in html, state == "SUCCESS")

    def test_only_local_urls_and_plain_messages(self):
        for url in (
            "",
            "//other.example/",
            "javascript:alert(1)",
            "https://other.example/",
        ):
            with self.subTest(url=url):
                self.assertNotIn("hx-get", self.render("PENDING", status_url=url))
                self.assertNotIn("href=", self.render("SUCCESS", download=url))
        html = self.render("PENDING", label='<b title="x">Queued</b>')
        self.assertNotIn("<b", html)
        self.assertIn("&lt;b", html)


class RenderFieldTests(SimpleTestCase):
    class Contact(forms.Form):
        email = forms.EmailField(
            label="Work email", help_text="For receipts", max_length=80
        )
        token = forms.CharField(widget=forms.HiddenInput)

    def test_field_in_a_table_cell(self):
        form = self.Contact({"billing-email": 'bad"><script>'}, prefix="billing")
        html = Template("{% load material %}<td>{% render form.email %}</td>").render(
            Context({"form": form})
        )
        self.assertHTMLEqual(
            html,
            '<td><material-textfield type="email" name="billing-email"'
            ' id="id_billing-email" label="Work email" help-text="For receipts"'
            ' value="bad&quot;&gt;&lt;script&gt;" maxlength="80" required error="error"'
            ' error-text="Enter a valid email address."></material-textfield></td>',
        )

    def test_formset_cells_keep_row_names_without_repeating_hidden_fields(self):
        contacts = forms.formset_factory(self.Contact, extra=2)(prefix="contacts")
        html = Template(
            "{% load material %}{% for row in contacts %}"
            "<tr><td>{% render row.email %}</td></tr>{% endfor %}"
        ).render(Context({"contacts": contacts}))
        self.assertIn('name="contacts-0-email"', html)
        self.assertIn('name="contacts-1-email"', html)
        self.assertNotIn("token", html)

    def test_hidden_field_shows_only_its_own_error(self):
        hidden = forms.TextInput()
        hidden.attrs["type"] = "hidden"
        for widget in (forms.HiddenInput(), hidden):
            with self.subTest(widget=widget):
                form = self.Contact({})
                form.fields["token"].widget = widget
                html = Template("{% load material %}{% render form.token %}").render(
                    Context({"form": form})
                )
                self.assertHTMLEqual(
                    html,
                    '<div class="mf-errors" role="alert" tabindex="-1">'
                    "<p>This field is required.</p></div>"
                    '<input type="hidden" name="token" id="id_token">',
                )

    def test_nested_split_field_matches_the_full_form(self):
        class Schedule(forms.Form):
            starts = forms.SplitDateTimeField()

        class Meeting(Form):
            schedule = FormField(Schedule)

        form = Meeting(prefix="team")
        html = Template("{% load material %}{% render form.schedule.starts %}").render(
            Context({"form": form})
        )
        self.assertIn('name="team-form-schedule-starts_0"', html)
        self.assertIn('name="team-form-schedule-starts_1"', html)
        self.assertHTMLEqual(
            f'<div class="mf-form">{html}</div>',
            FormLayout().render(form.forms["schedule"]),
        )

    def test_layout_is_only_for_whole_forms(self):
        template = Template("{% load material %}{% render form.email layout %}")
        with self.assertRaisesMessage(TemplateSyntaxError, "layout"):
            template.render(
                Context({"form": self.Contact(), "layout": Layout("email")})
            )


@override_settings(ROOT_URLCONF=__name__)
class Test(TestCase):
    fixtures = ["users.json"]

    def setUp(self):
        self.request = RequestFactory().get("/test/")
        self.user = User.objects.get(username="admin")
        self.request.user = self.user

    def test_get_absolute_url(self):
        context = Context({"request": self.request, "site": site, "user": self.user})
        context.request = self.request

        content = Template(
            "{% load material %}{% get_absolute_url site user %}"
        ).render(context)
        self.assertEqual(f"/user/{self.user.pk}/change/", content)

        content = Template(
            "{% load material %}{% get_absolute_url site user as var%}{{ var }}"
        ).render(context)
        self.assertEqual(f"/user/{self.user.pk}/change/", content)

    def test_object_link_without_permission(self):
        self.request.user = AnonymousUser()
        context = RequestContext(self.request, {"site": site, "obj": self.user})
        template = Template("{% load material %}{% get_absolute_url site obj %}")
        self.assertEqual(template.render(context), "")

    def test_optional_object_link_for_an_unregistered_model(self):
        context = RequestContext(
            self.request, {"site": site, "obj": Group(name="Team")}
        )
        template = Template(
            "{% load material %}{% get_absolute_url site obj as link %}"
            '{% if link %}<a href="{{ link }}">{{ obj }}</a>{% else %}{{ obj }}{% endif %}'
        )
        self.assertEqual(template.render(context), "Team")
        with self.assertRaises(NoReverseMatch):
            Template("{% load material %}{% get_absolute_url site obj %}").render(
                context
            )

    def test_reverse(self):
        context = Context(
            {"request": self.request, "viewset": site.viewsets[0], "user": self.user}
        )
        context.request = self.request

        content = Template(
            "{% load material %}{% reverse viewset 'change' user.pk %}"
        ).render(context)
        self.assertEqual(f"/user/{self.user.pk}/change/", content)

        content = Template(
            "{% load material %}{% reverse viewset 'change' user.pk as var %}{{ var }}"
        ).render(context)
        self.assertEqual(f"/user/{self.user.pk}/change/", content)

        content = Template(
            "{% load material %}{% reverse viewset 'change' pk=user.pk %}"
        ).render(context)
        self.assertEqual(f"/user/{self.user.pk}/change/", content)

    def test_get_verbose_name(self):
        context = Context({"model": User})
        content = Template("{% load material %}{{ model|verbose_name }}").render(
            context
        )
        self.assertEqual("user", content)

        context = Context({"user": self.user})
        content = Template("{% load material %}{{ user|verbose_name }}").render(context)
        self.assertEqual("user", content)

    def test_get_verbose_name_plural(self):
        context = Context({"model": User})
        content = Template("{% load material %}{{ model|verbose_name_plural }}").render(
            context
        )
        self.assertEqual("users", content)

        context = Context({"user": self.user})
        content = Template("{% load material %}{{ user|verbose_name_plural }}").render(
            context
        )
        self.assertEqual("users", content)

    def _test_list_column_order(self):
        pass


site = Site(viewsets=[ModelViewset(model=User)])

urlpatterns = [path("", site.urls)]
