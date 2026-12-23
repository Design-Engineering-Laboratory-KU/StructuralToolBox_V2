#!/usr/bin/env python3
"""Build the macOS installer (tar.gz, and on Mac also dmg + pkg).

Windows or Linux produces StructuralToolbox_Mac_Setup_X.Y.Z_YYYYMMDD.tar.gz.
On macOS the same command also produces a .dmg and a per-user .pkg.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(Path(__file__).resolve().parent))
import editions  # noqa: E402
import write_manifest  # noqa: E402
INSTALLER = Path(__file__).resolve().parent
MAC = INSTALLER / "mac"
DIST = INSTALLER / "dist"
CACHE = DIST / "_cache"
# IDE C# language servers load any .csproj under the build folder and lock it,
# so only the README of the plugin source is copied; the built .gha is added later.
GHA_SOURCE = ROOT / "grasshopper" / "gha"

SKIP_DIR_NAMES = {
    ".git",
    ".venv",
    ".venv-win",
    ".venv_win",
    ".venv_py314_broken",
    "python-embed",
    "python-standalone-arm64",
    "python-standalone-x64",
    "__pycache__",
    ".pytest_cache",
    "installer",
    "student",
    ".idea",
    ".vscode",
    ".claude",
    ".bench",
    "structural_toolbox.egg-info",
    "bin",
    "obj",
}
SKIP_FILE_NAMES = {"Presentation1.pptx", ".DS_Store", "Thumbs.db"}
SCRIPT_NAMES = {
    "Install_once.command",
    "Start Structural Toolbox.command",
    "Start Structural Toolbox (debug).command",
    "Uninstall.command",
    "create_launchers.sh",
    "clean_old_install.sh",
    "インストール.command",
    "postinstall",
    "preinstall",
}

ARCHIVES = {
    "python-standalone-arm64": "aarch64-apple-darwin",
    "python-standalone-x64": "x86_64-apple-darwin",
}

# The window app is compiled for both CPU types. create_launchers.sh uses it
# only on this macOS version or later (the Intel slice cannot target older ones).
NATIVE_APP_ARCHS = ("arm64", "x86_64")
NATIVE_APP_MIN_MACOS = "13.0"

PKG_IDENTIFIER = "org.structuraltoolbox.mac"
# The version comes from the VERSION file at the repository root.
PKG_VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
PKG_INSTALL_LOCATION = "Library/Application Support/StructuralToolbox"
DISTRIBUTION_XML = f"""<?xml version="1.0" encoding="utf-8"?>
<installer-gui-script minSpecVersion="2">
    <title>Structural Toolbox {PKG_VERSION}</title>
    <welcome file="welcome.html" mime-type="text/html"/>
    <options customize="never" require-scripts="false" hostArchitectures="arm64,x86_64"/>
    <domains enable_anywhere="false" enable_currentUserHome="true" enable_localSystem="false"/>
    <choices-outline>
        <line choice="main"/>
    </choices-outline>
    <choice id="main" title="Structural Toolbox" start_selected="true">
        <pkg-ref id="{PKG_IDENTIFIER}"/>
    </choice>
    <pkg-ref id="{PKG_IDENTIFIER}" version="{PKG_VERSION}" auth="none">StructuralToolbox-component.pkg</pkg-ref>
