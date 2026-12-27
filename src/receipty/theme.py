from __future__ import annotations

DEFAULT_THEME = "baby-blue"

#: Valid theme names. Each non-default theme needs a matching block in
#: static/app.css; the default theme's palette lives in the :root rule.
THEMES = ("baby-blue", "green-hunter", "royal-purple")


def resolve(name: str | None) -> str:
    """Return *name* when it is a known theme, otherwise the default."""
    return name if name in THEMES else DEFAULT_THEME