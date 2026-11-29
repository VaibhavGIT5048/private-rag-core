"""Avatar and organization icon settings, validated on the server.

An avatar is settings (a style, three palette indexes, parts and an initials switch), never an uploaded image: the interface draws it with
the bundled Avatune styles. An organization icon is a Lucide icon on a colour or initials on a colour (a logo is a separate, checked upload,
see org_logos.py). The server accepts only what the pickers can produce, so nothing else can be stored or later rendered.

The allowed lists are generated from the bundles the interface ships (avatar_options.json: every style and the part names each one has;
org_icon_options.json: the icon names in each set). Regenerate them with the bundle; Citely-Modernist-Next-Final/tests checks they match.
"""
from __future__ import annotations

import json
from pathlib import Path

_HERE = Path(__file__).parent
OPTIONS: dict[str, dict[str, list[str]]] = json.loads((_HERE / "avatar_options.json").read_text())
ICONS: dict[str, list[str]] = json.loads((_HERE / "org_icon_options.json").read_text())

SKIN_TONES, HAIR_COLOURS, BACKGROUNDS, ORG_COLOURS = 12, 13, 8, 8      # the picker's palettes (12 skin tones, 13 hair colours, 8 backgrounds)
_AVATAR_KEYS = {"theme", "skin", "hairColor", "bg", "parts", "initials"}


class AvatarError(ValueError):
    """The settings are not ones the picker can produce."""


def _index(value, size: int, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < size:
        raise AvatarError(f"{what} is not one of the picker's choices.")
    return value


def clean_avatar(value) -> dict:
    """The avatar exactly as the picker writes it, or AvatarError. Unknown keys are refused, never carried along."""
    if not isinstance(value, dict) or set(value) != _AVATAR_KEYS:
        raise AvatarError("An avatar has a style, skin, hair colour, background, parts and initials, and nothing else.")
    theme = value["theme"]
    if not isinstance(theme, str) or theme not in OPTIONS:
        raise AvatarError("That avatar style is not offered.")
    if not isinstance(value["initials"], bool):
        raise AvatarError("Initials is on or off.")
    parts = value["parts"]
    if not isinstance(parts, dict):
        raise AvatarError("Parts are an object.")
    for kind, name in parts.items():
        if not isinstance(kind, str) or kind not in OPTIONS[theme] or not isinstance(name, str) or name not in OPTIONS[theme][kind]:
            raise AvatarError("That part is not offered for this style.")
    return {"theme": theme, "skin": _index(value["skin"], SKIN_TONES, "The skin tone"),
            "hairColor": _index(value["hairColor"], HAIR_COLOURS, "The hair colour"), "bg": _index(value["bg"], BACKGROUNDS, "The background"),
            "parts": dict(parts), "initials": value["initials"]}


def clean_org_icon(value) -> dict:
    """An icon (a Lucide icon on a colour) or initials on a colour, or AvatarError. A logo is never set here: only a checked upload sets it."""
    if not isinstance(value, dict):
        raise AvatarError("An icon is an object.")
    kind = value.get("kind")
    if kind == "mono" and set(value) == {"kind", "color"}:
        return {"kind": "mono", "color": _index(value["color"], ORG_COLOURS, "The colour")}
    if kind == "icon" and set(value) == {"kind", "set", "name", "color"}:
        group, name = value["set"], value["name"]
        if not isinstance(group, str) or group not in ICONS or not isinstance(name, str) or name not in ICONS[group]:
            raise AvatarError("That icon is not offered.")
        return {"kind": "icon", "set": group, "name": name, "color": _index(value["color"], ORG_COLOURS, "The colour")}
    raise AvatarError("That is not an icon the picker offers.")
