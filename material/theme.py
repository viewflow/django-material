# Copyright (c) 2017-2026, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

"""
Google's colour scheme from the colour of a brand, see `Site.primary_color`.

A role is a hue and a chroma of CAM16 with a lightness of L*a*b*, that is what
Google calls HCT, and the lightness is the tone. The scheme is "fidelity": the
`primary-container` is the exact colour of the brand, and the tones around it
move away as far as a readable text needs. Only on a dark page a darker colour than
Google's own containers gets their tone. The neutral colours take their tint from
`Site.neutral_color` or, by default, the primary colour.
"""

import re
from functools import lru_cache
from math import atan2, copysign, cos, pi, radians, sin, sqrt

# The primary colour of `theme.css`
DEFAULT_COLOR = "#415f91"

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

# Hue and chroma
ERROR = (25, 84)

# Role: palette, light tone, dark tone, and both for a user who has asked the
# system for more contrast
ROLES = {
    "background": ("neutral", 98, 6, 98, 6),
    "on-background": ("neutral", 10, 90, 10, 90),
    "surface": ("neutral", 98, 6, 98, 6),
    "on-surface": ("neutral", 10, 90, 0, 100),
    "surface-tint": ("primary", 40, 80, 40, 80),
    "surface-variant": ("variant", 90, 30, 90, 30),
    "on-surface-variant": ("variant", 30, 80, 0, 100),
    "outline": ("variant", 50, 60, 18, 95),
    "outline-variant": ("variant", 80, 30, 31, 79),
    "shadow": ("neutral", 0, 0, 0, 0),
    "scrim": ("neutral", 0, 0, 0, 0),
    "inverse-surface": ("neutral", 20, 90, 20, 90),
    "inverse-on-surface": ("neutral", 95, 20, 100, 0),
    "inverse-primary": ("primary", 80, 40, 80, 31),
    "surface-dim": ("neutral", 87, 6, 75, 6),
    "surface-bright": ("neutral", 98, 24, 98, 34),
    "surface-container-lowest": ("neutral", 100, 4, 100, 0),
    "surface-container-low": ("neutral", 96, 10, 95, 12),
    "surface-container": ("neutral", 94, 12, 90, 20),
    "surface-container-high": ("neutral", 92, 17, 85, 25),
    "surface-container-highest": ("neutral", 90, 22, 80, 30),
}
for name in ("primary", "secondary", "tertiary", "error"):
    ROLES |= {
        name: (name, 40, 80, 18, 95),
        f"on-{name}": (name, 100, 20, 100, 0),
        f"{name}-container": (name, 90, 30, 31, 79),
        f"on-{name}-container": (name, 30, 90, 100, 3),
    }
for name in ("primary", "secondary", "tertiary"):
    ROLES |= {
        f"{name}-fixed": (name, 90, 90, 31, 90),
        f"on-{name}-fixed": (name, 10, 10, 100, 0),
        f"{name}-fixed-dim": (name, 80, 80, 21, 80),
        f"on-{name}-fixed-variant": (name, 30, 30, 100, 5),
    }


def _multiply(matrix, vector):
    return [sum(a * b for a, b in zip(row, vector)) for row in matrix]


def _factor(hue):
    return (cos(radians(hue) + 2) + 3.8) / 4 * 50000 / 13 * BACKGROUND


def _luminance(tone):
    return 100 * ((tone + 16) / 116) ** 3 if tone > 8 else tone * 2700 / 24389


def _tone(luminance):
    if luminance > 8 * 2700 / 24389:
        return 116 * (luminance / 100) ** (1 / 3) - 16
    return luminance * 24389 / 2700


def _hct(color):
    """The hue in degrees, the chroma and the tone of a `#rrggbb` or a `#rgb`."""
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
    a, b = (11 * red - 12 * green + blue) / 11, (red + green - 2 * blue) / 9
    hue = atan2(b, a) * 180 / pi % 360
    gray = (40 * red + 20 * green + blue) / 20 * BACKGROUND / WHITE
    chroma_part = (20 * _factor(hue) * sqrt(a * a + b * b)) / (
        20 * red + 20 * green + 21 * blue + 6.1
    )
    chroma = chroma_part**0.9 * CHROMA_FACTOR * sqrt(gray**EXPONENT)
    return hue, chroma, _tone(sum(x * y for x, y in zip(LUMINANCE, linear)))


def _linear_rgb(hue, chroma, luminance):
    """The colour in linear RGB, None if a screen can't show it."""
    angle, factor = radians(hue), _factor(hue)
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
    if not 0 < tone < 98.5:
        return "#ffffff" if tone > 0 else "#000000"
    luminance = _luminance(tone)

    rgb = _linear_rgb(hue, chroma, luminance) if chroma else [luminance] * 3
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


