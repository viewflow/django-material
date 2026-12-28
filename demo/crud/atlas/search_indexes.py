"""Optional Ocean index tested with Django 6.1.4, django-haystack 3.4.0
and Whoosh-Reloaded 2.7.5.

After loading the Atlas fixtures, choose a private index directory and run::

    export MATERIAL_HAYSTACK_PATH="$(mktemp -d)"
    uv run --with django-haystack --with whoosh-reloaded manage.py update_index
    uv run --with django-haystack --with whoosh-reloaded manage.py runserver

Search for Atlantic in Oceans. Run update_index --remove after editing the data.
"""

from haystack import indexes

from .models import Ocean


class OceanIndex(indexes.SearchIndex, indexes.Indexable):
    text = indexes.CharField(document=True)

    def get_model(self):
        return Ocean

    def prepare_text(self, obj):
        return f"{obj.name} {obj.description}"
