import re
from pathlib import PurePosixPath


def covers(entry: str, file: str) -> bool:
    """Whether one of a lesson's `paths` applies to a file, both relative to the repo root.

    An entry is a file, a directory, or a glob. One without a slash matches by
    name at any depth, the way a .gitignore line does.
    """
    entry = str(PurePosixPath(entry.strip()))
    if entry == ".":
        return False
    if file == entry or file.startswith(entry + "/"):
        return True
    path = PurePosixPath(file)
    if "/" not in entry:
        return path.match(entry)
    # Reading a glob is slow, and most can be told apart by what comes before their first wildcard.
    start = re.match(r"[^*?[]*", entry)[0]
    return str(path).startswith(start) and path.full_match(entry)


def plain_entries(file: str) -> set[str]:
    """The entries that cover a file by naming it, in full or by its last part, or a directory above it."""
    path = PurePosixPath(file)
    named = {str(path), path.name, *map(str, path.parents)}
    return named | {f"{name}/" for name in named}
