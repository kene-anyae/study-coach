# The package

This builds a folder and a ZIP file of Study Coach that runs on Windows without Python installed. It does **not** release or publish anything.

## Build command

From the repository root, with the project's virtual environment already installed (`requirements.txt`):

```powershell
.venv\Scripts\python -m tools.build_package
```

`tools/build_package.py` installs PyInstaller (`requirements-package.txt`) if the pinned version is missing, deletes any old `package/`, builds `package\Study Coach\`, verifies the output, and writes `package\Study Coach.zip`. Git ignores `/package/`.

`pytest` and `setuptools` (plus `_pytest` and `pygments`) are excluded so unused test and build dependencies do not inflate the package.

## What is inside `Study Coach.zip`

| Path | Purpose |
|---|---|
| `Study Coach.exe` | Starts `tools/start_package.py`, checks `_internal/files.json`, and then runs `window.__main__` |
| `Study Coach.exe.config` | Enables `<loadFromRemoteSources enabled="true"/>` so .NET loads WebView2 and pythonnet assemblies from a ZIP marked as downloaded from the internet (`ZoneId=3`) |
| `_internal/` | Bundled Python 3.14 runtime, required packages, `window/page/` assets, `notes/sample.md`, and `files.json` (file-size manifest) |
| `licenses/` | License texts for Study Coach, Python, WebView2, the two bundled fonts, and every bundled package (build stops if any license text is missing) |

## Automatic checks during the build

Before creating the ZIP, `tools/build_package.py` checks that:

1. Required modules are bundled (`window`, `coach`, `webview`, `httpx`, `ollama`, `pydantic`, `langchain_ollama`) and excluded ones are absent (`exercises`, `tests`, `langgraph`, `playwright`, `pytest`, `setuptools`).
2. Every file served by `window/server.py` exists under `_internal/`.
3. No notes other than `_internal/notes/sample.md`, and no `.log`, `.env`, `.db`, or `.sqlite` files, are included.
4. No local username, home directory, project path, or Python installation path appears in any bundled module, file, or archive (checked in UTF-8 and UTF-16-LE).
5. A license text is written into `licenses/` for Python, WebView2, the bundled fonts, Study Coach, and every discovered package. `tools/licenses/` holds texts for packages that do not ship one in their wheel (`WebView2.txt`, `proxy_tools.txt`).

## Integrity check at startup

`tools/start_package.py` compares every file in the package against the sizes recorded in `_internal/files.json`. If a file is missing or changed (for example removed by a virus scanner), it shows a message box telling the user to delete the folder and extract the ZIP again. Saved topics and progress live separately in `%LOCALAPPDATA%\StudyCoach`.

## What Windows shows at the first start

Because the executable has no paid code-signing certificate:

- **Microsoft Defender SmartScreen** usually shows "Windows protected your PC". The user must click **More info** and then **Run anyway**.
- **Smart App Control** (on newer Windows 11 installs where it is enabled) blocks unsigned executables with no override button. Only code signing avoids this.

## Measurements (2027-01-01, Windows 11)

| Metric | Value |
|---|---|
| Build time (`tools.build_package`) | `60.4 s` |
| Unpacked folder (`package\Study Coach`) | `42.3 MB` (`42,347,578` bytes) |
| ZIP archive (`package\Study Coach.zip`) | `23.1 MB` (`23,122,429` bytes) |
| License files in `licenses/` | `48` (no `pytest.txt` or `Pygments.txt`) |
| Window title appeared (`ZoneId=3` on all extracted files, Python removed from `PATH`, fresh `STUDY_COACH_DATA`) | `6.40 s` (cold, closed cleanly, `0` leftover processes, no `errors.log`, `study.sqlite` created) |
| Window title appeared (unmarked folder, Python removed from `PATH`) | `1.77 s` first run, `1.54 s` second run (note: closed immediately for timing, before WebView2 finished painting) |

## Not tested yet

- A full study round with a live Ollama model inside the packaged executable (Ollama was not running during verification).
- Unpacking with Windows Explorer right-click **Extract All** and clicking through SmartScreen on a separate clean Windows 11 PC (the test above copied the ZIP, applied `ZoneId=3` with PowerShell, unpacked with `Expand-Archive`, applied `ZoneId=3` to the extracted files, and launched with `UseShellExecute = $false`).
- GitHub Actions build of the package.
