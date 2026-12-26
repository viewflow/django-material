# Development Guidelines for Django Material

CRUD pages for Django on the web components of the sibling project `../material`
(npm `advanced-material-web`). Viewflow will use this package for its interface,
so names and template blocks stay the same as in viewflow.

## Commands

Use `uv` for Python packages.

- `uv run manage.py runserver`: the demo, user `admin` / `admin` after
  `migrate` and `loaddata users atlas`
- `uv run manage.py test --settings=tests.settings`: all tests, about a second
- `uv run black material tests demo` and `uv run ruff check material tests demo`
- `uv build`: the package. There is no frontend build.

## Structure

- `material/urls`: `Site` > `Application` > viewsets, the menu comes from them
- `material/views`: list, create, update, detail, delete, bulk actions
- `material/forms`: layouts, fields and widgets. `renderers.py` turns a Django
  widget into a `material-*` tag, and its `ValueLayout` puts the values of an
  object into the layout of the form
- `material/templates/material`: three base templates and the pages. Keep them
  compact, keep the names of the blocks
- `material/static/material/css/django-material.css`: the page layout, classes
  start with `mf-`
- `material/static/material/js/django-material.js`: everything that the
  components and htmx don't do. Plain JavaScript, no build
- Pages change by `hx-boost` on `<body>`. The files with `data-track` have to be
  the same on both pages, otherwise the browser loads the next page in full
- `material/theme.py`: Google's colour scheme from `Site.primary_color`, and the
  colours for `Site.brand_areas`
- `demo/`: the example site, `tests/test_demo.py` opens all its pages. Its panel
  "Branding" is in `demo/branding`, a visitor tries the options of `Site` there

## Look

- Follow Google's Material 3 Expressive exactly, take sizes, states and motion
  from the components. No second look, no own shapes or fonts
- Fix a component in `../material`, not here with CSS
- Rows, forms and panels are `--mf-sheet` on `--mf-window`, without borders and
  lines. The sheet is the lighter one of the two, in the dark theme too
- The user chooses the theme and the zoom, the root font size, in their menu. So
  sizes are in `rem`, and colours are the ones of the theme
- The brand is a setting of `Site`. An area is a word in `data-brand` of
  `<body>`, its styles are at the end of `django-material.css`. The page takes
  the logo and the colours from `branding`, not from `site`

## Accessibility and security

WCAG 2.2 AA and a strict Content Security Policy, and nobody who uses the package
has to write code for it. The rules are in `docs/accessibility.md` of `../material`.

- No inline `<style>`, `<script>`, `style=""` or `onclick`. A `<script>` or a
  `<link>` in a base template has `{% csp_nonce_attr %}`
- Every control has a name. The parts of one field have different ones, see
  `labels` in `renderers.py`. So do the pages: one `<h1>` and an own `<title>`
- After a change of the page the focus goes somewhere sensible, see `focusFirst` in
  `django-material.js`. A message that matters stays until the user closes it
- Not by colour alone. What only a background shows needs a transparent `outline`
  for the high contrast mode, and what belongs to the screen is hidden in
  `@media print`

## Files that come from elsewhere

- From `../material`: `cdn/material.min.js`, `css/material.css` and
  `css/theme.css`. The two projects change together and this one works with the
  library as it is there now, not with its last release. After a change in
  `../material` run `npm run build` in it, copy the three files over and commit
  them here too. Never edit the copies
- `js/htmx.min.js` is htmx 4.0.2, `dist/htmx.min.js` of npm `htmx.org`
- After an update put the version and the license into `THIRD_PARTY_LICENSES.md`

## Translations

- Texts of the pages: in `material/` run `django-admin makemessages --all
  --no-location --no-obsolete --ignore=static`, translate, then
  `django-admin compilemessages`. Commit the `.mo` files too
- `djangojs.po` has the texts of `django-material.js` and of the components.
  `makemessages` can't read the minified library, so add new ones by hand

## Comment Guidelines
- Module docstrings: 1-2 lines explaining core purpose/function
- Class docstrings: Single line explaining role/responsibility
- Method docstrings: Brief description of function and parameters
- Inline comments: Only for non-obvious code or key functionality
- Use concise language, avoid excessive verbosity
- For form renderers, document template context variables

## Git Workflow
- To commit, always use this exact format with `--author` flag:
  ```
  git commit --author="Claude AI <claude@anthropic.com>" -m "Commit message"
  ```
- IMPORTANT: 
  - The `--author="Claude AI <claude@anthropic.com>"` flag MUST be included exactly as shown
  - This is required for GitHub to properly attribute commits to Claude
  - DO NOT use Co-Authored-By trailers instead of `--author`, as they don't change the commit author
- All feature/fix commits should be done under Claude's name
