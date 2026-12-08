from pathlib import PurePosixPath


def covers(entry: str, file: str) -> bool:
    """Whether one of a lesson's `paths` applies to a file, both relative to the repo root.

    An entry is a file, a directory, or a glob. One without a slash matches by
    name at any depth, the way a .gitignore line does.
    """
    entry = entry.strip().removeprefix("./").rstrip("/")
    if not entry:
        return False
    if file == entry or file.startswith(entry + "/"):
        return True
    path = PurePosixPath(file)
    return path.full_match(entry) or ("/" not in entry and path.match(entry))
