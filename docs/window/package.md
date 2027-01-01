# The package

A ZIP file with Study Coach for somebody who has no Python. It is built and tried, but **not released**. What is missing for that is [at the end](#before-a-release).

## Build it

Get the project with `git clone`, and not as a ZIP file, because the build asks Git whether a file was changed. Do the other steps of "Set it up" in the [README](../../README.md). Then, in the project folder:

```powershell
.venv\Scripts\python -m tools.build_package
```

It takes about a minute and makes `package\Study Coach.zip`. Git ignores the folder `package`, and every build begins by deleting it. The first time, the command also installs PyInstaller, in the version of `requirements-package.txt`.

Warnings about `pycparser` and `tzdata` are normal. If one of [the checks](#what-the-build-checks) finds something, the last line says what, and there is no ZIP.

**The checks do not notice everything.** If PyInstaller forgets a file that a package needs, the ZIP still looks ready. So after every build, and before anybody gets it: extract the ZIP into another folder, start the program there, and do one whole round.

## What is in it

| In the folder `Study Coach` | What it is |
|---|---|
| `Study Coach.exe` | The program. It starts `tools/start_package.py`, and that starts the window |
| `Study Coach.exe.config` | Without it, the window does not open after a download. See [design.md](design.md#the-package) |
| `_internal` | Python, the packages, the page, the sample notes, and `files.json`, a list of all files with their sizes |
| `licenses` | 52 files with license texts: for Study Coach, Python, 4 libraries inside of Python, 43 packages, Microsoft's WebView2 files and the two fonts |

The ZIP has 23 MB and the folder 42 MB:

| Part | MB |
|---|---|
| Python itself, with SQLite and OpenSSL | 23 |
| LangChain, and what it brings along | 8 |
| Pydantic | 7 |
| The window: pywebview and .NET | 3 |
| Study Coach, the licenses and the rest | 1 |

pytest, Pygments and setuptools are left out, which saves 5 MB. Nothing in the window uses them. LangChain loads the rest at every start, so it stays.

**Ollama and the model are not in it.** The window helps with both, as in the version with Python.

## What the build checks

It stops with a message if

- one of the files that go into the package is not as in the last commit. So nobody gives away their own notes in `notes/sample.md` by mistake
- a license text is missing. Those that do not come along by themselves are in `tools/licenses`
- a file of the page is missing
- there are notes other than `notes/sample.md`, or files in which the coach saves something
- your home folder, the project folder or the folder of Python is named in one of the files. It also looks into the program and into ZIP files
- the name of your Windows account is in our own files. In the files of others it would find strangers with the same name
- a package that the window needs is missing, or the exercises, the tests or LangGraph got in

**If it stops because of your account's name:** our own code also has usual words in it. With an account that is named `user`, `max`, `student` or `test`, the build always stops. Use an account with another name.

**On GitHub** the build would stop too. The home folder there is `C:\Users\runneradmin`, and that is named in the downloaded file `_pydantic_core`, because its makers build it on GitHub.

## The first start

1. Windows marks everything that comes from the internet, and "Extract All" passes the mark on to each file.
2. The program has no paid signature, so Windows shows a large colored window: **"Windows protected your PC. Microsoft Defender SmartScreen prevented an unrecognized app from starting."** It has only the button "Don't run". The way on is the link "More info", and then the button "Run anyway".
3. If Smart App Control is on, which is possible on a new Windows 11, Windows blocks the program and there is no such button.

| If a file is missing or damaged | What the student sees |
|---|---|
| Nearly every file, also `files.json`, for example because a virus scanner took it away | `A file of Study Coach is missing or damaged`, its name, and that the ZIP has to be extracted again |
| The whole folder `_internal`, for example because only the program was dragged out of the ZIP | A message of PyInstaller: `Failed to load Python DLL` |
| One of the few files that Python needs for its own start | A message of PyInstaller with technical words |

## What was tried

On 2027-01-01 on one laptop with Windows 11, while other programs were running. The starts, the round and the closing were tried with a `PATH` that has only the folders of Windows, without variables for Python, and from another folder.

| Check | Result |
|---|---|
| ZIP with `ZoneId=3`, extracted by the Explorer | All files have the mark. The window opens with its page |
| The marked `Study Coach.exe` opened by the Explorer, like a double click | The message of SmartScreen, as above. It was closed, and the starts below did not go through the Explorer |
| A round of 5 questions with `qwen3.5:4b` and the sample notes | 3 choices and 2 typed answers, 5 of 5, "Mastered". No `errors.log` |
| Two starts at once | One window. A later start ends after 0.3 seconds and brings the minimized window back |
| Closing | The program ends after 0.2 seconds, all 7 processes after 0.5 |
| Twelve cases of a missing or damaged file | Always a message |
| Ports that are open | Only the one of our own server, on `127.0.0.1` |
| `importlib.util.find_spec` inside the package | Finds `webview`, `httpx`, `ollama`, `pydantic` and `langchain_ollama`, and does not find packages that were left out |

| Time until the picture is there | Seconds |
|---|---|
| The very first start | 5.5 |
| The next ten | 2.4 to 3.3, the middle is 2.9 |
| For comparison: the version with Python, on the same day | 2.8 to 4.1 |

So the package is not slower. The window itself is there about 1.3 seconds before its picture.

**Not tried:** the click on "Run anyway", another computer, a Windows without developer tools, a computer with Smart App Control, and other virus scanners than the one of Windows.

## Before a release

The owner decides whether there will be one. Then these are open:

- **A signature**, or a page that prepares people for the message of Windows.
- **A try on another computer** that never had Python, from the download to a whole round.
- **A version number.** The program has none, and nobody would notice that there is a new one.
- **A way to update.** Today that means: delete the folder, extract the new one. Topics and progress are in `%LOCALAPPDATA%\StudyCoach` and stay.
