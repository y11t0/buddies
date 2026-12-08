import re

_WORD = re.compile(r"[^\W_]+")
_HUMP = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def searchable(text: str) -> str:
    """Append the words inside paths and identifiers, so `src/api/stripeHandler.ts` is found by `stripe handler`.

    Postgres indexes a path or a camelCase name as a single token. Lessons and
    queries both pass through here, so their parts match as ordinary words.
    """
    extra = []
    for token in text.split():
        words = [part for word in _WORD.findall(token) for part in _parts(word)]
        if len(words) > 1:
            extra.extend(words)
    return " ".join([text, *extra])


def _parts(word: str) -> list[str]:
    humps = _HUMP.split(word)
    return [word, *humps] if len(humps) > 1 else [word]
