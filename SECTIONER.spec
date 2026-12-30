# PyInstaller: one SECTIONER_vX.Y.Z.exe with everything inside. See BUILD_EXECUTABLE.md.
import os
import sys

sys.path.insert(0, SPECPATH)
from sectioner import __version__

FOLDER = bool(os.environ.get("SECTIONER_FOLDER"))      # a folder instead of one file, starts faster

a = Analysis(
    ["main.py"],
    datas=[("sectioner/data", "sectioner/data"), ("examples", "examples"), ("LICENSE", "."), ("THIRD_PARTY_LICENSES.txt", ".")],
    excludes=["tkinter", "pytest", "PIL", "matplotlib", "IPython", "setuptools"],
)
# Qt parts the program never loads
UNUSED = ("opengl32sw", "Qt6Qml", "Qt6Quick", "Qt6VirtualKeyboard", "Qt6Pdf", "Qt6Network", "qtvirtualkeyboard",
          "networkinformation", "translations")
a.binaries = [b for b in a.binaries if not any(name in b[0] for name in UNUSED)]
a.datas = [d for d in a.datas if not ("PySide6" in d[0] and "translations" in d[0])]
pyz = PYZ(a.pure)
name = f"SECTIONER_v{__version__}"
options = dict(name=name, console=False, icon="sectioner/data/icon.ico", upx=False)
if FOLDER:
    exe = EXE(pyz, a.scripts, exclude_binaries=True, **options)
    coll = COLLECT(exe, a.binaries, a.datas, name=name, upx=False)
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, **options)
