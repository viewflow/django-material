import django.db.models.deletion
from django.db import migrations, models


def sample_book(apps, schema_editor):
    Book = apps.get_model("forms", "Book")
    Chapter = apps.get_model("forms", "Chapter")
    alias = schema_editor.connection.alias
    book = Book.objects.using(alias).create(title="A Field Guide to Iceland")
    for title in ("Lava fields", "Glaciers", "Hot springs"):
        Chapter.objects.using(alias).create(book=book, title=title)


class Migration(migrations.Migration):

    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Book",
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
                ("title", models.CharField(max_length=150)),
            ],
        ),
        migrations.CreateModel(
            name="Chapter",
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
                ("title", models.CharField(max_length=150)),
                (
                    "book",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="chapters",
                        to="forms.book",
                    ),
                ),
            ],
            options={
                "order_with_respect_to": "book",
            },
        ),
        migrations.RunPython(sample_book, migrations.RunPython.noop),
    ]
