import re
from importlib import metadata

# Licences that ask no more than that their notice is kept, as packages name them.
FREE = ("MIT", "BSD", "Apache", "ISC", "PSF", "Unlicense")

# The ones that ask more, each of them read. Used as they come, unchanged, they ask
# nothing of the server's own code, and their text travels inside the package.
READ = {
    "psycopg": "LGPL-3.0-only",
    "psycopg-binary": "LGPL-3.0-only",
    "psycopg-pool": "LGPL-3.0-only",
    "certifi": "Mozilla Public License 2.0 (MPL 2.0)",
}


def licence(package: metadata.Distribution) -> str:
    said = package.metadata
    named = [line.rpartition(" :: ")[2] for line in said.get_all("Classifier", []) if line.startswith("License ::")]
    # The oldest of the three fields sometimes holds a whole licence: its first line names it.
    return said.get("License-Expression") or "; ".join(named) or said.get("License", "").partition("\n")[0]


def free(said: str) -> bool:
    return all(any(name in part for name in FREE) for part in re.split(r" AND |; ", said))


def test_nothing_is_installed_under_a_licence_nobody_read():
    found = {package.metadata["Name"]: licence(package) for package in metadata.distributions()}
    assert {name: said for name, said in found.items() if not free(said)} == READ
