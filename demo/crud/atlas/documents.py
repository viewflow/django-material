"""Atlas ocean search with Django 6.1.4. Choose one backend after loading the
Atlas fixtures. Set its endpoint in the environment and configure credentials
and TLS in OPENSEARCH_DSL or ELASTICSEARCH_DSL in the project settings.

For OpenSearch set MATERIAL_OPENSEARCH_URL. Tested with django-opensearch-dsl
0.8.0, opensearch-py 3.2.0 and OpenSearch 3.10.1::

    uv run --with django-opensearch-dsl manage.py opensearch index create
    uv run --with django-opensearch-dsl manage.py opensearch document index --refresh
    uv run --with django-opensearch-dsl manage.py runserver

For Elasticsearch set MATERIAL_ELASTICSEARCH_URL. Tested with
django-elasticsearch-dsl 9.0, elasticsearch-py 9.6.2 and Elasticsearch 9.6.0::

    uv run --with django-elasticsearch-dsl manage.py search_index --create
    uv run --with django-elasticsearch-dsl manage.py search_index --populate
    uv run --with django-elasticsearch-dsl manage.py runserver

Search for "ocean" with a minimum area of 20,000,000 km². Two pages of two
oceans should export together. The demo reads two hits per batch. ORM ordering
uses memory and SQL parameters proportional to the number of hits. For a large
catalog, join against a table of ranked IDs.
"""

from django.apps import apps

from .models import Ocean

if apps.is_installed("django_opensearch_dsl"):
    from django_opensearch_dsl import Document, fields
    from django_opensearch_dsl.registries import registry
else:
    from django_elasticsearch_dsl import Document, fields
    from django_elasticsearch_dsl.registries import registry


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