</installer-gui-script>
"""


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def lf_bytes(path: Path) -> bytes:
    data = path.read_bytes()
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def welcome_html() -> str:
    return lf_bytes(MAC / "welcome.html").decode("utf-8").replace("@VERSION@", PKG_VERSION)


def download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 0:
        print(f"Using cached: {dest}")
        return
    print(f"Downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "StructuralToolbox-builder"})
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        with urllib.request.urlopen(req, timeout=120) as response, tmp.open("wb") as out:
            shutil.copyfileobj(response, out)
        tmp.replace(dest)
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise


def verify_sha256(archive: Path, sha_file: Path) -> None:
    expected = sha_file.read_text(encoding="utf-8").strip().split()[0].lower()
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != expected:
        raise SystemExit(f"SHA256 mismatch for {archive.name}: {digest} != {expected}")


def fetch_pythons(version: str, release: str) -> dict[str, Path]:
    paths: dict[str, Path] = {}
    base = f"https://github.com/astral-sh/python-build-standalone/releases/download/{release}"
    for folder, triple in ARCHIVES.items():
        name = f"cpython-{version}+{release}-{triple}-install_only_stripped.tar.gz"
        archive = CACHE / name
        sha = CACHE / f"{name}.sha256"
        url = f"{base}/{name}"
        try:
            download(url, archive)
            download(f"{url}.sha256", sha)
        except Exception as exc:
            raise SystemExit(
                f"Failed to download macOS Python {version} ({release}).\n"
                f"  {url}\n"
                f"  {exc}\n"
                "Update installer/PYTHON_EMBED_VERSION and installer/PYTHON_MAC_RELEASE together."
            ) from exc
        verify_sha256(archive, sha)
        paths[folder] = archive
    return paths


def should_skip_dir(path: Path) -> bool:
    if path.name in SKIP_DIR_NAMES:
        return True
    if path.name == "_tmp_out" and path.parent.name == "tests":
        return True
    return False


def ignore_payload(directory: str, names: list[str]) -> list[str]:
    here = Path(directory)
    parent = here.name
    skipped = []
    for name in names:
        if name in SKIP_DIR_NAMES or name in SKIP_FILE_NAMES:
            skipped.append(name)
        elif name == "_tmp_out" and parent == "tests":
            skipped.append(name)
        elif here == GHA_SOURCE and name != "README.md":
            skipped.append(name)
    return skipped


def copy_source(payload: Path) -> None:
    if payload.exists():
        shutil.rmtree(payload)
    payload.mkdir(parents=True)

    for item in ROOT.iterdir():
        if item.name in SKIP_DIR_NAMES or item.name in SKIP_FILE_NAMES:
            continue
        # Screen captures dropped in the top folder are not part of the product.
        if item.is_file() and item.name.startswith(("Screenshot ", "スクリーンショット ")):
            continue
        dest = payload / item.name
        if item.is_dir():
            shutil.copytree(item, dest, ignore=ignore_payload)
        elif item.is_file():
            shutil.copy2(item, dest)

    html = payload / "docs" / "element_stiffness_matrix.html"
    if html.exists():
        html.unlink()

    for cache_dir in payload.rglob("__pycache__"):
        if cache_dir.is_dir():
            shutil.rmtree(cache_dir, ignore_errors=True)
    for pyc in payload.rglob("*.pyc"):
        pyc.unlink(missing_ok=True)

    tmp_out = payload / "tests" / "_tmp_out"
    if tmp_out.exists():
        shutil.rmtree(tmp_out)


def install_scripts(payload: Path) -> None:
    for name in (
        "Install_once.command",
        "Start Structural Toolbox.command",
        "Start Structural Toolbox (debug).command",
        "Uninstall.command",
        "create_launchers.sh",
        "clean_old_install.sh",
    ):
        target = payload / name
        target.write_bytes(lf_bytes(MAC / name))

    shutil.copyfile(INSTALLER / "setup_runtime.py", payload / "setup_runtime.py")

    sys.path.insert(0, str(INSTALLER))
    import stage_docs

    stage_docs.stage(payload, "macos", ROOT)


def include_wheels(payload: Path, edition: str) -> None:
    sys.path.insert(0, str(INSTALLER))
    import fetch_wheels

    source = fetch_wheels.build("macos", fetch_wheels.python_version(INSTALLER / "PYTHON_EMBED_VERSION"), edition)
    fetch_wheels.copy_into_payload(source, payload)
    count = len(list((payload / "wheels").glob("*.whl")))
    print("OK: bundled libraries ({0} wheels)".format(count))


def include_grasshopper(payload: Path) -> None:
    artifact = ROOT / "grasshopper" / "gha" / "bin" / "Release" / "StbGrasshopper.gha"
    project = ROOT / "grasshopper" / "gha" / "StbGrasshopper.csproj"
    if shutil.which("dotnet"):
        print("Building Grasshopper plugin...")
        libraries = DIST / "_gha_build_libraries"
        libraries.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(
            [
                "dotnet",
                "build",
                str(project),
                "-c",
                "Release",
                f"-p:GrasshopperLibrariesPath={libraries}",
            ],
            cwd=ROOT,
        )
        if result.returncode != 0:
            raise SystemExit("Grasshopper plugin build failed: " + str(project))
    if artifact.is_file():
        dest = payload / "grasshopper"
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(artifact, dest / "StbGrasshopper.gha")
        print(f"OK: Grasshopper plugin ({artifact})")
    else:
        print("warning: StbGrasshopper.gha not included")


def include_native_app(payload: Path) -> None:
    """Compile the macOS window app that shows the GUI without a browser.

    It needs the Swift compiler, so only a build on a Mac includes it. Without
    it create_launchers.sh installs the launcher that opens the browser.
    """

    source = MAC / "StructuralToolboxApp.swift"
    if sys.platform != "darwin" or not shutil.which("swiftc") or not shutil.which("lipo"):
        print("warning: native macOS app not included (built only on a Mac with swiftc); "
              "the launcher will open the browser instead")
        return
    print("Building native macOS app...")
    work = DIST / "_native_app_build"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    slices = []
    for arch in NATIVE_APP_ARCHS:
        out = work / f"StructuralToolboxApp-{arch}"
        target = f"{arch}-apple-macos{NATIVE_APP_MIN_MACOS}"
        result = subprocess.run(["swiftc", "-O", "-target", target, "-o", str(out), str(source)], cwd=work)
        if result.returncode != 0 or not out.is_file():
            raise SystemExit(f"Native macOS app build failed for {arch}: {source}")
        slices.append(str(out))
    dest = payload / "mac_app" / "StructuralToolboxApp"
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.check_call(["lipo", "-create", "-output", str(dest), *slices])
    dest.chmod(0o755)
    print(f"OK: native macOS app ({', '.join(NATIVE_APP_ARCHS)})")


def extract_python(archive: Path, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    with tarfile.open(archive, "r:gz") as src:
        for member in src.getmembers():
            rel = strip_python_prefix(member.name)
            if not rel:
                continue
            target = dest.joinpath(*Path(rel).parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if member.issym():
                if target.exists() or target.is_symlink():
                    target.unlink()
                os.symlink(member.linkname, target)
                continue
            if member.islnk():
                extracted = src.extractfile(member)
                if extracted is None:
                    continue
                target.write_bytes(extracted.read())
                continue
            if member.isfile():
                extracted = src.extractfile(member)
                if extracted is None:
                    continue
                target.write_bytes(extracted.read())
                try:
                    os.chmod(target, member.mode & 0o777)
                except OSError:
                    pass


def strip_python_prefix(name: str) -> str:
    parts = Path(name).parts
    if parts and parts[0] == "python":
        parts = parts[1:]
    return "/".join(parts)


def add_tree(tar: tarfile.TarFile, src: Path, arcname: str) -> None:
    import time

    if src.is_symlink():
        info = tarfile.TarInfo(arcname)
        info.type = tarfile.SYMTYPE
        info.linkname = os.readlink(src)
        info.mode = 0o777
        info.mtime = int(time.time())
        tar.addfile(info)
        return

    if src.is_dir():
        info = tarfile.TarInfo(arcname)
        info.type = tarfile.DIRTYPE
        info.mode = 0o755
        info.mtime = int(time.time())
        tar.addfile(info)
        for child in sorted(src.iterdir(), key=lambda p: p.name):
            add_tree(tar, child, f"{arcname}/{child.name}")
        return

    data = src.read_bytes()
    is_script = src.name in SCRIPT_NAMES or src.suffix in {".command", ".sh"} or data.startswith(b"#!")
    if is_script:
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    mode = 0o755 if is_script else 0o644
    info = tarfile.TarInfo(arcname)
    info.size = len(data)
    info.mode = mode
    info.mtime = int(time.time())
    info.uid = 0
    info.gid = 0
    import io

    tar.addfile(info, fileobj=io.BytesIO(data))


def add_upstream_python(tar: tarfile.TarFile, archive: Path, folder: str, arc_root: str) -> None:
    import time

    prefix = f"{arc_root}/payload/{folder}"
    root_info = tarfile.TarInfo(prefix)
    root_info.type = tarfile.DIRTYPE
    root_info.mode = 0o755
    root_info.mtime = int(time.time())
    tar.addfile(root_info)

    with tarfile.open(archive, "r:gz") as src:
        for member in src.getmembers():
            rel = strip_python_prefix(member.name)
            if not rel:
                continue
            info = tarfile.TarInfo(f"{prefix}/{rel}")
            info.mode = member.mode & 0o777
            info.mtime = member.mtime
            info.uid = 0
            info.gid = 0
            if member.issym():
                info.type = tarfile.SYMTYPE
                info.linkname = member.linkname
                tar.addfile(info)
            elif member.islnk():
                extracted = src.extractfile(member)
                if extracted is None:
                    continue
                data = extracted.read()
                info.type = tarfile.REGTYPE
                info.size = len(data)
                import io

                tar.addfile(info, fileobj=io.BytesIO(data))
            elif member.isdir():
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            elif member.isfile():
                extracted = src.extractfile(member)
                if extracted is None:
                    continue
                info.type = tarfile.REGTYPE
                info.size = member.size
                tar.addfile(info, extracted)


def write_version_notes(tar: tarfile.TarFile, arc_root: str, version: str) -> None:
    import io
    import time

    notes = {
        "python-standalone-arm64": f"Python {version} (macOS standalone, Apple Silicon)\n",
        "python-standalone-x64": f"Python {version} (macOS standalone, Intel)\n",
    }
    for folder, text in notes.items():
        data = text.encode("utf-8")
        info = tarfile.TarInfo(f"{arc_root}/payload/{folder}/VERSION.txt")
        info.size = len(data)
        info.mode = 0o644
        info.mtime = int(time.time())
        tar.addfile(info, fileobj=io.BytesIO(data))


def verify_payload(payload: Path) -> None:
    required = [
        payload / "Install_once.command",
        payload / "Start Structural Toolbox.command",
        payload / "create_launchers.sh",
        payload / "clean_old_install.sh",
        payload / "setup_runtime.py",
        payload / "pyproject.toml",
        payload / "examples" / "cantilever.dat",
        payload / "grasshopper" / "StbGrasshopper.gha",
    ]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise SystemExit("Payload is incomplete:\n  " + "\n  ".join(missing))

    for name in ("numpy", "scipy", "shapely", "fastapi", "uvicorn", "httpx"):
        if not list((payload / "wheels").glob(name + "-*.whl")):
            raise SystemExit("Bundled libraries are missing a wheel for " + name)


def build_dmg(stage: Path, dmg_path: Path) -> None:
    if dmg_path.exists():
        dmg_path.unlink()
    subprocess.check_call(
        [
            "hdiutil",
            "create",
            "-volname",
            "Structural Toolbox",
            "-srcfolder",
            str(stage),
            "-ov",
            "-format",
            "UDZO",
            str(dmg_path),
        ]
    )


def build_pkg(payload: Path, pkg_path: Path) -> None:
    work = payload.parent / "_pkg"
    if work.exists():
        shutil.rmtree(work)
    scripts = work / "scripts"
    resources = work / "resources"
    scripts.mkdir(parents=True)
    resources.mkdir(parents=True)
    for name in ("preinstall", "postinstall"):
        script = scripts / name
        script.write_bytes(lf_bytes(MAC / name))
        script.chmod(0o755)
    # preinstall removes the previous version before pkg lays down the payload.
    shutil.copyfile(payload / "clean_old_install.sh", scripts / "clean_old_install.sh")
    shutil.copyfile(payload / write_manifest.MANIFEST_NAME, scripts / write_manifest.MANIFEST_NAME)
    (resources / "welcome.html").write_text(welcome_html(), encoding="utf-8")

    component = work / "StructuralToolbox-component.pkg"
    subprocess.check_call(
        [
            "pkgbuild",
            "--root",
            str(payload),
            "--install-location",
            PKG_INSTALL_LOCATION,
            "--scripts",
            str(scripts),
            "--identifier",
            PKG_IDENTIFIER,
            "--version",
            PKG_VERSION,
            str(component),
        ]
    )
    distribution = work / "distribution.xml"
    distribution.write_text(DISTRIBUTION_XML, encoding="utf-8")
    if pkg_path.exists():
        pkg_path.unlink()
    subprocess.check_call(
        [
            "productbuild",
            "--distribution",
            str(distribution),
            "--package-path",
            str(work),
            "--resources",
            str(resources),
            str(pkg_path),
        ]
    )


def write_gzip_archive(archive_path: Path, write_members) -> None:
    """Write a tar.gz that macOS /usr/bin/tar can extract.

    Python's tarfile.open(..., "w:gz") on Windows can produce a gzip
    stream that Apple's libarchive reports as
    "truncated gzip input: Unknown error: -1" (often while extracting a
    large wheel). A gzip header with no filename and mtime=0 avoids that.
    """
    if archive_path.exists():
        archive_path.unlink()
    raw = archive_path.open("wb")
    gz = gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9)
    try:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT, encoding="utf-8") as tar:
            write_members(tar)
    finally:
        gz.close()
        raw.close()


def write_mac_packager(
    script_path: Path,
    name: str,
    stamp: str,
    expected_size: int,
    expected_sha256: str,
) -> None:
    """Script that turns the tar.gz into .dmg and .pkg on a Mac without the repository.

    preinstall, postinstall and welcome.html are embedded so the tar.gz and this
    script are the only files the Mac needs.
    """
    preinstall = lf_bytes(MAC / "preinstall").decode("utf-8")
    postinstall = lf_bytes(MAC / "postinstall").decode("utf-8")
    welcome = welcome_html()
    for text in (preinstall, postinstall, welcome, DISTRIBUTION_XML):
        if "STB_EOF" in text:
            raise SystemExit("heredoc delimiter STB_EOF appears in embedded file")

    script = f"""#!/bin/bash
