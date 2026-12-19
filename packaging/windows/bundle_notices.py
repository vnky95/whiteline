"""Collect installed dependency license texts for the installer."""
from importlib.metadata import distribution
import os
from pathlib import Path
import shutil
import sys


def main(destination):
    python_license = Path(os.environ.get("WHITELINE_PYTHON_LICENSE", Path(sys.base_prefix) / "LICENSE.txt"))
    shutil.copyfile(python_license, destination / "CPython.txt")
    for name in ("PySide6-Essentials", "shiboken6", "pyinstaller"):
        package = distribution(name)
        license_dir = destination / name
        license_dir.mkdir()
        for file in package.files or ():
            if any(part.lower() == "licenses" for part in file.parts) or file.name.lower().startswith(
                ("license", "copying", "notice")
            ):
                shutil.copyfile(file.locate(), license_dir / file.name)
    for name in ("LGPL-3.0-only.txt", "GPL-3.0-only.txt"):
        shutil.copyfile(Path(__file__).with_name(name), destination / name)
    from PySide6.QtCore import qVersion

    qt_version = qVersion()
    pyside_version = distribution("PySide6-Essentials").version
    (destination / "Qt-source.txt").write_text(
        f"This application uses Qt and Qt for Python {qt_version} under LGPLv3.\n"
        "The libraries are dynamically loaded and may be replaced with compatible builds.\n"
        f"Qt source: https://download.qt.io/official_releases/qt/{qt_version.rsplit('.', 1)[0]}/{qt_version}/submodules/\n"
        f"Qt for Python source: https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-{pyside_version}-src/\n"
        "Third-party notices: https://doc.qt.io/qt-6/licenses-used-in-qt.html\n"
        "https://doc.qt.io/qtforpython-6/licenses.html\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
