---
name: stb-installer
description: Structural Toolbox の配布物（Windows の Setup.exe / ZIP、Mac の .pkg / .dmg / tar.gz）のビルド、Simple 版と Full 版、同梱 Python と wheels、初回セットアップ（setup_runtime.py, Install_once）、上書きインストール、Mac の起動用アプリ、インストール後の不具合調査。インストーラを作る・直す・検証するとき、「pip の更新に失敗」などインストールの失敗を調べるとき、利用者向けのインストール手順を直すときに使う。
---

# インストーラ

正本:
- `docs/インストーラ作成.md` — ビルド手順、動作確認、過去のエラーと対策（**作る側。最初にここを読む**）
- `docs/インストール.md` — 受け取った人の手順。ビルド時に `はじめ方_インストーラ版.md` として配布物に入る（`installer/stage_docs.py`）

## ビルド

`-Edition`（`Simple` / `Full`）は必須。事前に Rhino を終了する（`.gha` のコピーが失敗する）。

```powershell
# Windows（要 Inno Setup 6、.NET SDK、py -3）
.\installer\build_windows_zip.ps1 -Edition Full
.\installer\build_windows_installer.ps1 -Edition Full
# Windows から Mac 用 tar.gz と make_pkg スクリプトを作る
.\installer\build_mac.ps1 -Edition Full
```

```bash
# Mac（リポジトリ全体がある場合。.dmg と .pkg まで作る。swiftc があれば自前ウィンドウのアプリを同梱）
./installer/build_mac_installer.sh --edition full
```

- 出力は `installer/dist/`（Git 対象外）。キャッシュは `installer/dist/_cache/`。ネットが要るのはビルド時だけ。
- 手順書とスクリプトが食い違ったらスクリプトを信じる。ファイル名の実際の形もスクリプトで確かめる（例: `build_windows_zip.ps1` の `$Name`）。md の中でも表記が揃っていない。
- バージョンは直下の `VERSION` だけに書く。Python は `installer/PYTHON_EMBED_VERSION`、Mac 用は `installer/PYTHON_MAC_RELEASE` と対で変える。

## 仕組み（直す前に知っておくこと）

- ビルドはリポジトリを**除外リスト方式**で丸ごとコピーする。除外は `installer/build_mac.py` の `SKIP_DIR_NAMES` と `installer/build_windows_zip.ps1` の `$ExcludeDirNames` の 2 か所。直下に開発用のフォルダを増やしたら両方に足す。
- 版の差は `installer/editions.py` の 1 か所（`FULL_ONLY_PATHS` / `FULL_ONLY_GLOBS` / `FULL_ONLY_MODULES`）。Simple 版は、除外したコードへの import が残っているとビルドが止まる。
- 受け取った PC での処理は `installer/setup_runtime.py`（Windows・Mac 共通）。`.venv` を作り、同梱 wheels を入れ、`.gha` を Grasshopper のライブラリへ置く。
- 上書きインストールは `installer/clean_old_install.ps1` / `installer/mac/clean_old_install.sh` が以前の版を消す。配布物かどうかは `install_manifest.txt`（`installer/write_manifest.py`）で判定し、利用者の `.dat` / `.out` / `.gh` / `.ghx` / `.project.json` は残す。`.git` のあるフォルダには触れない。
- インストール先: Windows `%LOCALAPPDATA%\StructuralToolbox`、Mac `~/Library/Application Support/StructuralToolbox`。管理者権限は使わない。
- Mac の起動用アプリは `installer/mac/create_launchers.sh` が `~/Applications/Structural Toolbox.app` を作る。Mac でビルドすれば `StructuralToolboxApp.swift`（WebKit の自前ウィンドウ）、それ以外はブラウザのアプリ表示で開くスクリプト。
- Mac のシェルスクリプトは macOS 標準の **bash 3.2** で動かす（連想配列、`mapfile`、`${var,,}` などは使えない）。

## 検証（ビルド後に必ず）

```bash
# Mac
"$HOME/Library/Application Support/StructuralToolbox/.venv/bin/stb" doctor --require-bundled   # bundled: yes
ls "$HOME/Library/Application Support/McNeel/Rhinoceros/8.0/Plug-ins/"Grasshopper*/Libraries/StbGrasshopper.gha
```

Windows のサイレントインストールでの確認手順、配布前チェックリストは `docs/インストーラ作成.md` の 1-2 と 6。
既存のインストールを消して試す手順（`rm -rf …/StructuralToolbox`）は**利用者のデータも消える**ので、実行前に対象を確認し、勝手に実行しない。

ログ:

| 場所 | 内容 |
| --- | --- |
| `<インストール先>/install.log` | 初回セットアップ |
| `/tmp/stb-install.log` | Mac の .pkg の postinstall、以前の版の削除 |
| `%TEMP%\StructuralToolbox_clean.log` | Windows の以前の版の削除 |

## 不具合を調べるとき

まず `docs/インストーラ作成.md` の「5. 起きたエラーと対策」を見る。同じ原因の再発が多い。

| 症状 | 見る場所 |
| --- | --- |
| Windows「pip の更新に失敗しました」（`0xC00004BC`, `0xC0000005`） | `RedirectionGuard=no`、`PYTHON*` 環境変数のクリア、`.venv\Scripts\python312._pth` |
| Mac「wheels フォルダが壊れている」 | `uvloop` が wheels にあるか（`installer/fetch_wheels.py`） |
| Mac `truncated gzip input` | Windows 製 tar.gz の gzip ヘッダ、コピー先（デスクトップ・iCloud を避ける） |
| Mac .pkg が失敗しログが空 | `installer/mac/postinstall` の実行ユーザー |
| 古い `.gha` が入る / `.gha` が読まれない | 毎回 `dotnet build`、配置先のパス → `stb-grasshopper` |
| 配布物が異常に大きい | 除外リストに漏れたフォルダ |

直したら、同じ表に「症状・原因・対策」を 1 行足す。

## テスト

`tests/test_editions.py`, `tests/test_clean_old_install.py`, `tests/test_mac_launchers.py`, `tests/test_version.py`。
