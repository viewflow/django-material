"""Atlas ocean search with Django 6.1.4, django-elasticsearch-dsl 9.0,
elasticsearch-py 9.6.2 and Elasticsearch 9.6.0.

With the Atlas fixtures loaded, set MATERIAL_ELASTICSEARCH_URL to a local
Elasticsearch endpoint. Configure credentials and TLS in ELASTICSEARCH_DSL
in the project settings if required. For a fresh index run::

    uv run --with django-elasticsearch-dsl manage.py search_index --create
    uv run --with django-elasticsearch-dsl manage.py search_index --populate
    uv run --with django-elasticsearch-dsl manage.py runserver

Search for "ocean" with a minimum area of 20,000,000 km². Two pages of two
oceans should export together. The demo reads two hits per batch. ORM ordering
uses memory and SQL parameters proportional to the number of hits. For a large
catalog, join against a table of ranked IDs.
"""

from django_elasticsearch_dsl import Document, fields
from django_elasticsearch_dsl.registries import registry

from .models import Ocean


@registry.register_document
class OceanDocument(Document):
    name = fields.TextField(fields={"raw": fields.KeywordField()})

    class Index:
        name = "material-atlas-oceans"

    class Django:
        model = Ocean
        fields = ["description"]

    def prepare(self, instance):
        # With elasticsearch-py 9.6.2 the default serializer in django-elasticsearch-dsl
        # 9.0 produces empty documents despite the correct field mapping.
        return {"name": instance.name, "description": instance.description}
