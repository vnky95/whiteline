"""Build native macOS and Linux Whiteline Desktop bundles."""
import argparse
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import zipfile

REPO = Path(__file__).resolve().parents[2]
WINDOWS_PACKAGING = REPO / "packaging" / "windows"


def run(args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def render_icon(work):
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt, QRectF
    from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPixmap
    from PySide6.QtSvg import QSvgRenderer

    application = QGuiApplication([])
    renderer = QSvgRenderer(str(REPO / "src" / "whiteline" / "assets" / "logo-white.svg"))
    iconset = work / "whiteline.iconset"
    iconset.mkdir(parents=True, exist_ok=True)
    for logical_size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            size = logical_size * scale
            pixmap = QPixmap(size, size)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#141414"))
            painter.drawRoundedRect(QRectF(0, 0, size, size), size * 0.2, size * 0.2)
            renderer.render(painter)
            painter.end()
            suffix = "@2x" if scale == 2 else ""
            pixmap.save(str(iconset / f"icon_{logical_size}x{logical_size}{suffix}.png"))
    if sys.platform == "darwin":
        icon = work / "whiteline.icns"
        run(["iconutil", "-c", "icns", str(iconset), "-o", str(icon)])
        return icon
    return iconset / "icon_256x256.png"


def add_licenses(dest):
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    shutil.copyfile(REPO / "LICENSE", dest / "Whiteline.txt")
    run([sys.executable, str(WINDOWS_PACKAGING / "bundle_notices.py"), str(dest)])


def build(output):
    if sys.platform not in ("darwin", "linux"):
        raise SystemExit("Build this package on a native macOS or Linux runner.")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    work = output / "work"
    dist = output / "dist"
    for generated in (work, dist):
        if generated.exists():
            shutil.rmtree(generated)
        generated.mkdir()
    icon = render_icon(work)
    name = "Whiteline Desktop"
    command = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
        "--windowed", "--name", name, "--collect-data", "whiteline", "--distpath", str(dist),
        "--workpath", str(work / "pyinstaller"), "--specpath", str(work), "--icon", str(icon),
    ]
    if sys.platform == "darwin":
        command += ["--osx-bundle-identifier", "org.whiteline.desktop"]
    command.append(str(REPO / "packaging" / "desktop" / "desktop_launcher.py"))
    run(command, cwd=REPO)

    licenses = work / "licenses"
    add_licenses(licenses)
    version = subprocess.check_output(
        [sys.executable, "-c", "from whiteline import __version__; print(__version__)"],
        cwd=REPO, text=True,
    ).strip()
    arch = platform.machine().lower().replace("amd64", "x86_64").replace("aarch64", "arm64")
    if sys.platform == "darwin":
        app = dist / f"{name}.app"
        shutil.copytree(licenses, app / "Contents" / "Resources" / "licenses")
        archive = output / f"Whiteline-Desktop-{version}-macOS-{arch}.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as package:
            for path in app.rglob("*"):
                package.write(path, path.relative_to(output))
        print(archive)
        return

    stage = output / f"Whiteline-Desktop-{version}-Linux-{arch}"
    if stage.exists():
        shutil.rmtree(stage)
    shutil.copytree(dist / name, stage / "app")
    shutil.copytree(licenses, stage / "licenses")
    shutil.copyfile(icon, stage / "whiteline.png")
    install = stage / "install.sh"
    install.write_text('''#!/bin/sh
set -eu
SOURCE_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
INSTALL_DIR="$HOME/.local/opt/whiteline-desktop"
APP_DIR="$HOME/.local/share/applications"
ICON_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"
mkdir -p "$HOME/.local/opt" "$APP_DIR" "$ICON_DIR"
rm -rf "$INSTALL_DIR"
cp -R "$SOURCE_DIR/app" "$INSTALL_DIR"
cp "$SOURCE_DIR/whiteline.png" "$ICON_DIR/whiteline.png"
cat > "$APP_DIR/whiteline.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Whiteline Desktop
Comment=Run local GGUF models with llama.cpp
Exec="$INSTALL_DIR/Whiteline Desktop"
Icon=whiteline
Terminal=false
Categories=Development;Utility;
StartupWMClass=Whiteline Desktop
EOF
chmod 644 "$APP_DIR/whiteline.desktop"
printf 'Installed Whiteline Desktop to %s\\n' "$INSTALL_DIR"
printf 'Launch it from your application menu, or run: "%s/Whiteline Desktop"\\n' "$INSTALL_DIR"
''', encoding="utf-8")
    install.chmod(0o755)
    uninstall = stage / "uninstall.sh"
    uninstall.write_text('''#!/bin/sh
set -eu
rm -rf "$HOME/.local/opt/whiteline-desktop"
rm -f "$HOME/.local/share/applications/whiteline.desktop"
rm -f "$HOME/.local/share/icons/hicolor/256x256/apps/whiteline.png"
printf 'Whiteline Desktop removed.\\n'
''', encoding="utf-8")
    uninstall.chmod(0o755)
    archive = output / f"Whiteline-Desktop-{version}-Linux-{arch}.tar.gz"
    with tarfile.open(archive, "w:gz") as package:
        package.add(stage, arcname=stage.name)
    print(archive)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("dist-desktop"))
    args = parser.parse_args()
    build(args.output)


if __name__ == "__main__":
    main()
