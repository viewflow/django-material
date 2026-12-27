from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("atlas", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="ocean",
            name="slug",
            field=models.SlugField(
                blank=True,
                help_text="Leave blank to keep the atlas entry private.",
                null=True,
                unique=True,
                verbose_name="slug",
            ),
        ),
    ]
