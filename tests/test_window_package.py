"""The checks of tools/build_package.py and tools/start_package.py. No test builds a package."""

import json
import marshal
import struct
import sys
import zipfile
import zlib
from importlib.metadata import PackageNotFoundError, distribution

import pytest

from tools import build_package, start_package
from tools.build_package import PackageError


def pack(source):
    """Return Python code as PyInstaller saves it."""
    return zlib.compress(marshal.dumps(compile(source, "window/example.py", "exec")))


def write_program(file, modules, kind=b"s"):
    """Write a program like PyInstaller: with `start_package`, and an inner archive of modules."""
    inner, lines = bytearray(b"PYZ\0" + bytes(8)), []
    for name, source in modules.items():
        code = pack(source)
        lines.append((name, (0, len(inner), len(code))))
        inner += code
    lines.append(("a_folder", (3, len(inner), 0)))
    inner[8:12] = len(inner).to_bytes(4)
    inner += marshal.dumps(lines)

    parts, listed = b"", b""
    for name, part, letter in [
        ("a setting", b"", b"o"),
        ("start_package", pack("def find_damaged_file(): pass"), kind),
        ("PYZ.pyz", bytes(inner), b"z"),
    ]:
        name = name.encode() + b"\0"
        numbers = struct.pack("!IIIIBc", 18 + len(name), len(parts), len(part), 0, 1, letter)
        listed += numbers + name
        parts += part
    size = len(parts) + len(listed) + 88
    end = struct.pack("!III", size, len(parts), len(listed)) + bytes(68)
    file.write_bytes(b"MZ the program" + parts + listed + b"MEI\014\013\012\013\016" + end)


def test_find_damaged_file_accepts_matching_files(tmp_path):
    internal = tmp_path / "_internal"
    internal.mkdir()
    (tmp_path / "Study Coach.exe").write_bytes(b"12345")
    (internal / "page.js").write_bytes(b"abc")
    sizes = {"Study Coach.exe": 5, "_internal/page.js": 3}
    (internal / "files.json").write_text(json.dumps(sizes), encoding="utf-8")

    assert start_package.find_damaged_file(tmp_path) is None


def test_find_damaged_file_reports_missing_or_resized_file(tmp_path):
    internal = tmp_path / "_internal"
    internal.mkdir()
    (tmp_path / "Study Coach.exe").write_bytes(b"1234")
    sizes = {"Study Coach.exe": 5, "_internal/missing.js": 3}
    (internal / "files.json").write_text(json.dumps(sizes), encoding="utf-8")

    assert start_package.find_damaged_file(tmp_path) == "Study Coach.exe"

    (tmp_path / "Study Coach.exe").write_bytes(b"12345")
    assert start_package.find_damaged_file(tmp_path) == "_internal/missing.js"


def test_top_names_drops_submodules_and_pyinstaller_helpers():
    modules = {
        "window.server": b"",
        "coach.model": b"",
        "pyi_rth_inspect": b"",
        "_pyi_rth_utils": b"",
        "start_package": b"",
    }
    assert build_package.top_names(modules) == {"window", "coach"}


def test_check_modules_checks_required_and_forbidden():
    good = {name: b"" for name in build_package.MUST_BE_IN}
    build_package.check_modules(good)

    missing = dict(good)
    del missing["window"]
    with pytest.raises(PackageError, match="window"):
        build_package.check_modules(missing)

    for forbidden in sorted(build_package.MUST_NOT_BE_IN):
        bad = {**good, forbidden: b""}
        with pytest.raises(PackageError, match=forbidden):
            build_package.check_modules(bad)


def test_check_notes_allows_sample_and_licenses_only(tmp_path):
    sample = tmp_path / "_internal" / "notes" / "sample.md"
    sample.parent.mkdir(parents=True)
    sample.write_text("# Sample\n", encoding="utf-8")
    license_doc = tmp_path / "licenses" / "README.md"
    license_doc.parent.mkdir()
    license_doc.write_text("MIT\n", encoding="utf-8")

    build_package.check_notes(tmp_path)

    for bad_path in (
        "_internal/notes/mine.md",
        "errors.log",
        "study.sqlite",
        "study.sqlite-wal",
        ".env",
    ):
        file = tmp_path / bad_path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("secret", encoding="utf-8")
        with pytest.raises(PackageError, match="notes or data"):
            build_package.check_notes(tmp_path)
        file.unlink()


