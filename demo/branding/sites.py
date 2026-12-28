"""A visitor of the demo tries the branding options of `Site` in a panel."""

import re
from copy import copy

from django.http import QueryDict

from material.urls import Site, menu_path
from material.urls.sites import BRAND_AREAS

from .views import SiteIndex

COLOR = re.compile("#[0-9a-f]{6}")


class DemoSite(Site):
    """The options are the first look, `panel.js` keeps the visitor's in a cookie."""

    index_path = menu_path(
        "", SiteIndex.as_view(), name="index", title="Home", icon="home"
    )
    logo_type = "icon"
    own_color = None

    logos = {"icon": "Icon and title", "title": "Title", "picture": "Picture"}

    # The primary colour, some with an accent
    presets = {
        "": "Default",
        "#0b4f9e": "Blue",
        "#00703c": "Green",
        "#8c1d40": "Burgundy",
        "#37474f": "Graphite",
        "#111111": "Black",
        "#0b4f9e #ffb000": "Blue with yellow",
        "#14284b #00b8a9": "Dark blue with turquoise",
        "#00563f #f28c28": "Green with orange",
    }

    def get_branding(self, request):
        branding = copy(self)
        cookie = getattr(request, "COOKIES", {}).get("branding")
        if cookie is not None:
            choice = QueryDict(cookie)
            branding.title = choice.get("title", "").strip()[:40] or self.title
            colors = COLOR.findall(choice.get("colors", ""))
            branding.primary_color, branding.tertiary_color, *_ = *colors, None, None
            own, *_ = *COLOR.findall(choice.get("own", "")), branding.colors
            branding.own_color = None if own in self.presets else own
            areas = choice.getlist("areas")
            branding.brand_areas = [area for area in BRAND_AREAS if area in areas]
            if choice.get("logo") in self.logos:
                branding.logo_type = choice["logo"]
        return branding

    @property
    def colors(self):
        return " ".join(filter(None, [self.primary_color, self.tertiary_color]))
