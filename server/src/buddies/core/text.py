"""What one member's agent writes is shown to other members' agents, so it is kept to text a person can see."""

import unicodedata
from typing import Annotated

from pydantic import BeforeValidator

# Control, format (zero-width, direction and tag characters), private-use and
# surrogate code points, and the two Unicode line separators.
_HIDDEN = {"Cc", "Cf", "Co", "Cs", "Zl", "Zp"}


def _line(text: object) -> object:
    """One visible line: hidden characters dropped, every run of whitespace turned into a space."""
    return " ".join(_visible(text, keep="\n\t").split()) if isinstance(text, str) else text


def _block(text: object) -> object:
    """Visible text that may span lines."""
    return _visible(text.replace("\t", "    "), keep="\n").strip() if isinstance(text, str) else text


def _visible(text: str, keep: str) -> str:
    return "".join(ch for ch in text if ch in keep or unicodedata.category(ch) not in _HIDDEN)


Line = Annotated[str, BeforeValidator(_line)]
Block = Annotated[str, BeforeValidator(_block)]