@pytest.mark.parametrize(
    "content, wanted, expected",
    [
        (b"path is C:\\Users\\alex\\repo", r"C:\Users\alex\repo", r"C:\Users\alex\repo"),
        (b"path is c:/users/alex/repo", r"C:\Users\alex\repo", r"C:\Users\alex\repo"),
        (b"path is C:\\\\Users\\\\alex\\\\repo", r"C:\Users\alex\repo", r"C:\Users\alex\repo"),
        ("C:\\Users\\alex".encode("utf-16-le"), r"C:\Users\alex", r"C:\Users\alex"),
        (b"x" + "C:\\Users\\alex".encode("utf-16-le"), r"C:\Users\alex", r"C:\Users\alex"),
        (b"annotated text", "ann", None),
        (b"nothing private here", "alex", None),
        (b"by Alex, 2027", "alex", "alex"),
        ("by Alex, 2027".encode("utf-16-le"), "alex", "alex"),
        ("annotated".encode("utf-16-le"), "ann", None),
        # In compiled code, a letter can stand directly before and after a text.
        (b"<C:\\Users\\alexr", r"C:\Users\alex", r"C:\Users\alex"),
        (b"AC:\\Users\\alex", r"C:\Users\alex", r"C:\Users\alex"),
    ],
)
def test_find_private_text(content, wanted, expected):
    assert build_package.find_private_text(content, [wanted]) == expected


def test_save_licenses_stops_when_a_package_license_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(build_package, "MORE_LICENSES", tmp_path / "more")
    monkeypatch.setattr(build_package, "find_packages", lambda _modules: {"mystery-pkg"})
    monkeypatch.setattr(build_package, "distribution", lambda _name: object())
    monkeypatch.setattr(build_package, "find_license_files", lambda _dist: [])
    monkeypatch.setattr(build_package, "PROJECT", tmp_path)
    monkeypatch.setattr(build_package, "PAGE", tmp_path / "page")
    (tmp_path / "LICENSE").write_text("MIT", encoding="utf-8")
    (tmp_path / "more").mkdir()
    (tmp_path / "more" / "WebView2.txt").write_text("BSD", encoding="utf-8")
    fonts = tmp_path / "page" / "fonts"
    fonts.mkdir(parents=True)
    for file in build_package.FONTS.values():
        (fonts / file).write_text("OFL", encoding="utf-8")
    # Ensure Python LICENSE.txt is found.
    py_license = tmp_path / "python" / "LICENSE.txt"
    py_license.parent.mkdir()
    py_license.write_text("PSF", encoding="utf-8")
    monkeypatch.setattr(sys, "base_prefix", str(tmp_path / "python"))

    with pytest.raises(PackageError, match="mystery-pkg"):
        build_package.save_licenses({}, tmp_path / "out")


def test_read_program_finds_the_texts_of_every_module(tmp_path):
    file = tmp_path / "Study Coach.exe"
    source = "def hello():\n    def inner():\n        return 'by ann', r'C:\\Users\\ann'\n"
    write_program(file, {"window.server": source, "coach": ""})

    modules = build_package.read_program(file)
    assert modules.keys() == {"start_package", "window.server", "coach"}
    assert b"find_damaged_file" in modules["start_package"]
    assert build_package.find_private_text(modules["window.server"], ["ann"]) == "ann"
    assert b"window/example.py" in modules["coach"]


def test_read_program_does_not_skip_what_it_does_not_know(tmp_path):
    file = tmp_path / "Study Coach.exe"
    write_program(file, {}, kind=b"x")
    with pytest.raises(PackageError, match="unknown into the program: start_package"):
        build_package.read_program(file)


