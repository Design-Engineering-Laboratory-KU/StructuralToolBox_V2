"""macOS app window for a source checkout.

The installed app (`~/Applications/Structural Toolbox.app`) is built by the
installer. When `stb gui` runs from a checkout that has the app's Swift source,
the app is built from that source instead, into `installer/dist/_dev_app`, and
rebuilt whenever the source is newer. So a change to the app's own code (its
menu bar, its window) shows on the next `stb gui`, with no installer in between.
Python, JavaScript and CSS are served from the checkout anyway.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import Optional

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SWIFT_SOURCE = os.path.join(_ROOT, "installer", "mac", "StructuralToolboxApp.swift")
DEV_BUNDLE = os.path.join(_ROOT, "installer", "dist", "_dev_app", "Structural Toolbox.app")
INSTALLED_ICON = os.path.join(
    "~", "Applications", "Structural Toolbox.app", "Contents", "Resources", "AppIcon.icns")

_INFO_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>Structural Toolbox</string>
  <key>CFBundleDisplayName</key>
  <string>Structural Toolbox</string>
  <key>CFBundleIdentifier</key>
  <string>org.structuraltoolbox.app.dev</string>
  <key>CFBundleVersion</key>
  <string>{version}</string>
  <key>CFBundleShortVersionString</key>
  <string>{version}</string>
  <key>CFBundleExecutable</key>
  <string>launch</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>LSMinimumSystemVersion</key>
  <string>13.0</string>{icon}
</dict>
</plist>
"""


def _version() -> str:
    try:
        with open(os.path.join(_ROOT, "VERSION"), encoding="utf-8") as handle:
            return handle.read().strip() or "0.0.0"
    except OSError:
        return "0.0.0"


def _build(executable: str) -> bool:
    contents = os.path.dirname(os.path.dirname(executable))
    resources = os.path.join(contents, "Resources")
    os.makedirs(os.path.dirname(executable), exist_ok=True)
    os.makedirs(resources, exist_ok=True)

    print("Building the macOS app window from source (a few seconds)...", file=sys.stderr)
    fresh = executable + ".new"
    result = subprocess.run(
        ["swiftc", "-O", "-o", fresh, SWIFT_SOURCE],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
    )
    if result.returncode != 0 or not os.path.isfile(fresh):
        errors = [line for line in result.stderr.splitlines() if "error" in line]
        print("warning: the macOS app did not build; using the installed app or the browser.\n"
              + "\n".join(errors[:5]), file=sys.stderr)
        return False
    os.replace(fresh, executable)

    icon = ""
    installed_icon = os.path.expanduser(INSTALLED_ICON)
    if os.path.isfile(installed_icon):
        shutil.copyfile(installed_icon, os.path.join(resources, "AppIcon.icns"))
        icon = "\n  <key>CFBundleIconFile</key>\n  <string>AppIcon</string>"
    with open(os.path.join(contents, "Info.plist"), "w", encoding="utf-8") as handle:
        handle.write(_INFO_PLIST.format(version=_version(), icon=icon))
    # An unsigned app does not start on Apple silicon.
    subprocess.run(["codesign", "--force", "-s", "-", os.path.dirname(contents)],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def dev_app_executable() -> Optional[str]:
    """The app built from this checkout's source, building it when it is stale."""

    if not os.path.isfile(SWIFT_SOURCE):
        return None      # an installed copy: it has no installer folder
    executable = os.path.join(DEV_BUNDLE, "Contents", "MacOS", "launch")
    try:
        stale = os.path.getmtime(executable) < os.path.getmtime(SWIFT_SOURCE)
    except OSError:
        stale = True
    if stale:
        if not shutil.which("swiftc"):
            return None
        try:
            if not _build(executable):
                return None
        except OSError:
            return None
    return executable
