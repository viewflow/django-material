"""The same Material confirmation works on a read-only model and a CRUD page."""

from unittest.mock import Mock, patch

from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.db import models, transaction
from django.test import TestCase, override_settings
from django.urls import path
from django_fsm import ConcurrentTransitionMixin, FSMField, State

from material.contrib.fsm import FlowViewsMixin
from material.urls import ReadonlyModelViewset, Site
from material.views import DetailModelView


class Review(ConcurrentTransitionMixin, models.Model):
    title = models.CharField(max_length=100)
    state = FSMField(default="new", editable=False)
    notes = models.TextField(default="")
    ready = models.BooleanField(default=True)

    @state.transition(
        source="new",
        target="approved",
        conditions=[lambda review: review.ready],
        permission=lambda review, user: user.is_staff,
    )
    def approve(self):
        transaction.on_commit(self.notify)

    @state.transition(
        source="new",
        target="rejected",
        permission=lambda review, user: user.is_staff and review.notes != "forbidden",
    )
    def reject(self):
        transaction.on_commit(self.notify)

    @state.transition(source="new", target="sent", permission=None)
    async def send(self):
        pass

    def notify(self):
        pass

    def __str__(self):
        return self.title


class Reviews(FlowViewsMixin, ReadonlyModelViewset):
    model = Review
    flow_state = Review.state

    def get_queryset(self, request):
        return Review.objects.exclude(title="Private")

    def has_view_permission(self, user, obj=None):
        return obj is None or obj.title != "Hidden"

    def get_transition_fields(self, request, obj, slug):
        return ("notes",) if slug == "reject" else ()


urlpatterns = [path("", Site(viewsets=[Reviews()]).urls)]


