# Third-party code in this package

The files are in `material/static/material/`.

| What | Where | License |
| --- | --- | --- |
| [Material web components](https://github.com/viewflow/material/tree/bd5cbeac58f1fbc36fdb8577796b4d73fcc41669) 27.1.0 with group accordion support | `js/material.min.js`, `css/material.css`, `css/theme.css` | AGPL-3.0-or-later with the same additional permission |
| The runtime of [Stencil](https://stenciljs.com) | in `js/material.min.js` | MIT, see below |
| Parts of [material-web](https://github.com/material-components/material-web), Copyright Google LLC | in `js/material.min.js` | Apache-2.0 |
| [htmx](https://four.htmx.org) 4.0.2 | `js/htmx.min.js` | 0BSD |
| [Dagre](https://github.com/dagrejs/dagre) 1.1.5 including Graphlib 2.2.4 | `js/dagre.min.js` | MIT, see below |
| [Material Symbols](https://fonts.google.com/icons), Copyright Google LLC | `fonts/material-symbols-outlined.woff2` | Apache-2.0, `fonts/material-symbols-LICENSE.txt` |
| [Roboto](https://github.com/googlefonts/roboto-classic), Copyright 2011 The Roboto Project Authors | `fonts/roboto-*.woff2` | OFL-1.1, `fonts/roboto-OFL.txt` |

The method and the constants of the colour scheme in `material/theme.py` come from
[material-color-utilities](https://github.com/material-foundation/material-color-utilities),
Copyright Google LLC, Apache-2.0.

The optional Great Lakes demo includes [OpenLayers 10.9.0](https://github.com/openlayers/openlayers/releases/tag/v10.9.0)
in `demo/forms/static/forms/ol/` (BSD-2-Clause, see `LICENSE.md` there).
The GeoJSON is a clipped and simplified extract of [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/)
public domain data. It uses the 1:50m lakes, populated places, country and
province boundaries, and 1:10m rivers.

## Stencil

```
The MIT License (MIT)

Copyright (c) 2019-present Drifty Co.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
```

## Dagre and Graphlib

```
Copyright (c) 2012-2014 Chris Pettitt

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
```
