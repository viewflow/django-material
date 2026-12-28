"""Review a saved meeting agenda before sharing it with participants."""

from django_fsm import State, this

from material.contrib.fsm import ModelTransitionView

from .models import Agenda


class AgendaReview:
    stage = State(Agenda.Status)

    def __init__(self, agenda):
        self.agenda = agenda

    @stage.getter()
    def get_stage(self):
        return self.agenda.status

    @stage.setter()
    def set_stage(self, stage):
        self.agenda.status = stage

    @stage.on_success()
    def save(self, transition, source, target):
        self.agenda.save(update_fields=["status", "review_note"])

    def can_review(self, user):
        return user.is_staff and user.has_perm("forms.change_agenda")

    @stage.transition(
        source=Agenda.Status.PENDING,
        target=Agenda.Status.APPROVED,
        label="Approve agenda",
        conditions=[lambda flow: flow.agenda.topics.exists()],
        permission=this.can_review,
    )
    def approve(self):
        self.agenda.review_note = ""

    @stage.transition(
        source=Agenda.Status.PENDING,
        target=Agenda.Status.REJECTED,
        label="Request changes",
        permission=this.can_review,
    )
    def reject(self):
        """Keep the requested changes entered in the transition form."""

    @stage.transition(
        source=[Agenda.Status.APPROVED, Agenda.Status.REJECTED],
        target=Agenda.Status.PENDING,
        label="Reopen review",
        permission=this.can_review,
    )
    def reopen(self):
        self.agenda.review_note = ""


class ReviewAgenda(ModelTransitionView):
    @property
    def summary_fields(self):
        if self.object.review_note:
            return ("starts_at", "status", "review_note")
        return ("starts_at", "status")

    def form_valid(self, form):
        previous_note = self.object.review_note
        response = super().form_valid(form)
        fields = ["status"]
        if self.object.review_note != previous_note:
            fields.append("review_note")
        self.viewset.log_action(self.request, [self.object], fields=fields)
        return response
