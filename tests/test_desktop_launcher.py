"""Regression coverage for frozen launcher PATH filtering."""
from pathlib import Path
import importlib.util
import unittest


LAUNCHER = Path(__file__).parents[1] / "packaging" / "windows" / "desktop_launcher.py"
SPEC = importlib.util.spec_from_file_location("whiteline_desktop_launcher", LAUNCHER)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class DesktopLauncherPathTests(unittest.TestCase):
    def test_filters_bundle_children(self):
        self.assertTrue(MODULE._is_inside_bundle(
            r"c:\app\_internal\PySide6", r"c:\app\_internal"
        ))

    def test_keeps_sibling_directories(self):
        self.assertFalse(MODULE._is_inside_bundle(
            r"c:\app\bin", r"c:\app\_internal"
        ))

    def test_keeps_other_drives(self):
        self.assertFalse(MODULE._is_inside_bundle(
            r"d:\tools\bin", r"c:\app\_internal"
        ))

    def test_boundary_does_not_match_prefix_sibling(self):
        self.assertFalse(MODULE._is_inside_bundle(
            r"c:\app\_internal-tools", r"c:\app\_internal"
        ))


if __name__ == "__main__":
    unittest.main()
