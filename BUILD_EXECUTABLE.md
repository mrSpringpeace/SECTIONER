# Building a standalone executable (.exe)

The Windows release is a single `.exe` built with **PyInstaller**.

## 1. Prepare the environment

In the project's virtual environment, install the pinned versions:

```
.venv\Scripts\python -m pip install -r requirements-lock.txt
```

## 2. Build

From the project root:

```
.venv\Scripts\python -m PyInstaller --noconfirm SECTIONER.spec
```

The result is `dist\SECTIONER_vX.Y.Z.exe`, with the version taken from `sectioner/__init__.py`. It takes about two
minutes. The file unpacks itself to a temporary folder at every start.

To get a folder that starts faster, set `SECTIONER_FOLDER=1` before the same command. The whole folder
`dist\SECTIONER_vX.Y.Z` then has to be kept together.

## 3. Check the result

Tests run from source, so they do not see files missing from the package. The executable checks itself:

```
dist\SECTIONER_vX.Y.Z.exe --check report.txt
```

It goes through the window, the torsion process, STEP and Nastran reading, the catalogue and the manual, and writes
`ok` or `FAILED` for each. The exit code is 0 when everything works. Then start the program normally from another
folder.

## 4. Rebuild the manuals

`python tools/build_manuals.py` runs the program for the numbers and pictures and typesets `manuals/src` into the PDF
files in `manuals`. It needs `pip install typst`; the program itself does not. The version is printed in the manuals,
so rebuild them after every change of it; a test compares them with their sources.

## 5. Publish

Attach `LICENSE` and `THIRD_PARTY_LICENSES.txt` to the release next to the `.exe`. The LGPL libraries (Qt, PySide6,
Open CASCADE, GEOS) require their license to go with the program; the same files are also inside the executable.

After changing a version in `requirements-lock.txt`, install it and run `python tools/update_licenses.py`. The test
suite compares the versions.

Before publishing, open the source links of the LGPL libraries at the top of `THIRD_PARTY_LICENSES.txt` and check that
they still lead to the versions used. To replace one of these libraries, install another version of its package and
build again, or build the folder variant and exchange the DLL in it.
