from django.core.validators import MinValueValidator
from django.db import models


class Agenda(models.Model):
    meeting = models.CharField(max_length=150)
    starts_at = models.DateTimeField(blank=True, null=True)

    def __str__(self):
        return self.meeting


class Topic(models.Model):
    agenda = models.ForeignKey(Agenda, related_name="topics", on_delete=models.CASCADE)
    subject = models.CharField(max_length=200)
    presenter = models.CharField(max_length=100, blank=True)
    minutes = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        order_with_respect_to = "agenda"

    def __str__(self):
        return self.subject
