r"""Builds the package: a ZIP file with Study Coach that runs without Python.

    .venv\Scripts\python -m tools.build_package

The result is package\Study Coach.zip. docs/window/package.md describes it.
"""

import getpass
import json
import marshal
import re
import shutil
import subprocess
import sys
import zipfile
from importlib.metadata import (
    Distribution,
    PackageNotFoundError,
    distribution,
    packages_distributions,
    version,
)
from pathlib import Path
from types import CodeType

from window.server import FILES, PAGE, PROJECT

NAME = "Study Coach"
OUTPUT = PROJECT / "package"
REQUIREMENTS = PROJECT / "requirements-package.txt"

# The license texts that do not come along by themselves.
MORE_LICENSES = PROJECT / "tools" / "licenses"

FONTS = {"Atkinson Hyperlegible": "atkinson-OFL.txt", "Gabarito": "gabarito-OFL.txt"}

# PyInstaller takes along every package that is mentioned somewhere. Nothing in the window uses
# these: two are for tests, Pygments is for the command line of httpx, and setuptools builds cffi.
NOT_USED = ["pytest", "_pytest", "pygments", "setuptools"]

MUST_BE_IN = {"window", "coach", "webview", "httpx", "ollama", "pydantic", "langchain_ollama"}
MUST_NOT_BE_IN = {"exercises", "tests", "langgraph", "playwright", *NOT_USED}

# What goes into the package from this folder. The page is in `window`.
SOURCES = ["window", "coach", "tools", "notes/sample.md"]

# The modules and files in it that are our own work, and not the work of others.
OURS = (
    "window",
    "coach",
    "start_package",
    "_internal/window/",
    "_internal/notes/",
    "_internal/files.json",
    f"{NAME}.exe.config",
)

# The endings of notes, and of the files in which the coach saves something.
PRIVATE_ENDINGS = re.compile(r"\.(md|log|env|(db|sqlite)(-\w+)?)$", re.IGNORECASE)

# Windows marks the files of a ZIP from the internet, and .NET refuses to load marked files.
# This setting allows it. It has to be next to the program and have the program's name.
CONFIG = """<?xml version="1.0" encoding="utf-8"?>
<configuration><runtime><loadFromRemoteSources enabled="true"/></runtime></configuration>
"""


class PackageError(Exception):
    """The package cannot be built, or something is wrong with it. The message says what."""


def main() -> None:
    try:
        file = build()
    except PackageError as error:
        sys.exit(f"\nThere is no package. {error}")
    print(f"\n{file} is ready: {file.stat().st_size / 1_000_000:.0f} MB.")


def build() -> Path:
    """Build the package, check it, and return its ZIP file."""
    delete_old_package()
    check_sources()
    install_pyinstaller()
    run_pyinstaller()

    folder = OUTPUT / NAME
    program = folder / f"{NAME}.exe"
    modules = read_modules(program)
    program.with_name(f"{program.name}.config").write_text(CONFIG, encoding="utf-8")
    save_licenses(modules, folder / "licenses")
    save_list_of_files(folder)

    check_modules(modules)
    check_page(folder)
    check_notes(folder)
    check_private_texts(folder, modules)
    return Path(shutil.make_archive(str(folder), "zip", root_dir=OUTPUT, base_dir=NAME))


# The steps of the build


def delete_old_package() -> None:
    if not OUTPUT.exists():
        return
    try:
        shutil.rmtree(OUTPUT)
    except OSError as error:
        raise PackageError(
            f"The old one cannot be deleted. Close everything that uses it: {error.filename}"
        ) from error


def check_sources() -> None:
    """Stop if a file that goes into the package was changed, such as the sample notes."""
    command = ["git", "status", "--porcelain", "--", *SOURCES]
    try:
        git = subprocess.run(
            command, cwd=PROJECT, capture_output=True, encoding="utf-8", errors="replace"
        )
    except FileNotFoundError as error:
        raise PackageError("Git is needed to see whether a file was changed.") from error
    if git.returncode != 0:
        raise PackageError(f"Git cannot say whether a file was changed: {git.stderr.strip()}")
    if git.stdout:
        raise PackageError(
            "These files would get in and are not as in the last commit. Your own notes do not "
            f"belong into notes/sample.md.\n{git.stdout}"
        )


