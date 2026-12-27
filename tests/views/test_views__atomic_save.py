from django.contrib.auth.models import Group, User
from django.contrib.messages import get_messages
from django.contrib.messages.storage.cookie import CookieStorage
from django.db import models, transaction
from django.db.models.signals import post_save
from django.forms.models import BaseInlineFormSet
from django.test import RequestFactory, TransactionTestCase

from material.forms import ForeignKeyFormField, InlineFormSetField, ModelForm
from material.views import CreateModelView, UpdateModelView


class Project(models.Model):
    name = models.CharField(max_length=80)
    group = models.ForeignKey(Group, on_delete=models.CASCADE)
    members = models.ManyToManyField(User)


class Task(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    title = models.CharField(max_length=80)


class Note(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    text = models.CharField(max_length=80)


class GroupForm(ModelForm):
    class Meta:
        model = Group
        fields = ["name"]


class ProjectForm(ModelForm):
    group = ForeignKeyFormField(GroupForm)
    tasks = InlineFormSetField(model=Task, fields=["title"])
    notes = InlineFormSetField(model=Note, fields=["text"])

    class Meta:
        model = Project
        fields = ["name", "members"]


class FailingNotes(BaseInlineFormSet):
    def save(self, commit=True):
        super().save(commit=commit)
        raise RuntimeError("Failed after saving notes")


class FailingProjectForm(ProjectForm):
    notes = InlineFormSetField(model=Note, fields=["text"], formset=FailingNotes)


class AtomicSaveTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("admin")
        self.data = {
            "name": "New project",
            "members": [self.user.pk],
            "form-group-name": "New group",
            "formset-tasks-TOTAL_FORMS": 1,
            "formset-tasks-INITIAL_FORMS": 0,
            "formset-tasks-0-title": "New task",
            "formset-notes-TOTAL_FORMS": 1,
            "formset-notes-INITIAL_FORMS": 0,
            "formset-notes-0-text": "New note",
        }

    def submit(self, view, form_class, **kwargs):
        self.request = RequestFactory().post("/", self.data)
        self.request.user = self.user
        self.request._messages = CookieStorage(self.request)
        return view.as_view(model=Project, form_class=form_class)(
            self.request, **kwargs
        )

    def test_create_rolls_back_the_entire_form(self):
        with self.assertRaisesMessage(RuntimeError, "Failed after saving notes"):
            self.submit(CreateModelView, FailingProjectForm)

        self.assertFalse(Group.objects.exists())
        self.assertFalse(Project.objects.exists())
        self.assertFalse(Task.objects.exists())
        self.assertFalse(Note.objects.exists())
        self.assertFalse(Project.members.through.objects.exists())
        self.assertFalse(list(get_messages(self.request)))

    def test_update_restores_edits_membership_and_deleted_rows(self):
        group = Group.objects.create(name="Original group")
        project = Project.objects.create(name="Original project", group=group)
        member = User.objects.create_user("member")
        project.members.add(member)
        task = Task.objects.create(project=project, title="Original task")
        self.data.update(
            {
                "formset-tasks-INITIAL_FORMS": 1,
                "formset-tasks-0-id": task.pk,
                "formset-tasks-0-DELETE": "on",
            }
        )

        with self.assertRaisesMessage(RuntimeError, "Failed after saving notes"):
            self.submit(UpdateModelView, FailingProjectForm, pk=str(project.pk))

        project.refresh_from_db()
        self.assertEqual(project.name, "Original project")
        self.assertEqual(project.group.name, "Original group")
        self.assertEqual(list(project.members.all()), [member])
        self.assertEqual(list(project.task_set.all()), [task])
        self.assertFalse(Note.objects.exists())
        self.assertFalse(list(get_messages(self.request)))

    def test_success_saves_the_parent_once_and_notifies_after_commit(self):
        saves = []

        def record_save(sender, created, **kwargs):
            saves.append(created)

        post_save.connect(record_save, sender=Project)
        self.addCleanup(post_save.disconnect, record_save, sender=Project)
        with transaction.atomic():
            response = self.submit(CreateModelView, ProjectForm)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(saves, [True])
            project = Project.objects.get()
            self.assertEqual(project.group.name, "New group")
            self.assertEqual(list(project.members.all()), [self.user])
            self.assertEqual(project.task_set.get().title, "New task")
            self.assertEqual(project.note_set.get().text, "New note")
            self.assertFalse(list(get_messages(self.request)))

        self.assertEqual(len(list(get_messages(self.request))), 1)

    def test_outer_rollback_discards_the_success_message(self):
        with transaction.atomic():
            self.submit(CreateModelView, ProjectForm)
            transaction.set_rollback(True)

        self.assertFalse(Project.objects.exists())
        self.assertFalse(list(get_messages(self.request)))