# Mac で tar.gz から .dmg と .pkg を作る（リポジトリ不要）。
# 使い方: {name}.tar.gz と同じフォルダに置いて  bash {script_path.name}
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
NAME="{name}"
TARBALL="$HERE/$NAME.tar.gz"
DMG="$HERE/StructuralToolbox_Mac_{stamp}.dmg"
PKG="$HERE/StructuralToolbox_Setup_Mac_{stamp}.pkg"
EXPECTED_SIZE="{expected_size}"
EXPECTED_SHA256="{expected_sha256}"

if [[ "$(uname)" != "Darwin" ]]; then
  echo "このスクリプトは macOS で実行してください。" >&2
  exit 1
fi
if [[ ! -f "$TARBALL" ]]; then
  echo "見つかりません: $TARBALL" >&2
  echo "このスクリプトと同じフォルダに $NAME.tar.gz を置いてください。" >&2
  exit 1
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

SIZE="$(stat -f%z "$TARBALL")"
if [[ "$SIZE" != "$EXPECTED_SIZE" ]]; then
  echo "ファイルが途切れています: $TARBALL" >&2
  echo "  実際: ${{SIZE}} バイト / 期待: ${{EXPECTED_SIZE}} バイト" >&2
  echo "デスクトップや iCloud Drive に置くと、コピーが終わる前に使われることがあります。" >&2
  echo "Downloads などローカルのフォルダへ置き直し、サイズが揃ってから再実行してください。" >&2
  exit 1
