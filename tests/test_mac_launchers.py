"""installer/mac/create_launchers.sh: one app in ~/Applications, old extras removed."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

_STB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SH = os.path.join(_STB_ROOT, "installer", "mac", "create_launchers.sh")
_ICON = os.path.join(_STB_ROOT, "stb_gui", "static", "icons", "st-icon-512.png")


@unittest.skipUnless(sys.platform == "darwin", "macOS only")
class TestCreateLaunchers(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        self.apps = os.path.join(self.home, "Applications")
        dest = os.path.join(self.home, "Library", "Application Support", "StructuralToolbox")
        os.makedirs(os.path.join(dest, "stb_gui", "static", "icons"))
        os.makedirs(os.path.join(self.home, "Desktop"))
        shutil.copy(_ICON, os.path.join(dest, "stb_gui", "static", "icons"))
        shutil.copy(os.path.join(_STB_ROOT, "VERSION"), dest)

    def _run(self):
        env = dict(os.environ, HOME=self.home)
        result = subprocess.run(["bash", _SH], capture_output=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))

    def test_removes_what_earlier_installers_left_in_applications(self):
        # Installers up to 2.0.3 also put a debug app and an uninstaller here.
        os.makedirs(os.path.join(self.apps, "Structural Toolbox (debug).app", "Contents", "MacOS"))
        with open(os.path.join(self.apps, "Structural Toolbox をアンインストール.command"), "w"):
            pass
        os.makedirs(os.path.join(self.apps, "Other.app"))
        self._run()
        self.assertEqual(sorted(os.listdir(self.apps)), ["Other.app", "Structural Toolbox.app"])
        shortcut = os.path.join(self.home, "Desktop", "Structural Toolbox")
        self.assertEqual(os.readlink(shortcut), os.path.join(self.apps, "Structural Toolbox.app"))

    def test_browser_launcher_stays_until_the_server_stops(self):
        # No native app in this install folder, so the script launcher is used.
        self._run()
        contents = os.path.join(self.apps, "Structural Toolbox.app", "Contents")
        with open(os.path.join(contents, "MacOS", "launch"), encoding="utf-8") as handle:
            script = handle.read()
        self.assertTrue(script.startswith("#!/bin/bash"))
        self.assertTrue(script.rstrip().endswith('wait "$PID"\nexit $?'))
        self.assertEqual(subprocess.run(["bash", "-n", os.path.join(contents, "MacOS", "launch")]).returncode, 0)
        with open(os.path.join(contents, "Info.plist"), encoding="utf-8") as handle:
            plist = handle.read()
        # Hidden from the Dock: a script would bounce there forever.
        self.assertIn("<key>LSUIElement</key>", plist)
        self.assertIn("<key>CFBundleIconFile</key>", plist)
        self.assertTrue(os.path.isfile(os.path.join(contents, "Resources", "AppIcon.icns")))


if __name__ == "__main__":
    unittest.main()