def _vivid_tone(hue, chroma, tones):
    """The first of the tones where a screen can show the chroma, or most of it."""
    best = 0
    for tone in tones:
        shown = _hct(_color(hue, chroma, tone))[1]
        if chroma - shown < 0.4 or shown < best:
            break
        best = shown
    return tone


def _pair(tone, dark):
    """
    The tones of a container and of the role it belongs to.

    They are 10 apart, and the container isn't in the fifties, where neither a
    white nor a black text is easy to read.
    """
    if 50 <= tone < 60:
        tone = 60 if dark else 49
    if dark:
        return min(max(tone, 30), 90), min(100, max(80, tone + 10))
    return max(tone, 10), max(0, min(40, tone - 10))


def _text(tone):
    """The tone of a text: white, or almost black where white is hard to read."""
    luminance = _luminance(tone) + 5
    if 105 / luminance >= 4.5:
        return 100
    return min(10, _tone(luminance / 4.5 - 5) - 0.4)


def _secondary_chroma(chroma):
    return max(chroma - 32, chroma / 2)


def color_scheme(
    primary=None, secondary=None, tertiary=None, high_contrast=False, *, neutral=None
):
    """
    The colours of the light and of the dark theme, by the role.
    """
    hue, chroma, tone = _hct(primary or DEFAULT_COLOR)
    calm_hue, calm_chroma = _hct(secondary)[:2] if secondary else (hue, chroma)
    surface_hue, surface_chroma = _hct(neutral)[:2] if neutral else (hue, chroma)
    tint = min(surface_chroma / 4, 10)
    palettes = {
        "primary": (hue, chroma),
        "secondary": (calm_hue, _secondary_chroma(calm_chroma)),
        "tertiary": _hct(tertiary)[:2] if tertiary else ((hue + 60) % 360, 24),
        "neutral": (surface_hue, tint),
        "variant": (surface_hue, tint + 2),
        "error": ERROR,
    }
    # Up to a chroma of 3 the grays are warmer than the gray of a screen
    for name in ("secondary", "neutral", "variant"):
        if palettes[name][1] < 3:
            palettes[name] = (palettes[name][0], 0)

    schemes = []
    for dark in (False, True):
        column = 1 + dark + 2 * high_contrast
        tones = {role: row[column] for role, row in ROLES.items()}
        exact = {}
        if not high_contrast:
            # Google goes on until the chroma is there, but then a selected row of
            # a red brand looks like an error
            calm = range(30, 41) if dark else range(90, 79, -1)
            tones["secondary-container"] = _vivid_tone(*palettes["secondary"], calm)
            exact["primary"] = tone
            if tertiary:
                exact["tertiary"] = _hct(tertiary)[2]
        for name, container in exact.items():
            container, tones[name] = _pair(container, dark)
            tones[f"{name}-container"] = container
            tones[f"on-{name}-container"] = _text(container)
        scheme = {}
        for role, role_tone in tones.items():
            h, c = palettes[ROLES[role][0]]
            # At the same tone both colours can clip to the same RGB.
            # Derive the quieter one from the chroma the screen can show.
            if (
                not secondary
                and role.startswith("secondary")
                and tones[role.replace("secondary", "primary")] == role_tone
            ):
                shown = _hct(_color(hue, chroma, role_tone))[1]
                c = min(c, _secondary_chroma(shown))
            scheme[role] = _color(h, c, role_tone)
        schemes.append(scheme)
    return schemes


def brand_colors(primary=None, high_contrast=False):
    """
    The brand as a large area of the light and of the dark theme.

    That is the exact colour in the light one and the same dark tone for every brand
    in the other one, the text on it, and the tone that it turns to at its other end: a deeper
    one, or a lighter one where a dark text needs it.
    """
    hue, chroma, tone = _hct(primary or DEFAULT_COLOR)
    if high_contrast:
        tone = min(tone, 30)
    result = []
    for area in (tone, 22):
        text, deep = _text(area), max(6, area - 12)
        if text < 100 and deep < 55:
            deep = area + 8
        result.append(
            {
                "brand": _color(hue, chroma, area),
                "on-brand": _color(hue, min(chroma, 16), text),
                "brand-deep": _color(hue, chroma, deep),
            }
        )
    return result


@lru_cache(maxsize=32)
def theme_css(primary=None, secondary=None, tertiary=None, neutral=None):
    """
    The style for a page, it goes after `theme.css`.
    """
    styles = [
        "".join(
            rule
            % ";".join(
                [f"--md-sys-color-{role}:{color}" for role, color in roles.items()]
                + [f"--mf-{role}:{color}" for role, color in brand.items()]
            )
            for rule, roles, brand in zip(
                # On paper the dark theme is light too
                (".light,.dark{%s}", "@media not print{.dark{%s}}"),
                color_scheme(
                    primary, secondary, tertiary, high_contrast, neutral=neutral
                ),
                brand_colors(primary, high_contrast),
            )
        )
        for high_contrast in (False, True)
    ]
    return "{}@media(prefers-contrast:more){{{}}}".format(*styles)
