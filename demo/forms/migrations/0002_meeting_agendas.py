from datetime import timedelta

import django.core.validators
import django.db.models.deletion
from django.db import migrations, models
from django.utils import timezone


def sample_agenda(apps, schema_editor):
    Agenda = apps.get_model("forms", "Agenda")
    Topic = apps.get_model("forms", "Topic")
    alias = schema_editor.connection.alias
    next_week = timezone.localtime() + timedelta(days=7)
    agenda = Agenda.objects.using(alias).create(
        meeting="Willow Creek Music Festival planning",
        starts_at=next_week.replace(hour=10, minute=0, second=0, microsecond=0),
    )
    for subject, presenter, minutes in [
        ("Choose a backup venue in case of rain", "Maya Chen", 15),
        ("Agree on sound check times for both stages", "Sam Rivera", 15),
        ("Assign volunteers to the welcome desk", "Alex Martin", 10),
        ("Confirm decisions and follow-up dates", "Maya Chen", 5),
    ]:
        Topic.objects.using(alias).create(
            agenda=agenda, subject=subject, presenter=presenter, minutes=minutes
        )


class Migration(migrations.Migration):

    dependencies = [
        ("forms", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="Agenda",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("meeting", models.CharField(max_length=150)),
                ("starts_at", models.DateTimeField(blank=True, null=True)),
            ],
        ),
        migrations.CreateModel(
            name="Topic",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("subject", models.CharField(max_length=200)),
                ("presenter", models.CharField(blank=True, max_length=100)),
                (
                    "minutes",
                    models.PositiveSmallIntegerField(
                        validators=[django.core.validators.MinValueValidator(1)]
                    ),
                ),
                (
                    "agenda",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="topics",
                        to="forms.agenda",
                    ),
                ),
            ],
            options={
                "order_with_respect_to": "agenda",
            },
        ),
        # Retire the old demo without dropping books that visitors have edited.
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.DeleteModel(name="Chapter"),
                migrations.DeleteModel(name="Book"),
            ],
        ),
        migrations.RunPython(sample_agenda, migrations.RunPython.noop),
    ]
