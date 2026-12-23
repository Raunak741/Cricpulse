"""What fans type, made safe to store and show."""

from __future__ import annotations

import re

# Control characters (Postgres cannot store NUL at all), the marks that reverse text direction, and
# invisible spaces. Joiners stay: emoji and several Indian scripts need them.
_UNSEEN = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u00ad\u200b\u200e\u200f\u202a-\u202e\u2060-\u2069\ufeff\ufff9-\ufffb]"
)


def clean(text: str) -> str:
    """One line, single spaces, nothing invisible. May come back empty."""
    return " ".join(_UNSEEN.sub("", text).split())