def test_the_message_names_the_file_with_the_private_text(tmp_path):
    def check(modules):
        build_package.check_private_texts(tmp_path, modules, ["alex"])

    (tmp_path / "page.js").write_text("nothing")
    check({"window": b"nothing"})
    with pytest.raises(PackageError, match=r"`alex` .*: window in Study Coach\.exe"):
        check({"window": b"by alex"})

    with zipfile.ZipFile(tmp_path / "library.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("inside.txt", "by alex " * 100)
    with pytest.raises(PackageError, match=r"inside\.txt in library\.zip"):
        check({})
    (tmp_path / "library.zip").unlink()
    (tmp_path / "page.js").write_text("by alex")
    with pytest.raises(PackageError, match=r"page\.js"):
        check({})


def test_the_name_of_the_account_and_the_folders_are_private(monkeypatch):
    monkeypatch.setenv("USERNAME", "alex")
    for name in ("LOGNAME", "USER", "LNAME"):  # Python looks at them first
        monkeypatch.delenv(name, raising=False)
    private = build_package.private_texts()
    assert private[0] == "alex"
    assert str(build_package.PROJECT) in private
    assert sys.base_prefix in private


def test_check_page_stops_when_a_file_is_missing(tmp_path):
    files = [file.relative_to(build_package.PROJECT) for file, _ in build_package.FILES.values()]
    for file in files:
        copy = tmp_path / "_internal" / file
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.touch()
    build_package.check_page(tmp_path)
    (tmp_path / "_internal" / "window" / "page" / "run.js").unlink()
    with pytest.raises(PackageError, match=r"run\.js"):
        build_package.check_page(tmp_path)


def test_find_packages_knows_the_package_of_each_module():
    modules = {"yaml.nodes": b"", "json": b"", "window.server": b"", "pyi_rth_inspect": b""}
    assert build_package.find_packages(modules) == {"PyYAML", "pyinstaller"}
    with pytest.raises(PackageError, match="`mystery`"):
        build_package.find_packages({"mystery.part": b""})


def test_find_license_files_takes_all_of_them_and_only_them():
    files = build_package.find_license_files(distribution("packaging"))
    assert {file.name for file in files} == {"LICENSE", "LICENSE.APACHE", "LICENSE.BSD"}
    assert all(file.is_file() for file in files)
    assert build_package.find_license_files(distribution("proxy_tools")) == []
    assert (build_package.MORE_LICENSES / "proxy_tools.txt").is_file()


def test_the_list_of_the_build_fits_to_the_check_at_the_start(tmp_path):
    (tmp_path / "_internal" / "window").mkdir(parents=True)
    (tmp_path / "_internal" / "window" / "app.js").write_bytes(b"abc")
    (tmp_path / "Study Coach.exe").write_bytes(b"12345")
    build_package.save_list_of_files(tmp_path)
    assert start_package.find_damaged_file(tmp_path) is None
    (tmp_path / "_internal" / "window" / "app.js").write_bytes(b"ab")
    assert start_package.find_damaged_file(tmp_path) == "_internal/window/app.js"


def test_the_old_package_is_deleted_or_the_message_says_why_not(tmp_path, monkeypatch):
    output = tmp_path / "package"
    monkeypatch.setattr(build_package, "OUTPUT", output)
    build_package.delete_old_package()  # there is none at the first time

    output.mkdir()
    with (output / "Study Coach.exe").open("w"):  # as if the window was still open
        with pytest.raises(PackageError, match=r"Close everything .*Study Coach\.exe"):
            build_package.delete_old_package()
    build_package.delete_old_package()
    assert not output.exists()


@pytest.mark.parametrize("installed", ["6.22.3", "6.0.0", None])
def test_pyinstaller_is_installed_only_if_it_is_missing(monkeypatch, tmp_path, installed):
    def version(name):
        assert name == "pyinstaller"
        if installed is None:
            raise PackageNotFoundError(name)
        return installed

    requirements = tmp_path / "requirements-package.txt"
    requirements.write_text("pyinstaller==6.22.3\n")
    commands = []
    monkeypatch.setattr(build_package, "REQUIREMENTS", requirements)
    monkeypatch.setattr(build_package, "version", version)
    monkeypatch.setattr(build_package, "run", lambda problem, *command: commands.append(command))
    build_package.install_pyinstaller()
    install = ("pip", "install", "-r", str(requirements))
    assert commands == ([] if installed == "6.22.3" else [install])


def test_the_command_ends_with_the_message(monkeypatch):
    def build():
        raise PackageError("A reason.")

    monkeypatch.setattr(build_package, "build", build)
    with pytest.raises(SystemExit, match="There is no package. A reason."):
        build_package.main()