fi
if command -v shasum >/dev/null 2>&1; then
  GOT="$(shasum -a 256 "$TARBALL" | awk '{{print $1}}')"
  if [[ "$GOT" != "$EXPECTED_SHA256" ]]; then
    echo "チェックサムが一致しません: $TARBALL" >&2
    echo "  実際: $GOT" >&2
    echo "  期待: $EXPECTED_SHA256" >&2
    echo "コピーが途中で切れているか、別の版のファイルです。コピーし直してください。" >&2
    exit 1
  fi
fi

echo "展開しています: $TARBALL"
# Apple の tar -xzf は、Windows で作った gzip を
# 「truncated gzip input」と誤ることがある。gzip で伸長してから tar する。
gzip -dc "$TARBALL" | tar -xf - -C "$WORK"
STAGE="$WORK/$NAME"
PAYLOAD="$STAGE/payload"
xattr -cr "$STAGE" 2>/dev/null || true

echo "ディスクイメージを作成しています..."
rm -f "$DMG"
hdiutil create -volname "Structural Toolbox" -srcfolder "$STAGE" -ov -format UDZO "$DMG"

echo "インストーラパッケージを作成しています..."
mkdir -p "$WORK/pkg/scripts" "$WORK/pkg/resources"
cat > "$WORK/pkg/scripts/preinstall" <<'STB_EOF'
{preinstall.rstrip(chr(10))}
STB_EOF
cat > "$WORK/pkg/scripts/postinstall" <<'STB_EOF'
{postinstall.rstrip(chr(10))}
STB_EOF
chmod 755 "$WORK/pkg/scripts/preinstall" "$WORK/pkg/scripts/postinstall"
cp "$PAYLOAD/clean_old_install.sh" "$PAYLOAD/install_manifest.txt" "$WORK/pkg/scripts/"
cat > "$WORK/pkg/resources/welcome.html" <<'STB_EOF'
{welcome.rstrip(chr(10))}
STB_EOF
cat > "$WORK/pkg/distribution.xml" <<'STB_EOF'
{DISTRIBUTION_XML.rstrip(chr(10))}
STB_EOF

