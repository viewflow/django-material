"""Rank the English Atlas entries when the demo runs on PostgreSQL.

Set MATERIAL_POSTGRES_DB to an existing database and run the usual migrate,
loaddata and runserver commands with `uv run --with 'psycopg[binary]' manage.py`.

For a larger PostgreSQL catalog, import the same OCEAN_DOCUMENT in models.py
and add the following index to Ocean.Meta before making a migration::

    indexes = [GinIndex(OCEAN_DOCUMENT, name="ocean_search")]

GinIndex comes from django.contrib.postgres.indexes. Choose the language of
the text here so the query and indexed expression use the same dictionary.
"""

from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector

LANGUAGE = "english"
OCEAN_DOCUMENT = SearchVector("name", weight="A", config=LANGUAGE) + SearchVector(
    "description", weight="B", config=LANGUAGE
)


def search_oceans(queryset, search_term):
    query = SearchQuery(search_term, search_type="websearch", config=LANGUAGE)
    return (
        queryset.alias(document=OCEAN_DOCUMENT)
        .filter(document=query)
        .order_by(SearchRank(OCEAN_DOCUMENT, query).desc(), "pk")
    )
