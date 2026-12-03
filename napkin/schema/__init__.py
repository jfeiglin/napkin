"""The schemas that the compiler reads: the library, a folder's units and the edit document. They are
files of the package, so a checkout and an installed wheel read the same bytes."""

from pathlib import Path

# The folder of the schemas: `<name>.schema.json` for each name.
FOLDER = Path(__file__).resolve().parent


def path(name):
    """The file of the schema `name` (`library`, `scenario-units` or `edits`)."""
    return FOLDER / f'{name}.schema.json'