pkgbuild \\
  --root "$PAYLOAD" \\
  --install-location "{PKG_INSTALL_LOCATION}" \\
  --scripts "$WORK/pkg/scripts" \\
  --identifier "{PKG_IDENTIFIER}" \\
  --version "{PKG_VERSION}" \\
  "$WORK/pkg/StructuralToolbox-component.pkg"
rm -f "$PKG"
productbuild \\
  --distribution "$WORK/pkg/distribution.xml" \\
  --package-path "$WORK/pkg" \\
  --resources "$WORK/pkg/resources" \\
  "$PKG"

echo ""
echo "完成: $DMG"
echo "完成: $PKG"
"""
    script_path.write_bytes(script.encode("utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--edition", required=True, choices=editions.EDITIONS)
    edition = parser.parse_args().edition

    version = read_text(INSTALLER / "PYTHON_EMBED_VERSION")
    release = read_text(INSTALLER / "PYTHON_MAC_RELEASE")
    stamp = f"{edition.capitalize()}_{PKG_VERSION}_{date.today().strftime('%Y%m%d')}"
    name = f"StructuralToolbox_Mac_Setup_{stamp}"
    stage = DIST / "_build" / name
    payload = stage / "payload"
    archive_path = DIST / f"{name}.tar.gz"

    print(f"Building macOS installer -> {archive_path}")
    print(f"  Structural Toolbox {PKG_VERSION} ({edition})")
    print(f"  Python {version} (standalone release {release})")
    pythons = fetch_pythons(version, release)

    if stage.exists():
        shutil.rmtree(stage)
    copy_source(payload)
    editions.apply(payload, edition)
    install_scripts(payload)
    include_wheels(payload, edition)
    include_grasshopper(payload)
    include_native_app(payload)
    verify_payload(payload)
    # Last step: lists every shipped file so later upgrades keep only user models.
    write_manifest.write(payload)
    (stage / "はじめに.txt").write_bytes(lf_bytes(MAC / "はじめに.txt"))
    (stage / "インストール.command").write_bytes(lf_bytes(MAC / "インストール.command"))

    DIST.mkdir(parents=True, exist_ok=True)

    def write_members(tar: tarfile.TarFile) -> None:
        add_tree(tar, stage, name)
        for folder, archive in pythons.items():
            add_upstream_python(tar, archive, folder, name)
        write_version_notes(tar, name, version)

    write_gzip_archive(archive_path, write_members)
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    sha_path = archive_path.with_name(archive_path.name + ".sha256")
    sha_path.write_text(f"{digest}  {archive_path.name}\n", encoding="ascii")
    size_bytes = archive_path.stat().st_size
    size_mb = size_bytes / (1024 * 1024)
    print(f"Done: {archive_path} ({size_mb:.1f} MB)")
    print(f"SHA256: {digest}")

    if sys.platform == "darwin":
        print("Extracting standalone Python for the disk image and package...")
        for folder, archive in pythons.items():
            extract_python(archive, payload / folder)
            (payload / folder / "VERSION.txt").write_text(
                f"Python {version} (macOS standalone, {folder})\n",
                encoding="utf-8",
            )
        dmg_path = DIST / f"StructuralToolbox_Mac_{stamp}.dmg"
        pkg_path = DIST / f"StructuralToolbox_Setup_Mac_{stamp}.pkg"
        print("Creating disk image...")
        build_dmg(stage, dmg_path)
        print(f"Done: {dmg_path}")
        print("Creating installer package...")
        build_pkg(payload, pkg_path)
        print(f"Done: {pkg_path}")
    else:
        packager = DIST / f"StructuralToolbox_Mac_make_pkg_{stamp}.sh"
        write_mac_packager(packager, name, stamp, size_bytes, digest)
        print(f"Done: {packager}")
        print("")
        print("This PC produced the tar.gz installer.")
        print("To install: extract it, then right-click インストール.command and choose Open.")
        print("To also build .dmg and .pkg, copy the tar.gz and the .sh to one folder on a Mac and run:")
        print(f"  bash {packager.name}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(1)
