"""Tests for tools/build_package.py and tools/start_package.py. None needs PyInstaller."""

import json
import sys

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
