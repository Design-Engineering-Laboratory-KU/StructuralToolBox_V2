#!/bin/bash
# ~/Applications に起動用アプリを 1 つと、デスクトップのショートカットを作る。
# debug 用の起動とアンインストールはインストール先のフォルダにあり、アプリのメニューから呼び出せる。
set -u

DEST="$HOME/Library/Application Support/StructuralToolbox"
APP_VERSION="$(tr -d '[:space:]' 2>/dev/null < "$DEST/VERSION" || true)"
APP_VERSION="${APP_VERSION:-0.0.0}"
APPS="$HOME/Applications"
mkdir -p "$APPS"

# GUI を自前のウィンドウで表示するアプリ本体（Mac でビルドしたインストーラにだけ入っている）。
# これを使うと Dock のアイコンが Structural Toolbox になり、ブラウザもターミナルも開かない。
# 無いとき・macOS 12 以前では、ブラウザで開く起動スクリプトを使う。
NATIVE_APP="$DEST/mac_app/StructuralToolboxApp"
use_native_app() {
  [[ -f "$NATIVE_APP" ]] || return 1
  local major
  major="$(sw_vers -productVersion 2>/dev/null | cut -d. -f1)"
  [[ "$major" =~ ^[0-9]+$ && "$major" -ge 13 ]]
}

# アプリのアイコン（Finder と Dock）。GUI と同じ画像から作る。作れなければ標準のアイコンのまま。
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
ICON=""
make_icon() {
  local src="$DEST/stb_gui/static/icons/st-icon-512.png"
  local set="$WORK/AppIcon.iconset"
  local size
  [[ -f "$src" ]] || return 1
  mkdir -p "$set" || return 1
  for size in 16 32 128 256 512; do
    sips -z "$size" "$size" "$src" --out "$set/icon_${size}x${size}.png" >/dev/null 2>&1 || return 1
    sips -z "$((size * 2))" "$((size * 2))" "$src" --out "$set/icon_${size}x${size}@2x.png" >/dev/null 2>&1 || return 1
  done
  iconutil -c icns "$set" -o "$WORK/AppIcon.icns" >/dev/null 2>&1 || return 1
  ICON="$WORK/AppIcon.icns"
}
make_icon || ICON=""

write_app() {
  local app="$1"
  local exe="$2"
  local bundle_id="$3"
  local display_name="$4"
  local macos="$app/Contents/MacOS"
  local native=0
  local extra_keys=""
  if use_native_app; then
    native=1
    extra_keys="  <key>LSMinimumSystemVersion</key>
  <string>13.0</string>"
  else
    # 起動スクリプトはウィンドウを持たないので Dock に出さない（出すと跳ね続ける）。
    extra_keys="  <key>LSUIElement</key>
  <true/>"
  fi
  if [[ -n "$ICON" ]]; then
    extra_keys="$extra_keys
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>"
  fi

  rm -rf "$app"
  mkdir -p "$macos" "$app/Contents/Resources"
  if [[ -n "$ICON" ]]; then
    cp "$ICON" "$app/Contents/Resources/AppIcon.icns"
  fi

  cat > "$app/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>${display_name}</string>
  <key>CFBundleDisplayName</key>
  <string>${display_name}</string>
  <key>CFBundleIdentifier</key>
  <string>${bundle_id}</string>
  <key>CFBundleVersion</key>
  <string>${APP_VERSION}</string>
  <key>CFBundleShortVersionString</key>
  <string>${APP_VERSION}</string>
  <key>CFBundleExecutable</key>
  <string>${exe}</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>NSHighResolutionCapable</key>
  <true/>
${extra_keys}
</dict>
</plist>
EOF

  cat > "$macos/$exe" <<'LAUNCH'
#!/bin/bash
set -u
unset PYTHONHOME PYTHONPATH PYTHONSTARTUP PYTHONUSERBASE VIRTUAL_ENV
export PYTHONNOUSERSITE=1
DEST="$HOME/Library/Application Support/StructuralToolbox"

LOG_DIR="$HOME/Library/Logs/StructuralToolbox"
LOG="$LOG_DIR/stb_gui.log"

alert() {
  osascript - "$1" <<'APPLESCRIPT' >/dev/null 2>&1 || true
on run argv
  display dialog (item 1 of argv) buttons {"OK"} default button 1 with icon caution with title "Structural Toolbox"
end run
APPLESCRIPT
}

# ターミナルを開かずに起動する。ログは ~/Library/Logs/StructuralToolbox/stb_gui.log。
# 終了はアプリのウィンドウを閉じるだけ（サーバーも止まる）。
# このスクリプトはサーバーが止まるまで終了しない。先に終了すると、macOS が
# このアプリから起動したサーバーも一緒に終了させてしまう。
cd "$DEST" || { alert "インストール先が見つかりません: $DEST"; exit 1; }
if [[ ! -x ".venv/bin/stb" ]]; then
  alert "初回セットアップがまだです。ターミナルで次を実行してください:
bash \"$DEST/Install_once.command\""
  exit 1
fi
mkdir -p "$LOG_DIR"
if [[ -f "$LOG" && $(stat -f %z "$LOG" 2>/dev/null || echo 0) -gt 5242880 ]]; then
  mv -f "$LOG" "$LOG.1"
fi
printf '\n===== %s Structural Toolbox GUI =====\n' "$(date '+%Y-%m-%d %H:%M:%S')" >> "$LOG"
nohup ".venv/bin/stb" gui >> "$LOG" 2>&1 < /dev/null &
PID=$!
# 起動に失敗したときだけ知らせる（ポートが開けば成功とみなす）。
for _ in $(seq 1 60); do
  if ! kill -0 "$PID" 2>/dev/null; then
    wait "$PID"
    RC=$?
    if [[ "$RC" -ne 0 && "$RC" -ne 10 ]]; then
      alert "Structural Toolbox を起動できませんでした（終了コード ${RC}）。
ログ: $LOG"
    fi
    exit "$RC"
  fi
  if /usr/bin/nc -z 127.0.0.1 8765 >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done
wait "$PID"
exit $?
LAUNCH
  if [[ "$native" -eq 1 ]]; then
    cp -f "$NATIVE_APP" "$macos/$exe"
  fi
  chmod +x "$macos/$exe"
  # 中身を書き換えたので署名を付け直す（Apple シリコンでは署名の無いアプリは起動できない）。
  codesign --force -s - "$app" >/dev/null 2>&1 || true
  touch "$app"
}

write_app \
  "$APPS/Structural Toolbox.app" \
  "launch" \
  "org.structuraltoolbox.app" \
  "Structural Toolbox"

# 以前のバージョンがアプリケーションフォルダに置いた debug 用アプリとアンインストーラを片付ける。
# 今はインストール先の「Start Structural Toolbox (debug).command」と「Uninstall.command」を使う。
rm -rf "$APPS/Structural Toolbox (debug).app"
rm -f "$APPS/Structural Toolbox をアンインストール.command"

ln -sfn "$APPS/Structural Toolbox.app" "$HOME/Desktop/Structural Toolbox"

echo "起動用アプリを作成しました:"
echo "  $APPS/Structural Toolbox.app"
echo "  $HOME/Desktop/Structural Toolbox"