@override_settings(ROOT_URLCONF=__name__)
class ReviewTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user("reviewer", is_staff=True)
        self.client.force_login(self.staff)
        self.record = Review.objects.create(title="A new release")
        self.url = f"/review/{self.record.pk}/"
        self.detail = self.url + "detail/"
        self.approve = self.url + "transition/approve/"
        self.reject = self.url + "transition/reject/"
        self.notify = Mock()
        self.enterContext(patch.object(Review, "notify", self.notify))

    def test_readonly_chart_respects_object_scope_and_permission(self):
        url = self.url + "chart/"
        self.assertContains(self.client.get(self.detail), f'data-href="{url}"')
        page = self.client.get(url)
        self.assertContains(page, "<strong>new</strong> · Current state")
        self.assertContains(page, "<strong>approved</strong>")
        self.assertContains(page, f'href="{self.detail}"')
        for title, status in (("Private", 404), ("Hidden", 403)):
            Review.objects.update(title=title)
            self.assertEqual(self.client.get(url).status_code, status)
        self.notify.assert_not_called()

    def test_chart_labels_are_text_and_only_the_selected_state_is_shown(self):
        class Manuscript:
            stage = State(str, default="items")
            billing = State(str)

            @stage.transition(
                source="items",
                target="done",
                label='Review "final" </span><script>x</script>',
            )
            def review(self):
                pass

            @billing.transition(source="free", target="paid")
            def charge(self):
                pass

        with patch.object(Reviews, "flow_state", Manuscript.stage):
            response = self.client.get("/review/chart/")
        self.assertContains(
            response, "Review “final” &lt;/span&gt;&lt;script&gt;x&lt;/script&gt;"
        )
        self.assertNotContains(response, "<script>x</script>")
        self.assertNotContains(response, "paid")

    def test_confirm_without_fields_and_ignore_replayed_post(self):
        page = self.client.get(self.detail)
        self.assertContains(page, f'href="{self.approve}"')
        self.assertContains(page, f'href="{self.reject}"')
        self.assertNotContains(page, "/transition/send/")
        confirm = self.client.get(self.approve)
        self.assertTemplateUsed(confirm, "material/views/confirm_action.html")
        self.assertContains(confirm, "A new release")
        self.assertNotContains(confirm, 'name="notes"')
        self.assertContains(confirm, f'href="{self.detail}">Cancel')
        self.notify.assert_not_called()
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.approve, {"title": "Forged"})
            self.notify.assert_not_called()
        self.assertRedirects(response, self.detail)
        self.record.refresh_from_db()
        self.assertEqual(
            (self.record.state, self.record.title), ("approved", "A new release")
        )
        self.assertNotContains(self.client.get(self.detail), "/transition/")
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(self.approve).status_code, 403)
            self.assertEqual(
                self.client.post(self.reject, {"notes": "Too late"}).status_code, 403
            )
        self.notify.assert_called_once_with()

    def test_fields_are_specific_to_the_transition_and_checked_again_after_edits(self):
        invalid = self.client.post(self.reject, {})
        self.assertContains(invalid, "This field is required.")
        self.assertContains(invalid, 'name="notes"', count=1)
        denied = self.client.post(self.reject, {"notes": "forbidden"})
        self.assertEqual(denied.status_code, 403)
        self.record.refresh_from_db()
        self.assertEqual((self.record.state, self.record.notes), ("new", ""))
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                self.reject, {"notes": "Add references", "state": "approved"}
            )
        self.assertRedirects(response, self.detail)
        self.record.refresh_from_db()
        self.assertEqual(
            (self.record.state, self.record.notes), ("rejected", "Add references")
        )
        self.notify.assert_called_once_with()

    def test_custom_flow_can_compare_original_and_edited_values(self):
        class EditorialReview:
            stage = State(str, default="new")

            def __init__(self, record, user):
                self.record = record
                self.user = user
                self.original_notes = record.notes

            @stage.transition(source="new", target="rejected", permission=None)
            def reject(self):
                self.record.notify(self.user, self.original_notes, self.record.notes)

        def get_object_flow(viewset, request, obj):
            return EditorialReview(obj, request.user)

        Review.objects.update(notes="Original")
        with patch.multiple(
            Reviews, flow_state=EditorialReview.stage, get_object_flow=get_object_flow
        ):
            response = self.client.post(self.reject, {"notes": "Edited"})
        self.assertRedirects(response, self.detail)
        self.notify.assert_called_once_with(self.staff, "Original", "Edited")

    def test_conditions_and_permission_are_rechecked_on_submit(self):
        self.assertEqual(self.client.get(self.approve).status_code, 200)
        Review.objects.update(ready=False)
        page = self.client.get(self.detail)
        self.assertNotContains(page, self.approve)
        self.assertContains(page, self.reject)
        self.assertEqual(self.client.post(self.approve).status_code, 403)
        self.staff.is_staff = False
        self.staff.save()
        self.assertNotContains(self.client.get(self.detail), "/transition/")
        for url in (self.approve, self.reject):
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url, {"notes": "No"}).status_code, 403)
        self.record.refresh_from_db()
        self.assertEqual(self.record.state, "new")
        self.notify.assert_not_called()

    def test_only_exposed_methods_and_visible_objects_are_reachable(self):
        for slug in ("send", "save", "delete", "_state", "missing"):
            self.assertEqual(
                self.client.post(self.url + f"transition/{slug}/").status_code, 403
            )
        for title, status in (("Private", 404), ("Hidden", 403)):
            Review.objects.update(title=title)
            self.assertEqual(self.client.post(self.approve).status_code, status)
        self.notify.assert_not_called()

    def test_conflict_rolls_back_the_form_and_commit_hooks(self):
        stale = Review.objects.get(pk=self.record.pk)
        Review.objects.update(state="approved")
        with patch.object(DetailModelView, "get_object", return_value=stale):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(self.reject, {"notes": "Too late"})
        self.assertEqual(response.status_code, 409)
        self.assertFalse(list(get_messages(response.wsgi_request)))
        self.record.refresh_from_db()
        self.assertEqual((self.record.state, self.record.notes), ("approved", ""))
        self.notify.assert_not_called()
