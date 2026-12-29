# List columns

Use strings for the usual case. Add a `Column` where the source or the
presentation needs to be explicit. A viewset takes `list_columns` and a
standalone `ListModelView` takes `columns`. Both accept lists and tuples.

```python
from material.views import Column, ListModelView, display

class CityListView(ListModelView):
    @display(description="Country", ordering="country__name")
    def country(self, city):
        return city.country.name

    columns = ("name", Column(view="country"), "population", "country__code")
```

The [Atlas example](../demo/crud/atlas/viewset.py) uses the current request
in that method to link to the country when the user can view it. It loads
the countries with `select_related("country")`.

## Choose the source

For a string, the list checks the view, the viewset, model fields and then
model attributes. `"__str__"` uses the model's string representation.
Explicit columns look only at the named source.

| Declaration | Value |
| --- | --- |
| `Column("country")` | The model field, even when the view has a method called `country` |
| `Column("code", field="country__code")` | A field reached through a foreign key or one-to-one relation |
| `Column(model="formatted_population")` | A property or zero-argument method on the row |
| `Column(view="country")` | The list view's `country(row)`, with `self.request` available |
| `Column(viewset="map")` | The current viewset's `map(row)` |
| `Column(annotation="rank")` | A value added by `queryset.annotate(rank=...)` |
| `Column("initial", value=lambda city: city.name[:1])` | A standalone function of the row |

The first argument is the public key for sorting, links and templates.
It defaults to the source name. Give a standalone function a key. Each key
must be unique. For example, show a single field twice with different formatting.

```python
list_columns = [
    "name",
    "population",
    Column("millions", field="population", description="Millions",
           formatter=lambda n: f"{n / 1_000_000:.2f}"),
]
```

Both population columns order by the same database field. Their URL keys
are `population` and `millions`. The table batches related field lookups
on the current page. Methods and functions manage their own related data.

## Display and editing

- `description`, `ordering`, `column_type`, `boolean` and `empty_value` override
  field defaults and `@display` for this column only. Use a field path or an
  ORM expression for ordering. `ordering=False` disables it. The list's
  `sortable_by` restriction still applies.
- A `formatter` receives the raw non-null value. Use Django's `format_html`
  for HTML. A `template_name` can render a cell with `obj`, `column` and
  `value` in scope. The default `value` includes any object link. The
  [Oceans template](../demo/crud/atlas/templates/atlas/ocean_list.html)
  shows how to customize the same cell via the `list-cell-value` block.
- `link` and `editable` override list defaults for that key. The first
  column links to the object by default. Only a writable, unlinked model
  field under its own name can be edited. For example, the cities inside
  a country use `("name", Column("population", editable=True), "is_capital")`.

## Widths

```python
list_columns = ("name", Column(viewset="map", desktop=2, tablet=2, mobile=1), "area")
```

Map requests 2 of 12 units on desktop, 2 of 8 on tablet and 1 of 4 on mobile.
The breakpoints follow the table container at 45rem and 30rem. The table
reserves space for selection and disclosure controls and shares the rest
among automatic columns. Omit a size for automatic sizing at that breakpoint.
These are hints. Long labels and inputs can need more room.

Named sources keep method binding and subclass overrides intact. A direct
function reference is simpler for a calculation that needs only the row.
Grid spans let a single column request a fraction without assigning weights
to its siblings. The existing responsive table decides which cells move to
the expanded row independently of these widths.
