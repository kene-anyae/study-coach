"""The checks of tools/build_package.py and tools/start_package.py. No test builds a package."""

import json
import subprocess
import sys
import zipfile
from importlib.metadata import PackageNotFoundError, distribution

import pytest

from tools import build_package, start_package
from tools.build_package import PackageError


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


@pytest.mark.parametrize("content", [None, b"", b'{"Study Coach.exe": 5', b"\xff\xfe"])
def test_find_damaged_file_reports_its_own_list(tmp_path, content):
    (tmp_path / "_internal").mkdir()
    if content is not None:
        (tmp_path / "_internal" / "files.json").write_bytes(content)
    assert start_package.find_damaged_file(tmp_path) == "_internal/files.json"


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
    monkeypatch.setattr(build_package, "find_packages", lambda modules: {"mystery-pkg"})
    monkeypatch.setattr(build_package, "distribution", lambda name: None)
    monkeypatch.setattr(build_package, "find_license_files", lambda package: [])
    with pytest.raises(PackageError, match="license text of mystery-pkg is missing"):
        build_package.save_licenses({}, tmp_path / "licenses")


def test_save_licenses_adds_our_text_to_the_ones_of_the_package(tmp_path, monkeypatch):
    monkeypatch.setattr(build_package, "find_packages", lambda modules: {"meteorjson"})
    build_package.save_licenses({}, tmp_path / "licenses")
    text = (tmp_path / "licenses" / "meteorjson.txt").read_text(encoding="utf-8")
    assert "Mozilla Public License" in text
    assert "https://github.com/trailofbits/meteorjson" in text
    names = {file.stem for file in (tmp_path / "licenses").iterdir()}
    assert {"Study Coach", "Python", "OpenSSL", "Expat", "mpdecimal", "Zstd", "WebView2"} < names


def test_find_texts_looks_into_every_function():
    source = "def hello():\n    def inner():\n        return 'by ann', r'C:\\Users\\ann'\n"
    texts = build_package.find_texts(compile(source, "window/example.py", "exec"))
    assert {"window/example.py", "hello", "inner"} <= set(texts)
    assert build_package.find_private_text("\n".join(texts).encode(), ["ann"]) == "ann"


def test_the_message_names_the_file_with_the_private_text(tmp_path, monkeypatch):
    monkeypatch.setattr(build_package.getpass, "getuser", lambda: "alex")
    home = str(build_package.Path.home()).encode()

    def assert_stops(name, modules):
        with pytest.raises(PackageError, match=rf"in this file: {name}"):
            build_package.check_private_texts(tmp_path, modules)

    # The name alone counts only in our own work. The packages of others have many names in them.
    build_package.check_private_texts(tmp_path, {"anyio": b"by Alex", "window.data": b"nothing"})
    assert_stops("window.data in Study Coach.exe", {"window.data": b"by Alex"})
    assert_stops("anyio in Study Coach.exe", {"anyio": home})

    page = tmp_path / "_internal" / "window" / "page"
    page.mkdir(parents=True)
    (page / "app.js").write_bytes(b"by Alex")
    assert_stops("_internal/window/page/app.js", {})
    (page / "app.js").unlink()

    with zipfile.ZipFile(tmp_path / "library.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("inside.txt", home * 100)
    assert_stops("inside.txt in library.zip", {})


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


@pytest.mark.parametrize(
    "installed, is_enough",
    [
        ({"pyinstaller": "6.22.3", "hooks": "2026.11"}, True),
        ({"pyinstaller": "6.22.3", "hooks": "2026.10"}, False),
        ({"pyinstaller": "6.22.3"}, False),
    ],
)
def test_pyinstaller_is_installed_if_it_is_missing(monkeypatch, tmp_path, installed, is_enough):
    def version(name):
        if name not in installed:
            raise PackageNotFoundError(name)
        return installed[name]

    requirements = tmp_path / "requirements-package.txt"
    requirements.write_text("pyinstaller==6.22.3\nhooks==2026.11\n")
    commands = []
    monkeypatch.setattr(build_package, "REQUIREMENTS", requirements)
    monkeypatch.setattr(build_package, "version", version)
    monkeypatch.setattr(build_package, "run", lambda problem, *command: commands.append(command))
    build_package.install_pyinstaller()
    assert commands == ([] if is_enough else [("pip", "install", "-r", str(requirements))])


def test_changed_files_stop_the_build(tmp_path, monkeypatch):
    def git(*command):
        subprocess.run(["git", *command], cwd=tmp_path, check=True, capture_output=True)

    monkeypatch.setattr(build_package, "PROJECT", tmp_path)
    with pytest.raises(PackageError, match="not a git repository"):
        build_package.check_sources()

    sample = tmp_path / "notes" / "sample.md"
    for file in [sample, tmp_path / "window" / "data.py", tmp_path / "README.md"]:
        file.parent.mkdir(exist_ok=True)
        file.write_text("as it was")
    git("init")
    git("add", ".")
    git("-c", "user.name=a", "-c", "user.email=a", "commit", "-m", "a")
    (tmp_path / "README.md").write_text("this one does not get in")
    build_package.check_sources()

    sample.write_text("my own notes")
    (tmp_path / "window" / "new.py").touch()
    with pytest.raises(PackageError, match=r"(?s)notes/sample\.md.*window/new\.py"):
        build_package.check_sources()

    monkeypatch.setenv("PATH", "")
    with pytest.raises(PackageError, match="Git is needed"):
        build_package.check_sources()


def test_build_leaves_out_no_step(tmp_path, monkeypatch):
    """With a small folder in the place of PyInstaller's work."""
    output = tmp_path / "package"
    folder = output / "Study Coach"
    modules = {name: b"" for name in build_package.MUST_BE_IN}
    extra_files = []

    def run_pyinstaller():
        assert not output.exists()  # the old package must be gone
        page = [file.relative_to(build_package.PROJECT) for file, _ in build_package.FILES.values()]
        for name in page + extra_files:
            file = folder / "_internal" / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        (folder / "Study Coach.exe").write_bytes(b"program")

    monkeypatch.setattr(build_package, "OUTPUT", output)
    monkeypatch.setattr(build_package, "check_sources", lambda: None)
    monkeypatch.setattr(build_package, "install_pyinstaller", lambda: None)
    monkeypatch.setattr(build_package, "run_pyinstaller", run_pyinstaller)
    monkeypatch.setattr(build_package, "read_modules", lambda program: modules)
    monkeypatch.setattr(build_package, "find_packages", lambda modules: set())

    with zipfile.ZipFile(build_package.build()) as archive:
        names = archive.namelist()
    assert "Study Coach/Study Coach.exe" in names
    assert "Study Coach/Study Coach.exe.config" in names
    assert "Study Coach/licenses/Python.txt" in names
    assert start_package.find_damaged_file(folder) is None

    extra_files.append("notes/mine.md")
    with pytest.raises(PackageError, match="notes/mine.md"):
        build_package.build()
    assert not (output / "Study Coach.zip").exists()

    extra_files.clear()
    modules["webview"] = str(build_package.PROJECT).encode()
    with pytest.raises(PackageError, match="webview in Study Coach.exe"):
        build_package.build()


def test_the_command_ends_with_the_message(monkeypatch):
    def build():
        raise PackageError("A reason.")

    monkeypatch.setattr(build_package, "build", build)
    with pytest.raises(SystemExit, match="There is no package. A reason."):
        build_package.main()
