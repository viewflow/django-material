# Copyright (c) 2017-2026, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

"""
Google's colour scheme from the colour of a site, see `Site.primary_color`.

A role is a hue and a chroma of CAM16 with a lightness of L*a*b*, that is what
Google calls HCT. The numbers are the ones of the Material Theme Builder, its
theme for `DEFAULT_COLOR` is `theme.css`.
"""

import re
from functools import lru_cache
from math import atan2, copysign, cos, pi, radians, sin, sqrt

DEFAULT_COLOR = "#769cdf"

# What an eye sees of a linear RGB colour on a screen in a usual room, and back
EYE_FROM_RGB = (
    (0.001200833568784504, 0.002389694492170889, 0.0002795742885861124),
    (0.0005891086651375999, 0.0029785502573438758, 0.0003270666104008398),
    (0.00010146692491640572, 0.0005364214359186694, 0.0032979401770712076),
)
RGB_FROM_EYE = (
    (1373.2198709594231, -1100.4251190754821, -7.278681089101213),
    (-271.815969077903, 559.6580465940733, -32.46047482791194),
    (1.9622899599665666, -57.173814538844006, 308.7233197812385),
)
LUMINANCE = (0.2126, 0.7152, 0.0722)

# The viewing conditions of CAM16
WHITE, BACKGROUND, SURROUND = 29.980997194447333, 1.0169191804458755, 0.69
EXPONENT = SURROUND * 1.909169568483652
CHROMA_FACTOR = (1.64 - 0.29**0.18418651851244416) ** 0.73

# Palette: how far is the hue, what is the chroma
PALETTES = {
    "primary": (0, 36),
    "secondary": (0, 16),
    "tertiary": (60, 24),
    "neutral": (0, 6),
    "variant": (0, 8),
}
ERROR = (25, 84)

# Role: palette, light tone, dark tone
ROLES = {
    "background": ("neutral", 98, 6),
    "on-background": ("neutral", 10, 90),
    "surface": ("neutral", 98, 6),
    "on-surface": ("neutral", 10, 90),
    "surface-tint": ("primary", 40, 80),
    "surface-variant": ("variant", 90, 30),
    "on-surface-variant": ("variant", 30, 80),
    "outline": ("variant", 50, 60),
    "outline-variant": ("variant", 80, 30),
    "shadow": ("neutral", 0, 0),
    "scrim": ("neutral", 0, 0),
    "inverse-surface": ("neutral", 20, 90),
    "inverse-on-surface": ("neutral", 95, 20),
    "inverse-primary": ("primary", 80, 40),
    "surface-dim": ("neutral", 87, 6),
    "surface-bright": ("neutral", 98, 24),
    "surface-container-lowest": ("neutral", 100, 4),
    "surface-container-low": ("neutral", 96, 10),
    "surface-container": ("neutral", 94, 12),
    "surface-container-high": ("neutral", 92, 17),
    "surface-container-highest": ("neutral", 90, 22),
}
for name in ("primary", "secondary", "tertiary", "error"):
    ROLES |= {
        name: (name, 40, 80),
        f"on-{name}": (name, 100, 20),
        f"{name}-container": (name, 90, 30),
        f"on-{name}-container": (name, 30, 90),
    }
for name in ("primary", "secondary", "tertiary"):
    ROLES |= {
        f"{name}-fixed": (name, 90, 90),
        f"on-{name}-fixed": (name, 10, 10),
        f"{name}-fixed-dim": (name, 80, 80),
        f"on-{name}-fixed-variant": (name, 30, 30),
    }


def _multiply(matrix, vector):
    return [sum(a * b for a, b in zip(row, vector)) for row in matrix]


