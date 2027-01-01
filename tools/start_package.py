"""The start of Study Coach inside the package.

If a virus scanner has taken a file away, the window could open and stay empty, or wait for the
model forever. So first this looks whether every file is there.
"""

import json
import runpy
import sys
from pathlib import Path

from window.native import show_message


def find_damaged_file(folder: Path) -> str | None:
    """Return the first file that is missing or has another size than in the list of the build."""
    files = "_internal/files.json"
    try:
        sizes = json.loads((folder / files).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return files
    for name, size in sizes.items():
        file = folder / name
        if not file.is_file() or file.stat().st_size != size:
            return name
    return None


if __name__ == "__main__":
    damaged = find_damaged_file(Path(sys.executable).parent)
    if damaged:
        show_message(
            f"A file of Study Coach is missing or damaged:\n{damaged}\n\n"
            "Delete this folder and extract the ZIP file again. Your topics and your progress are "
            "in another folder and stay."
        )
    else:
        runpy.run_module("window", run_name="__main__")
