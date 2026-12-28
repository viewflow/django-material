from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class Address(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    street = models.CharField("street address", max_length=150)
    unit = models.CharField("apt. or suite", max_length=50, blank=True)
    city = models.ForeignKey("atlas.City", on_delete=models.PROTECT)
    state = models.CharField("state or province", max_length=100, blank=True)
    zip_code = models.CharField("postal code", max_length=20)


class Agenda(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Changes requested"

    meeting = models.CharField(max_length=150)
    starts_at = models.DateTimeField(blank=True, null=True)
    status = models.CharField(
        max_length=12, choices=Status, default=Status.PENDING, editable=False
    )
    review_note = models.TextField("requested changes", default="")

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