def _hue(color):
    """The hue of a `#rrggbb` or a `#rgb` colour, in degrees."""
    if not re.fullmatch("#([0-9a-fA-F]{3}){1,2}", color):
        raise ValueError(f"The colour has to be a #rrggbb: {color!r}")
    color = color[1:] if len(color) == 7 else "".join(c * 2 for c in color[1:])
    channels = [int(color[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [
        100 * (c / 12.92 if c <= 0.040449936 else ((c + 0.055) / 1.055) ** 2.4)
        for c in channels
    ]
    eye = [abs(value) ** 0.42 for value in _multiply(EYE_FROM_RGB, linear)]
    red, green, blue = (400 * value / (value + 27.13) for value in eye)
    return (
        atan2((red + green - 2 * blue) / 9, (11 * red - 12 * green + blue) / 11)
        * 180
        / pi
    )


def _linear_rgb(hue, chroma, luminance):
    """The colour in linear RGB, None if a screen can't show it."""
    angle = radians(hue)
    factor = (cos(angle + 2) + 3.8) / 4 * 50000 / 13 * BACKGROUND
    lightness = sqrt(luminance) * 11

    for step in range(5):
        chroma_part = (chroma / sqrt(lightness / 100) / CHROMA_FACTOR) ** (1 / 0.9)
        gray = WHITE * (lightness / 100) ** (1 / EXPONENT) / BACKGROUND
        size = (23 * (gray + 0.305) * chroma_part) / (
            23 * factor + 11 * chroma_part * cos(angle) + 108 * chroma_part * sin(angle)
        )
        a, b = size * cos(angle), size * sin(angle)
        eye = (
            (460 * gray + 451 * a + 288 * b) / 1403,
            (460 * gray - 891 * a - 261 * b) / 1403,
            (460 * gray - 220 * a - 6300 * b) / 1403,
        )
        rgb = _multiply(
            RGB_FROM_EYE,
            [
                copysign(max(0, 27.13 * abs(v) / (400 - abs(v))) ** (1 / 0.42), v)
                for v in eye
            ],
        )
        if min(rgb) < 0:
            return None
        found = sum(a * b for a, b in zip(LUMINANCE, rgb))
        if step == 4 or abs(found - luminance) < 0.002:
            return rgb if max(rgb) <= 100.01 else None
        lightness -= (found - luminance) * lightness / (2 * found)


@lru_cache(maxsize=1024)
def _color(hue, chroma, tone):
    """A `#rrggbb` with the chroma, or with the highest one a screen can show."""
    if tone in (0, 100):
        return "#000000" if tone == 0 else "#ffffff"
    luminance = 100 * ((tone + 16) / 116) ** 3 if tone > 8 else tone * 2700 / 24389

    rgb = _linear_rgb(hue, chroma, luminance)
    if rgb is None:
        low, high = 0, chroma
        for _ in range(20):
            middle = (low + high) / 2
            shown = _linear_rgb(hue, middle, luminance)
            if shown is None:
                high = middle
            else:
                low, rgb = middle, shown

    channels = (
        c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
        for c in (value / 100 for value in rgb)
    )
    return "#" + "".join(f"{min(255, max(0, round(c * 255))):02x}" for c in channels)


def color_scheme(primary=None, secondary=None):
    """
    The colours of the light and of the dark theme, by the role.
    """
    hue = _hue(primary or DEFAULT_COLOR)
    palettes = {
        name: ((hue + shift) % 360, chroma)
        for name, (shift, chroma) in PALETTES.items()
    }
    palettes["error"] = ERROR
    if secondary:
        palettes["secondary"] = (_hue(secondary) % 360, PALETTES["secondary"][1])

    light, dark = {}, {}
    for role, (palette, light_tone, dark_tone) in ROLES.items():
        light[role] = _color(*palettes[palette], light_tone)
        dark[role] = _color(*palettes[palette], dark_tone)
    return light, dark


@lru_cache(maxsize=32)
def theme_css(primary=None, secondary=None):
    """
    The style for a page, it goes after `theme.css`.
    """
    return "".join(
        f".{name}{{"
        + ";".join(f"--md-sys-color-{role}:{color}" for role, color in colors.items())
        + "}"
        for name, colors in zip(("light", "dark"), color_scheme(primary, secondary))
    )