def install_pyinstaller() -> None:
    lines = REQUIREMENTS.read_text(encoding="utf-8").split()
    try:
        if all(version(name) == wanted for name, wanted in (line.split("==") for line in lines)):
            return
    except PackageNotFoundError:
        pass
    run("PyInstaller could not be installed.", "pip", "install", "-r", str(REQUIREMENTS))


def run_pyinstaller() -> None:
    # Only the files that the window needs, so nothing else from these folders gets in.
    files = [file for file, _ in FILES.values()]
    data = [f"--add-data={file};{file.relative_to(PROJECT).parent}" for file in files]
    run(
        "PyInstaller has stopped.",
        "PyInstaller",
        "--windowed",
        f"--name={NAME}",
        f"--icon={PAGE / 'coach.ico'}",
        f"--paths={PROJECT}",
        f"--distpath={OUTPUT}",
        f"--workpath={OUTPUT / 'work'}",
        f"--specpath={OUTPUT / 'work'}",
        "--log-level=WARN",
        "--noupx",  # virus scanners do not like programs that UPX has made smaller
        "--hidden-import=window.__main__",  # start_package.py starts it by its name
        *[f"--exclude-module={name}" for name in NOT_USED],
        *data,
        str(PROJECT / "tools" / "start_package.py"),
    )


def run(problem: str, *command: str) -> None:
    """Run a module of this Python. `problem` is the message if it fails."""
    if subprocess.run([sys.executable, "-m", *command], cwd=PROJECT).returncode != 0:
        raise PackageError(f"{problem} The reason is above.")


def save_licenses(modules: dict[str, bytes], folder: Path) -> None:
    """Write one file with the license texts of Python and of each package."""
    texts = {
        NAME: [PROJECT / "LICENSE"],
        "Python": [Path(sys.base_prefix) / "LICENSE.txt"],
    }
    # Python brings the first four along, and pywebview the last one.
    for name in ["OpenSSL", "Expat", "mpdecimal", "Zstd", "WebView2"]:
        texts[name] = [MORE_LICENSES / f"{name}.txt"]
    for font, file in FONTS.items():
        texts[f"Font {font}"] = [PAGE / "fonts" / file]
    for package in find_packages(modules):
        files = find_license_files(distribution(package))
        texts[package] = [*files, MORE_LICENSES / f"{package}.txt"]  # nearly always not there

    folder.mkdir()
    for name, files in texts.items():
        text = b"\n\n".join(file.read_bytes() for file in files if file.is_file())
        if not text.strip():
            raise PackageError(
                f"The license text of {name} is missing. Look for it on the package's web page "
                f"and save it as {MORE_LICENSES.relative_to(PROJECT) / f'{name}.txt'}"
            )
        (folder / f"{name}.txt").write_bytes(text)


def find_packages(modules: dict[str, bytes]) -> set[str]:
    """Return the name of each package that one of the modules belongs to."""
    packages_of = packages_distributions()  # for example {"yaml": ["PyYAML"]}
    packages = {"pyinstaller"}  # the beginning of our program is its work
    for name in top_names(modules) - sys.stdlib_module_names - {"window", "coach"}:
        if name not in packages_of:
            raise PackageError(f"Nobody knows the license of `{name}`: it is in no package.")
        packages.update(packages_of[name])
    return packages


def find_license_files(package: Distribution) -> list[Path]:
    pattern = re.compile(r"[^/]+\.dist-info/(licenses/.+|(LICEN[CS]E|COPYING|NOTICE)[^/]*)")
    files = [file for file in package.files or [] if pattern.fullmatch(file.as_posix())]
    return [Path(file.locate()) for file in files]


def save_list_of_files(folder: Path) -> None:
    """Write the size of each file into files.json, for start_package.py."""
    sizes = {
        file.relative_to(folder).as_posix(): file.stat().st_size for file in all_files(folder)
    }
    text = json.dumps(sizes, indent=1)
    (folder / "_internal" / "files.json").write_text(text, encoding="utf-8")


# The checks of the result


def check_modules(modules: dict[str, bytes]) -> None:
    names = top_names(modules)
    if missing := MUST_BE_IN - names:
        raise PackageError(
            f"Not in it: {', '.join(sorted(missing))}. Install requirements.txt first."
        )
    if wrong := MUST_NOT_BE_IN & names:
        raise PackageError(f"This does not belong into it: {', '.join(sorted(wrong))}.")


