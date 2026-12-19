"""Entry point for the frozen Windows desktop application."""
import ctypes
import ntpath
import os
import sys

def _is_inside_bundle(entry, bundle):
    """Compare PATH entries lexically without traversing junctions or mounts."""
    try:
        return ntpath.commonpath((entry, bundle)) == bundle
    except ValueError:
        return False


if __name__ == "__main__":
    from whiteline.desktop_window import run

    # Qt is already imported. Start external llama.cpp tools with the regular
    # Windows DLL search order, free of PyInstaller's bundled DLL directory.
    ctypes.windll.kernel32.SetDllDirectoryW(None)
    bundle = ntpath.normcase(ntpath.abspath(sys._MEIPASS))
    os.environ["PATH"] = os.pathsep.join(
        entry for entry in os.environ.get("PATH", "").split(os.pathsep)
        if entry and not _is_inside_bundle(ntpath.normcase(ntpath.abspath(entry)), bundle)
    )
    raise SystemExit(run(smoke_test=os.environ.get("WHITELINE_DESKTOP_SMOKE_TEST") == "1"))
