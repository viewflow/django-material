"""A visitor of the demo tries the branding options of `Site` in a panel."""

import re
from copy import copy
from typing import NamedTuple

from django.http import QueryDict

from material.urls import Site, menu_path
from material.urls.sites import BRAND_AREAS

from .views import SiteIndex

COLOR = re.compile("#[0-9a-f]{6}")


class Palette(NamedTuple):
    name: str
    secondary: str | None = None
    neutral: str | None = None


class DemoSite(Site):
    """The options are the first look, `panel.js` keeps the visitor's in a cookie."""

    index_path = menu_path(
        "", SiteIndex.as_view(), name="index", title="Home", icon="home"
    )
    logo_type = "icon"
    own_color = None
    custom = False
    tint = "Auto"

    logos = {"icon": "Icon and title", "title": "Title", "picture": "Picture"}
    tints = {"Auto": None, "Grey": "#808080", "Cool": "#64748b", "Warm": "#9c8760"}

    # The swatches show the primary colour and, if present, the action button.
    presets = {
        "": Palette("Default"),
        "#0b4f9e": Palette("Atlas"),
        "#00704a": Palette("Starbucks", neutral="#9c8760"),
        "#b71d28": Palette("Netflix", secondary="#52647b", neutral="#64748b"),
        "#0058a3 #ffdb00": Palette("IKEA"),
        "#4d148c #ff6600": Palette("FedEx", neutral="#64748b"),
        "#1f2328 #1f883d": Palette("GitHub", secondary="#0969da"),
    }

    def get_branding(self, request):
        branding = copy(self)
        cookie = getattr(request, "COOKIES", {}).get("branding")
        if cookie is not None:
            choice = QueryDict(cookie)
            branding.title = choice.get("title", "").strip()[:40] or self.title
            own = choice.get("own", "").lower()
            branding.own_color = own if COLOR.fullmatch(own) else None
            palette = choice.get("colors", "")
            colors = (
                [branding.own_color] if palette == "custom" else COLOR.findall(palette)
            )
            branding.primary_color, branding.tertiary_color, *_ = *colors, None, None
            preset = self.presets.get(palette)
            if preset:
                branding.secondary_color = preset.secondary
                branding.neutral_color = preset.neutral
            elif branding.primary_color and not branding.tertiary_color:
                branding.custom = True
                branding.own_color = branding.primary_color
            tint = choice.get("tint")
            if self.tints.get(tint):
                branding.tint = tint
                branding.neutral_color = self.tints[tint]
            areas = choice.getlist("areas")
            branding.brand_areas = [area for area in BRAND_AREAS if area in areas]
            if choice.get("logo") in self.logos:
                branding.logo_type = choice["logo"]
            if branding.logo_type != "icon":
                branding.logo = None
        return branding

    @property
    def colors(self):
        if self.custom:
            return "custom"
        return " ".join(filter(None, [self.primary_color, self.tertiary_color]))