def check_page(folder: Path) -> None:
    for file, _ in FILES.values():
        name = file.relative_to(PROJECT)
        if not (folder / "_internal" / name).is_file():
            raise PackageError(f"A file of the page is missing in it: {name}")


def check_notes(folder: Path) -> None:
    """Stop if there are notes other than the sample, or saved data."""
    for file in all_files(folder):
        name = file.relative_to(folder).as_posix()
        if name == "_internal/notes/sample.md" or "licenses" in file.parts:
            continue
        if file.parent.name == "notes" or PRIVATE_ENDINGS.search(name):
            raise PackageError(f"These could be somebody's notes or data: {name}")


def check_private_texts(folder: Path, modules: dict[str, bytes]) -> None:
    """Stop if a folder of this computer or the name of the account is in the package."""
    contents = {f"{name} in {NAME}.exe": content for name, content in modules.items()}
    for file in all_files(folder):
        contents[file.relative_to(folder).as_posix()] = file.read_bytes()
        if zipfile.is_zipfile(file):
            with zipfile.ZipFile(file) as archive:
                for name in archive.namelist():
                    contents[f"{name} in {file.name}"] = archive.read(name)

    folders = [str(Path.home()), str(PROJECT), sys.base_prefix]
    for name, content in contents.items():
        # The packages of others have many names in them, so "alex" alone says nothing there.
        private = [*folders, getpass.getuser()] if name.startswith(OURS) else folders
        if found := find_private_text(content, private):
            raise PackageError(f"`{found}` is from this computer, and it is in this file: {name}")


def find_private_text(content: bytes, private: list[str]) -> str | None:
    """Return the first of the private texts that is in the content, or None."""
    content = content.lower()
    for wanted in private:
        # Programs for Windows often save text with two bytes for each character. The second one
        # of a usual letter is 0.
        for encoding, zero in [("utf-8", b""), ("utf-16-le", b"\0")]:
            words = [word.encode(encoding).lower() for word in re.split(r"[\\/]+", wanted)]
            if words[-1] not in content:  # nearly always, and much faster than the pattern
                continue
            # A path can also have "/", or two "\" in code.
            pattern = (rb"(?:[\\/]" + zero + rb")+").join(re.escape(word) for word in words)
            if len(words) == 1:  # a name. "ann" is not in "annotated"
                letter = rb"[a-z0-9]" + zero
                pattern = rb"(?<!" + letter + rb")" + pattern + rb"(?!" + letter + rb")"
            if re.search(pattern, content):
                return wanted
    return None


# Reading the result


def all_files(folder: Path) -> list[Path]:
    return [path for path in folder.rglob("*") if path.is_file()]


def top_names(modules: dict[str, bytes]) -> set[str]:
    """Return "window" for the module "window.server". PyInstaller's own ones are left out."""
    names = {name.split(".")[0] for name in modules}
    return {name for name in names if not name.startswith(("pyi", "_pyi", "start_package"))}


def read_modules(program: Path) -> dict[str, bytes]:
    """Return the name of each module that is in the program, and the texts in its code."""
    # Not at the top: the build installs PyInstaller first, and the tests run without it.
    from PyInstaller.archive.readers import CArchiveReader

    archive = CArchiveReader(str(program))
    codes = {}
    for name, (*_, kind) in archive.toc.items():
        if kind == "z":  # an archive inside the archive, with nearly all modules
            inner = archive.open_embedded_archive(name)
            codes |= {name: inner.extract(name) for name in inner.toc}
        else:
            codes[name] = marshal.loads(archive.extract(name))
    return {
        name: "\n".join(find_texts(code)).encode(errors="replace")
        for name, code in codes.items()
        if code  # a folder without __init__.py has none
    }


def find_texts(code: CodeType) -> list[str]:
    """Return all names and texts in compiled code.

    The bytes of the code are not good enough for a search. There, the next thing follows a text
    without a gap, so "ann" can look like a part of "annr".
    """
    texts = [code.co_filename, *code.co_names, *code.co_varnames]
    for value in code.co_consts:
        texts += find_texts(value) if isinstance(value, CodeType) else [str(value)]
    return texts


if __name__ == "__main__":
    main()
