import os
import sys
import unittest
from unittest import mock

_STB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _STB_ROOT not in sys.path:
    sys.path.insert(0, _STB_ROOT)

from stb_gui.browser import (
    STB_APP_ID,
    _browser_kind,
    _browser_launch_cmd,
    _chromium_profile_dir,
    _linux_chromium_extra_args,
    _parse_windows_open_command,
    _windows_default_browser,
    open_gui_browser,
)


class TestGuiBrowser(unittest.TestCase):

    def test_macos_uses_the_native_app_when_installed(self):
        import stat
        import tempfile

        from stb_gui import browser

        with tempfile.TemporaryDirectory() as tmp:
            native = os.path.join(tmp, "launch")
            with open(native, "wb") as fh:
                fh.write(b"\xca\xfe\xba\xbe" + b"\0" * 16)
            os.chmod(native, os.stat(native).st_mode | stat.S_IXUSR)
            script = os.path.join(tmp, "script")
            with open(script, "wb") as fh:
                fh.write(b"#!/bin/bash\n")
            os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)

            with mock.patch.dict(os.environ, {"STB_NATIVE_APP": native}), \
                 mock.patch("stb_gui.browser.subprocess.Popen") as popen:
                self.assertTrue(browser._macos_new_window("http://127.0.0.1:8791/"))
                cmd = popen.call_args[0][0]
                self.assertEqual(cmd, [native])
                self.assertEqual(popen.call_args[1]["env"]["STB_GUI_PORT"], "8791")

            # A launcher script would start `stb gui` again: use the browser.
            with mock.patch.dict(os.environ, {"STB_NATIVE_APP": script}), \
                 mock.patch("stb_gui.browser._spawn", return_value=True) as spawn:
                self.assertTrue(browser._macos_new_window("http://127.0.0.1:8791/"))
                self.assertEqual(spawn.call_args[0][0][0], "open")

            # Switched off, or not the GUI's own page: the browser.
            with mock.patch.dict(os.environ, {"STB_NATIVE_APP": native, "STB_GUI_NATIVE": "0"}):
                self.assertIsNone(browser._macos_native_app())
            with mock.patch.dict(os.environ, {"STB_NATIVE_APP": native}), \
                 mock.patch("stb_gui.browser.subprocess.Popen") as popen:
                self.assertFalse(browser._macos_native_window("https://example.com/"))
                popen.assert_not_called()

    def test_macos_dev_app_is_built_from_the_checkout_when_stale(self):
        import tempfile

        from stb_gui import mac_dev_app

        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "App.swift")
            bundle = os.path.join(tmp, "Structural Toolbox.app")
            executable = os.path.join(bundle, "Contents", "MacOS", "launch")
            built = []

            def fake_build(path):
                built.append(path)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as fh:
                    fh.write(b"x")
                return True

            with mock.patch.object(mac_dev_app, "SWIFT_SOURCE", source), \
                 mock.patch.object(mac_dev_app, "DEV_BUNDLE", bundle), \
                 mock.patch.object(mac_dev_app, "_build", side_effect=fake_build), \
                 mock.patch("stb_gui.mac_dev_app.shutil.which", return_value="/usr/bin/swiftc"):
                # An installed copy has no Swift source: nothing to build.
                self.assertIsNone(mac_dev_app.dev_app_executable())
                with open(source, "w") as fh:
                    fh.write("// app")
                self.assertEqual(mac_dev_app.dev_app_executable(), executable)
                self.assertEqual(len(built), 1)
                # Up to date: used as it is.
                os.utime(executable, (os.path.getmtime(source) + 10,) * 2)
                self.assertEqual(mac_dev_app.dev_app_executable(), executable)
                self.assertEqual(len(built), 1)
                # The source changed: built again.
                os.utime(source, (os.path.getmtime(executable) + 10,) * 2)
                self.assertEqual(mac_dev_app.dev_app_executable(), executable)
                self.assertEqual(len(built), 2)

    def test_open_gui_browser_falls_back_to_webbrowser(self):
        with mock.patch("stb_gui.browser._windows_new_window", return_value=False), \
             mock.patch("stb_gui.browser._macos_new_window", return_value=False), \
             mock.patch("stb_gui.browser._linux_new_window", return_value=False), \
             mock.patch("webbrowser.open", return_value=True) as mock_open:
            self.assertTrue(open_gui_browser("http://127.0.0.1:8765/"))
            mock_open.assert_called_once_with("http://127.0.0.1:8765/", new=1, autoraise=True)

    def test_windows_uses_default_browser_app_mode(self):
        profile = "/tmp/stb-chromium-profile"
        with mock.patch("stb_gui.browser.platform.system", return_value="Windows"), \
             mock.patch(
                 "stb_gui.browser._windows_default_browser_via_assoc",
                 return_value=(r"C:\Program Files\Google\Chrome\Application\chrome.exe", "chrome"),
             ), \
             mock.patch("stb_gui.browser._chromium_profile_dir", return_value=profile), \
             mock.patch("stb_gui.browser._spawn", return_value=True) as mock_spawn, \
             mock.patch("webbrowser.open") as mock_open:
            open_gui_browser("http://127.0.0.1:8765/")
            mock_spawn.assert_called_once_with([
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                "--app=http://127.0.0.1:8765/",
                "--app-id=structural-toolbox.stb.gui",
                "--user-data-dir=" + profile,
                "--no-first-run",
                "--no-default-browser-check",
                "--start-maximized",
            ])
            mock_open.assert_not_called()

    def test_chromium_launch_uses_app_flag(self):
        profile = "/tmp/stb-chromium-profile"
        with mock.patch("stb_gui.browser.platform.system", return_value="Windows"), \
             mock.patch("stb_gui.browser._chromium_profile_dir", return_value=profile):
            cmd = _browser_launch_cmd(r"C:\Edge\msedge.exe", "edge", "http://127.0.0.1:8765/")
        self.assertEqual(cmd, [
            r"C:\Edge\msedge.exe",
            "--app=http://127.0.0.1:8765/",
            "--app-id=" + STB_APP_ID,
            "--user-data-dir=" + profile,
            "--no-first-run",
            "--no-default-browser-check",
            "--start-maximized",
        ])

    def test_chromium_launch_can_disable_start_maximized(self):
        profile = "/tmp/stb-chromium-profile"
        with mock.patch("stb_gui.browser.platform.system", return_value="Windows"), \
             mock.patch("stb_gui.browser._chromium_profile_dir", return_value=profile), \
             mock.patch.dict(os.environ, {"STB_GUI_START_MAXIMIZED": "0"}, clear=False):
            cmd = _browser_launch_cmd(r"C:\Edge\msedge.exe", "edge", "http://127.0.0.1:8765/")
        self.assertNotIn("--start-maximized", cmd)

    def test_linux_chromium_defaults_to_x11_on_wayland(self):
        profile = "/tmp/stb-chromium-profile"
        with mock.patch("stb_gui.browser.platform.system", return_value="Linux"), \
             mock.patch("stb_gui.browser._chromium_profile_dir", return_value=profile), \
             mock.patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-0"}, clear=False):
            cmd = _browser_launch_cmd("/usr/bin/chromium", "chrome", "http://127.0.0.1:8765/")
        self.assertIn("--ozone-platform=x11", cmd)
        self.assertNotIn("--enable-features=WaylandWindowDecorations", cmd)
        self.assertIn("--user-data-dir=" + profile, cmd)

    def test_linux_chromium_ozone_wayland_override(self):
        with mock.patch.dict(
            os.environ,
            {"STB_CHROMIUM_OZONE_PLATFORM": "wayland", "WAYLAND_DISPLAY": "wayland-0"},
            clear=False,
        ):
            args = _linux_chromium_extra_args()
        self.assertIn("--ozone-platform=wayland", args)
        self.assertIn("--enable-features=WaylandWindowDecorations", args)

    def test_linux_chromium_ozone_x11_override(self):
        with mock.patch.dict(
            os.environ,
            {"STB_CHROMIUM_OZONE_PLATFORM": "x11", "WAYLAND_DISPLAY": "wayland-0"},
            clear=False,
        ):
            args = _linux_chromium_extra_args()
        self.assertEqual(args.count("--ozone-platform=x11"), 1)

    def test_windows_assoc_query_preferred_over_userchoice(self):
        from stb_gui.browser import _windows_default_browser
        with mock.patch(
            "stb_gui.browser._windows_default_browser_via_assoc",
            return_value=(r"C:\Chrome\chrome.exe", "chrome"),
        ), mock.patch(
            "stb_gui.browser._windows_http_progid",
            return_value="MSEdgeHTM",
        ):
            path, kind = _windows_default_browser()
            self.assertEqual(path, r"C:\Chrome\chrome.exe")
            self.assertEqual(kind, "chrome")

    def test_parse_windows_open_command(self):
        self.assertEqual(
            _parse_windows_open_command(
                r'"C:\Program Files\Google\Chrome\Application\chrome.exe" -- "%1"'
            ),
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        )

    def test_browser_kind_from_progid(self):
        self.assertEqual(_browser_kind("chrome.exe", "ChromeHTML"), "chrome")
        self.assertEqual(_browser_kind("msedge.exe", "MSEdgeHTM"), "edge")
        self.assertEqual(_browser_kind("firefox.exe", "FirefoxURL"), "firefox")

    def test_windows_default_browser_from_registry(self):
        with mock.patch("stb_gui.browser._windows_default_browser_via_assoc", return_value=None), \
             mock.patch("stb_gui.browser._windows_http_progid", return_value="ChromeHTML"), \
             mock.patch(
                 "stb_gui.browser._windows_progid_open_command",
                 return_value=r'"C:\Chrome\chrome.exe" -- "%1"',
             ), \
             mock.patch("stb_gui.browser.os.path.isfile", return_value=True):
            path, kind = _windows_default_browser()
            self.assertEqual(path, r"C:\Chrome\chrome.exe")
            self.assertEqual(kind, "chrome")


class TestGuiBrowserReady(unittest.TestCase):

    def test_open_browser_when_ready_waits_for_port(self):
        from stb_gui import server as server_mod

        calls = {"n": 0}

        def port_open(host, port):
            calls["n"] += 1
            return calls["n"] >= 3

        with mock.patch.object(server_mod, "_port_is_open", side_effect=port_open), \
             mock.patch.object(server_mod, "open_gui_browser") as opener, \
             mock.patch.object(server_mod.time, "sleep"):
            server_mod._open_browser_when_ready(
                "127.0.0.1", 8765, "http://127.0.0.1:8765/"
            )
        opener.assert_called_once_with("http://127.0.0.1:8765/")
        self.assertGreaterEqual(calls["n"], 3)


if __name__ == "__main__":
    unittest.main()
