from django import forms
from django.contrib.auth.models import Permission, User
from django.db import models
from django.test import TestCase, override_settings
from django.urls import path

from material.forms import FieldSet, Layout, ModelForm
from material.urls import DetailViewMixin, ModelViewset, Site
from material.views import BaseObjectActionView


class Manuscript(models.Model):
    title = models.CharField(max_length=100)
    revision = models.PositiveIntegerField(default=1)
    reason = models.TextField(blank=True)
    archived = models.BooleanField(default=False)

    def __str__(self):
        return self.title


class NewRevision(BaseObjectActionView):
    title = "Start revision"
    summary_fields = ("revision",)

    def has_action_permission(self, request, obj):
        return super().has_action_permission(request, obj) and not obj.archived

    def form_valid(self, form):
        self.object.revision += 1
        self.object.save(update_fields=["revision"])
        return super().form_valid(form)


class ReturnForm(ModelForm):
    reason = forms.CharField()
    layout = Layout(FieldSet("Requested changes", "title", "reason"))

    class Meta:
        model = Manuscript
        fields = ("title", "reason")


class ReturnToAuthor(BaseObjectActionView):
    title = "Return to author"
    form_class = ReturnForm
    summary_fields = ("title", "reason", "revision")
    success_url = "/inbox/"

    def form_valid(self, form):
        form.save()
        return super().form_valid(form)


class Manuscripts(DetailViewMixin, ModelViewset):
    model = Manuscript

    def get_queryset(self, request):
        return Manuscript.objects.exclude(title="Private")

    @property
    def revise_path(self):
        view = NewRevision.as_view(**self.filter_kwargs(NewRevision))
        return path("<material_pk:pk>/revise/", view, name="revise")

    @property
    def return_path(self):
        view = ReturnToAuthor.as_view(**self.filter_kwargs(ReturnToAuthor))
        return path("<material_pk:pk>/return/", view, name="return")


urlpatterns = [path("", Site(viewsets=[Manuscripts()]).urls)]


@override_settings(ROOT_URLCONF=__name__)
class ObjectActionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("editor")
        self.user.user_permissions.add(
            Permission.objects.get(codename="change_manuscript")
        )
        self.client.force_login(self.user)
        self.record = Manuscript.objects.create(title="Birds & bees")
        self.url = f"/manuscript/{self.record.pk}/"

    def test_confirmation_and_cancel_do_not_execute_the_action(self):
        response = self.client.get(self.url + "revise/")
        self.assertContains(response, "<span>Revision</span><div>1</div>")
        self.assertNotContains(response, "<span>Archived</span>")
        self.assertContains(
            response, f'href="{self.url}detail/">Cancel</material-button>'
        )
        self.assertEqual(self.client.get(self.url + "detail/").status_code, 200)
        self.record.refresh_from_db()
        self.assertEqual(self.record.revision, 1)

        response = self.client.post(self.url + "revise/", {"revision": 9})
        self.assertRedirects(response, self.url + "detail/")
        self.record.refresh_from_db()
        self.assertEqual(self.record.revision, 2)

    def test_invalid_form_keeps_the_original_summary_and_the_proposed_edits(self):
        url = self.url + "return/"
        response = self.client.post(url, {"title": "Trees & <flowers>"})
        self.assertContains(response, "Requested changes")
        self.assertContains(response, "This field is required.")
        self.assertContains(response, 'name="title"', count=1)
        self.assertNotContains(response, "<span>Title</span>")
        self.assertNotContains(response, "<span>Reason</span>")
        self.assertContains(response, "<span>Revision</span><div>1</div>")
        self.assertContains(response, ">Birds &amp; bees</h2>")
        self.assertEqual(response.context["form"]["title"].value(), "Trees & <flowers>")
        self.record.refresh_from_db()
        self.assertEqual(self.record.title, "Birds & bees")

        response = self.client.post(url, {"title": "Trees", "reason": "Add references"})
        self.assertRedirects(response, "/inbox/", fetch_redirect_response=False)
        self.record.refresh_from_db()
        self.assertEqual(self.record.title, "Trees")
        self.assertEqual(self.record.reason, "Add references")

    def test_permission_is_checked_again_after_confirmation_opens(self):
        url = self.url + "revise/"
        self.assertEqual(self.client.get(url).status_code, 200)
        self.record.archived = True
        self.record.save()
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.record.refresh_from_db()
        self.assertEqual(self.record.revision, 1)

    def test_direct_post_needs_more_than_view_permission(self):
        self.user.user_permissions.set(
            Permission.objects.filter(codename="view_manuscript")
        )
        self.assertEqual(self.client.get(self.url + "detail/").status_code, 200)
        self.assertEqual(self.client.get(self.url + "return/").status_code, 403)
        response = self.client.post(
            self.url + "return/", {"title": "Changed", "reason": "x"}
        )
        self.assertEqual(response.status_code, 403)
        self.record.refresh_from_db()
        self.assertEqual(self.record.title, "Birds & bees")

    def test_action_cannot_reach_objects_outside_the_queryset(self):
        self.record.title = "Private"
        self.record.save()
        for send in (self.client.get, self.client.post):
            self.assertEqual(send(self.url + "revise/").status_code, 404)
