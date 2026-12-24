---
name: stb-dev-setup
description: Structural Toolbox の開発環境と実行方法。.venv の作成、stb コマンド（solve / modal / dynamic / pushover / validate / report / wallcalc / loads / gui / doctor）、GUI の起動、テストの実行、ModuleNotFoundError などの環境トラブル。環境を作るとき、解析やテストを走らせるとき、stb が動かないときに使う。
---

# 開発環境・実行・テスト

正本: `README.md`, `docs/setup_venv.md`, `examples/README.md`

## venv（PC ごとに作る）

```bash
python3 -m venv .venv
.venv/bin/pip install -U pip
.venv/bin/pip install -e ".[gui]"      # GUI・PDF（reportlab, pypdf）込み
```

Windows は `py -3 -m venv .venv` と `.\.venv\Scripts\pip`。

- `.venv` は Git にも Dropbox にも入れない。名前は `.venv` に統一する（`.venv-win` などは使わない）。
- `pyproject.toml` が変わったら `pip install -e ".[gui]"` をやり直す。
- Dropbox で同期させない方法は `docs/setup_venv.md`。

## コマンド

必ず `.venv` の `stb` を使う（`.venv/bin/stb …` か `.venv/bin/python -m stb_cli …`）。

```bash
.venv/bin/stb validate examples/cantilever.dat -v                       # 読むだけ
.venv/bin/stb solve examples/cantilever.dat -o tests/_tmp_out/c.out -q -v
.venv/bin/stb modal data/building_4f_x4y2.dat -o tests/_tmp_out/b.eig -n 6
.venv/bin/stb dynamic data/building_4f_x4y2.dat --wave x=data/sample_wave.acc --damping 0.05 -o tests/_tmp_out/b.dyn
.venv/bin/stb pushover data/sample_pushover.dat -o tests/_tmp_out/p.psh
.venv/bin/stb dynamic data/sample_pushover.dat -o tests/_tmp_out/p.dyn   # 非線形ばねがあると弾塑性（--linear で弾性）
.venv/bin/stb report data/practice_wood_single_story.project.json -o tests/_tmp_out/book.pdf -v
.venv/bin/stb wallcalc data/sample_wall_quantity_2f.project.json -o tests/_tmp_out/wq.html -v
.venv/bin/stb loads seismic|wind|combinations …                               # --help で確認
.venv/bin/stb gui --port 8765                                            # http://127.0.0.1:8765/
.venv/bin/stb doctor                                                     # 使われている Python とライブラリ
```

- `report` / `wallcalc` / `loads` は Full 版のみ（`stb_cli/full_commands.py`）。
- 終了コード: `0` 成功、`1` 入力エラー、`2` 解析エラー。
- Mac の `stb gui` は、ブラウザではなく Structural Toolbox アプリのウィンドウで開く。リポジトリから起動したときは、アプリを `installer/mac/StructuralToolboxApp.swift` から `installer/dist/_dev_app/` に自動ビルドし（ソースが新しければ再ビルド）、リポジトリのサーバーを表示する。GUI の変更を確かめるのにインストーラは要らない。ブラウザで開くなら `STB_GUI_NATIVE=0 stb gui`。
- 出力は `-o` 省略で標準出力。試し書きは `tests/_tmp_out/`（Git 対象外）へ。`examples/cantilever.out` は追跡されているので上書きに注意。

## Python API

```python
from stb_engine import run_from_file
mdl, txt = run_from_file("data/input01.dat", "tests/_tmp_out/input01.out")
```

公開 API: `parse_input`, `solve_model`, `format_results`, `run_from_lines`, `run_from_file`, `modal_model`, `format_modal_results`。例外は `StbParseError`, `StbSolveError`。
結果配列の読み方（`e.forces` の行・符号、反力）は `docs/project_format.md` の「解析結果をスクリプトで使う」。

## テスト

```bash
.venv/bin/python -m unittest tests.test_engine tests.test_cli tests.test_data_models tests.test_gui -v
.venv/bin/python -m unittest tests.test_modal -v        # 1 ファイルだけ
```

- `tests/golden/*.npz` は解析結果の基準値（`tests/test_golden_results.py`）。解析コアを変えて数値が動いたら、意図した変化かを確認してから更新する。
- `tests/js/` は GUI の JavaScript のテスト（Node）。

## よくあるトラブル

| 症状 | 原因と対処 |
| --- | --- |
| `ModuleNotFoundError`（shapely など） | `~/.local/bin/stb` などシステム Python 側の `stb` が動いている。`head -1 "$(which stb)"` で確認し、`.venv/bin/stb` を使う。または `python3 -m pip uninstall structural-toolbox` |
| `.dat` の `LOAD` 行が効かない | `LOAD` は読まれない（黙って無視）。`PLOD` などに書き換える → `stb-dat-format` |

## 注意（md が古い箇所）

- `README.md` と `docs/setup_venv.md` のパス例 `stb_0_1` は旧フォルダ名。
- `README.md` のテスト例は一部のファイルだけ。`tests/` には他にも多数ある。
- `.claude/launch.json` は Windows 用のパス（`.venv/Scripts/python.exe`）。
