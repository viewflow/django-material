# Django Material

Ready-made list, form and detail pages for your Django models, in Google's
[Material 3 Expressive](https://m3.material.io/) style.

You describe a model in a Python class. Django Material gives you the pages: a
menu, a list with search, filters and bulk actions, forms with validation,
light and dark themes, and a layout for phones. The pages are ordinary Django
templates, so there is no frontend project to build. They follow the
[accessibility and security rules](#accessibility-and-security) that government
offices and large companies ask for.

> **Coming from 1.x?** Version 3 is a new package under the old name. The
> forms, templates and tags of 1.x are gone. If your project uses them, pin
> `django-material<2`. The code of 1.x is in the
> [`v1`](https://github.com/viewflow/django-material/tree/v1) branch.

## Install

Python 3.12 and Django 6.1 are the oldest versions that work. Version 3 is an
alpha and isn't on PyPI yet, install it from this repository:

```bash
pip install git+https://github.com/viewflow/django-material
```

```python
INSTALLED_APPS = [
    "material",  # before django.contrib.admin, both have login templates
    "django_filters",
    "django.contrib.admin",
    ...
]
```

The package adds its middleware to the end of `MIDDLEWARE` itself.

## First pages

```python
# urls.py
from django.urls import path
from django.views.i18n import JavaScriptCatalog

from material.contrib.admin import Admin
from material.contrib.auth import AuthViewset
from material.urls import Application, DeleteViewMixin, ModelViewset, Site

from atlas.models import City


class CityViewset(DeleteViewMixin, ModelViewset):
    icon = "location_city"
    model = City
    list_columns = ("name", "country", "population")
    list_filter_fields = ("country", "is_capital")
    list_search_fields = ("name",)


atlas = Application(
    title="Atlas", app_name="atlas", icon="public", viewsets=[CityViewset()]
)

site = Site(title="My site", viewsets=[atlas, Admin()])

urlpatterns = [
    path("accounts/", AuthViewset().urls),
    path("jsi18n/", JavaScriptCatalog.as_view(), name="javascript-catalog"),
    path("", site.urls),
]
```

- `Site` holds the applications of the main menu, `Application` holds the pages
  of one of them.
- `AuthViewset` adds the login, password and profile pages.
- `Admin` opens Django's admin at `/admin/` and adds it to the menu for staff.
- `JavaScriptCatalog` brings the texts and the date formats of the active
  language to the fields. Without it their texts are in English.

Django's own permissions decide who sees what: a user needs the `view_city`
permission to open the list and `change_city` to edit a row. Icons are names from
[Material Symbols](https://fonts.google.com/icons).

## Lists

| Option | What it does |
| --- | --- |
| `list_columns` | Fields, or methods of the viewset or of the model |
| `list_editable` | Fields to edit directly in the list, e.g. `("population",)` |
| `list_optimistic_locking` | Check for concurrent edits when saving the list, on by default |
| `list_object_link_columns` | Columns that link to the object, the first one by default |
| `list_filter_fields`, `list_filterset_class` | The filter panel, by [django-filter](https://django-filter.readthedocs.io/) |
| `list_search_fields` | The search box in the top bar |
| `list_ordering_fields` | The order of the rows |
| `list_group_by`, `list_group_aggregates` | A model field and named aggregates for each group |
| `list_groups_collapsed`, `list_group_accordion` | Start folded or allow only one group open at a time |
| `list_paginate_by` | Rows on a page, 25 by default |
| `list_paginate_by_group` | Count whole groups instead of rows when paginating |
| `list_page_actions`, `list_bulk_actions` | Your own actions for the page and for the selected rows |

Add a mixin to get more pages: `DetailViewMixin` for a read-only page of the
object, `DeleteViewMixin` for deleting one object or the selected ones.
`ReadonlyModelViewset` has only the list and the detail page.

If `django-filter` reports a validation error, the list shows the filter errors
and no rows. Set `strict_filter = False` on a `ListModelView` to apply the valid
fields even when another field has an error. Bulk actions and exports always
reject invalid filters with HTTP 400, including on the confirmation page.

### Grouping rows

Group by one field, including a foreign key. Sorting a column orders the rows
within each group. The group header shows totals for every matching object the
user can see, including rows on other pages.

```python
from django.db.models import Count, Sum
from material.urls import ModelViewset


class Orders(ModelViewset):
    model = Order
    list_columns = ("number", "amount")
    list_group_by = "supplier"
    list_group_aggregates = {"orders": Count("pk"), "total": Sum("amount")}
```

Use model fields in aggregate expressions. The totals query uses the filtered
object IDs so that several matches in a related filter count each order once.
Override `get_group_totals(keys)` on the list view for custom calculations.

By default groups start open and can continue on the next page. Set
`list_groups_collapsed = True` to start folded and `list_group_accordion = True`
to keep at most one group open. Sorting and paging preserve the choices in the
current browser tab.

For small groups, set `list_paginate_by_group = True` and `list_paginate_by = 15`
to show up to 15 complete groups per page. This loads all their rows, even
when folded. Selection and export still operate on individual objects.
For a `ListModelView`, use the same settings without the `list_` prefix.
Try **CRUD sample → Cities → Group by country** in the Atlas demo.

### Editing rows together

Set `list_editable` on a viewset or use `Column("population", editable=True)`.
Choose fields outside the columns that link to the object. The list saves only
the rows you edit. If somebody else changes an editable field in the same row,
the page shows the current value and keeps your edits. Review them and save
again. Until then, no row in the batch is saved.

The list signs a snapshot of each editable row. No model changes are needed.
If you have a revision field, you can also detect changes outside the editable
columns by overriding `get_row_version(self, obj)` on your `ListModelView`
to return `obj.updated_at`, for example. Custom templates must render the
hidden fields of each row.

Set `list_optimistic_locking = False` on the viewset or
`optimistic_locking = False` on the list view to disable the check. In that
case, submitting an old page can overwrite changes even in untouched rows.

## The page of an object

One template shows the objects of all models. The values are where the form has
the fields, in the same rows and groups, and what the form doesn't have comes
after them. To arrange the page in another way, give the viewset a
`detail_layout`. An object, a file and an address are links, an empty value is a
dash.

At the side are the lists that refer to the object, with the number of rows: a
country has a link to its cities. For that the other list needs a filter by the
field, here `list_filter_fields = ["country"]` in `CityViewset`.

## Forms

Without any settings a form shows its fields one under another. A layout puts
them into rows and groups:

```python
from material.forms import AjaxModelSelect, FieldSet, Layout, Row, Span


class CityViewset(DeleteViewMixin, ModelViewset):
    model = City
    form_layout = Layout(
        Row("name", Span("country", desktop=4)),
        FieldSet("Details", "population", "is_capital"),
    )
    form_widgets = {"country": AjaxModelSelect(lookups=["name__istartswith"])}
```

`form_class` takes a form of your own. The parts work outside of viewsets too:
inherit from `material.forms.Form` or `ModelForm`, and print the form with
`{% load material %}{% render form form.layout %}`.

`FieldSet("Details", "population", collapsed=True)` makes a section that opens.
While it is closed, it lists the names of its fields. In your own template the
same section is plain HTML, with any content inside:

```html
<details class="mf-fieldset">
  <summary class="md-typescale-title-medium">Delivery
    <span class="mf-contents md-typescale-body-medium">Courier, pickup point</span>
  </summary>
  <div class="mf-column">…</div>
</details>
```

| Widget or field | What it does |
| --- | --- |
| `AjaxModelSelect`, `AjaxMultipleModelSelect` | Suggests objects while the user types |
| `DependentModelSelect` | Options that depend on another field, such as a city on a country |
| `InlineFormSetField`, `ModelFormSetField`, `FormSetField` | Rows that the user can add and remove |
| `FormField`, `ForeignKeyFormField` | A form inside a form |
| `InlineCalendar`, `TotalCounterWidget`, `JSONEditorWiget`, `RichTextWidget` | A calendar on the page, a running total, a JSON editor and a rich text editor |

## Branding

```python
site = Site(
    title="My site",
    logo="mysite/logo.svg",
    primary_color="#0b4f9e",
    brand_areas=("menu", "bar"),
    viewsets=[...],
)
```

| Option | What it does |
| --- | --- |
| `title`, `logo` | The name and the logo in the menu, in the top bar and on the login page. The logo is a static file, the browser tab shows it too. Take a square picture with its own background, like the icon of an app: it fits every look |
| `primary_color` | The colour of your brand. The package makes the whole Material 3 scheme from it, for the light and for the dark theme |
| `secondary_color` | The colour of the current menu item and of the selected rows. By default a calm tone of the primary colour |
| `tertiary_color` | An accent for the main action of a page, such as "Add new" |
| `brand_areas` | The parts of a page that are filled with the colour of your brand |

There are two areas, use none, one or both of them:

| `brand_areas` | What the page looks like |
| --- | --- |
| `()` | The default. The page is neutral, your colour is in the logo, the buttons and the marks |
| `"menu"` | The menu is filled |
| `"bar"` | The top bar is filled |
| `("menu", "bar")` | The menu and the top bar are a frame around the page |

With any of the areas the login page has your colour in the background.

If your logo is a picture that has the name in it, or if you want other markup
there, put your own `material/includes/site_brand.html` into the templates of
your project. An inline SVG takes the colour of the text around it, so one
drawing is enough for the menu, the bar and the login page:

```html
{% load material %}
<a class="mf-brand" href="{% reverse branding 'index' %}" aria-label="{{ branding.title }}">
  <svg viewBox="0 0 96 32" fill="currentColor"><path d="..."/></svg>
</a>
```

If the brand depends on the user, such as on the company they work for, override
`get_branding(request)` of the site. The demo does that in
`demo/branding/sites.py`: the button "Branding" at the top tries all these
options.

## Theme and zoom

The menu of the user has the theme, light, dark or as in the system, and the zoom
of 90, 100 or 110 %. The browser keeps the choice, and Django's admin takes the
same theme. To leave them out, make the block `page-menu-user-settings` empty. To
have one theme for everybody, set the class of the page:

```html
{% extends "material/base_page.html" %}
{% block theme-class %}light{% endblock %}
```

## Accessibility and security

The pages follow [WCAG 2.2](https://www.w3.org/TR/WCAG22/), levels A and AA. Most
laws refer to WCAG: EN 301 549 in the European Union, Section 508 and the ADA in
the United States, GOST R 52872 in Russia. You don't have to switch anything on or
to add attributes:

- **Screen readers.** Fields, columns, buttons and pages have names, taken from
  your models and forms. A form that is refused leads the user to its first wrong
  field, with the error and the hint.
- **Keyboard.** Everything works without a mouse. The first Tab on a page offers to
  skip the menu.
- **Sight.** The pages fit a window 320 pixels wide and a text twice as large. If
  the system asks for more contrast, for the user's own colours or for less motion,
  the pages follow, with your brand too.
- **Paper.** A page is printed in light colours, without the menu and the buttons.

A law looks at the finished site, so check the names, texts and pictures of your
own. What the single components do is in the
[document of the library](https://github.com/viewflow/material/blob/main/docs/accessibility.md).

A strict Content Security Policy works, because the pages have no inline scripts
and styles:

```python
MIDDLEWARE = [..., "django.middleware.csp.ContentSecurityPolicyMiddleware"]
SECURE_CSP = {"default-src": ["'self'"]}
```

So does a policy with [nonces](https://docs.djangoproject.com/en/6.1/howto/csp/) and
`'strict-dynamic'`.

The pages ask only your server, the fonts and the icons are in the package. Apart
from the cookies of Django, the browser keeps only what the page needs: the cookie
`mf_rail` for the menu, the theme and the zoom in `localStorage`, and, until the tab
is closed, the selected rows and the open filter in `sessionStorage`.

If something is a barrier for you or your users, open an
[issue](https://github.com/viewflow/django-material/issues) or write to
support@viewflow.zohodesk.com. For vulnerabilities, see [SECURITY.md](SECURITY.md).

## Templates

There are three base templates:

- `material/base.html`: an empty page with the styles and the scripts
- `material/base_page.html`: the menu, the top bar, the title and a place for
  the content
- `material/base_lockscreen.html`: a card in the middle, for login pages

```html
{% extends "material/base_page.html" %}

{% block page-title %}Report{% endblock %}

{% block content %}
  <material-card>
    <material-button href="/report.pdf">Download</material-button>
  </material-card>
{% endblock %}
```

All `material-*` elements of the
[Material web components](https://github.com/viewflow/material) work on every
page. To change one list or form page, put a template next to your app:
`atlas/city_list.html`, `city_form.html`, `city_detail.html` or
`city_confirm_delete.html`. Extend the original from `material/views/` and
override only the block you need.

Links and forms open the next page with [htmx 4](https://four.htmx.org/), without
a full reload, and your own `hx-*` attributes work on every page. Put
`hx-boost="false"` on a link or a form to leave it to the browser. For the menu
link of a viewset or an application set `boost_disabled = True`.

To add your own pages to the menu, use `menu_path` instead of `path` in the
`urlpatterns` of an application.

## More

- **Import and export.** Install `django-material[import-export]`, add
  `import_export` to `INSTALLED_APPS`, and use `ImportViewsetMixin` and
  `ExportViewsetMixin` from `material.contrib.import_export`.
- **Step-by-step forms.** Install `django-material[wizard]`. The wizard views of
  django-formtools get their template from the package.
- **Forms for JSON fields.** Install `django-material[jsonstore]` for
  `EmbeddedFormField` and `EmbeddedFormSetField`.
- **Your own look for a widget.** Set
  `MATERIAL = {"WIDGET_RENDERERS": {"myapp.MyWidget": "myapp.MyRenderer"}}`.

The interface comes in English, Chinese (simplified), French, German, Italian,
Japanese, Kazakh, Korean, Portuguese, Russian, Serbian and Spanish.

## Development

```bash
uv sync
uv run manage.py migrate
uv run manage.py loaddata users atlas
uv run manage.py runserver
uv run manage.py test --settings=tests.settings
```

The demo opens at http://127.0.0.1:8000/, the user is `admin` with the password
`admin`.

## License

AGPL v3 with the additional permission from
[LICENSE_EXCEPTION](LICENSE_EXCEPTION). A commercial license without the terms
of the AGPL is in [COMM-LICENSE](COMM-LICENSE), see
[viewflow.io](https://viewflow.io/). The licenses of the fonts and of htmx are in
[THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
