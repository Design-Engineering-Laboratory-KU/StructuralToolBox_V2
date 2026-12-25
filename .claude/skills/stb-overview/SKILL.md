---
name: stb-overview
description: Structural Toolbox の全体構成（classes / stb_engine / stb_cli / stb_gui / stb_project / stb_loads / stb_checks / stb_reports / installer）と、機能をどの層に置くかの方針。新しい機能の置き場所を決めるとき、複数の層にまたがる変更をするとき、リポジトリの構成を聞かれたときに使う。
---

# Structural Toolbox の構成と置き場所

正本: `docs/project_overview.md`（図と表はそちらを読む）

## 層

```
.dat ─→ classes/（解析コア）─→ stb_engine/（公開API）─→ stb_cli/ ・ stb_gui/
            stb_project/（project.json）─→ stb_loads/ ・ stb_checks/ ─→ stb_reports/
```

| 場所 | 役割 |
| --- | --- |
| `classes/` | FEM 本体。`io.py`（`ReadLines` / `RegisterResultData`）、`mdl.py`（`Mdl`）、`solve.py`、`elm.py`、`shell.py`（シェル要素）、`modal.py`（固有値）、`dynamic.py`（時刻歴応答）、`pushover.py` と `nlspring.py` / `nlsystem.py`（荷重増分・非線形ばねと履歴則）、`nldynamic.py`（弾塑性の時刻歴応答） |
| `stb_engine/` | 薄い公開 API。`parse_input`, `solve_model`, `format_results`, `run_from_file`, `modal_model`, `dynamic_model`, `pushover_model` |
| `stb_cli/` | `stb` コマンド。`main.py`（共通）と `full_commands.py`（Full 版のみ） |
| `stb_gui/` | FastAPI + Three.js。`server.py`, `model_json.py`, `static/` |
| `stb_project/` | `model.project.json` のスキーマと設定 |
| `stb_loads/` | 地震・風・重量の荷重拾い |
| `stb_checks/` | 木造・鋼・壁量・基礎などの検定 |
| `stb_reports/` | 計算書・壁量計算書（Markdown / HTML / PDF） |
| `stb_practice/` | 演習用のサマリー |
| `installer/` | 配布物のビルド専用。アプリのロジックは置かない |
| `grasshopper/` | `.gha`（C#）とサンプル |

## 置き場所の決め方

| やりたいこと | 触る場所 | 併せて読むスキル |
| --- | --- | --- |
| 解析式・剛性・荷重処理 | `classes/` | `stb-fem-core` |
| `.dat` のレコードを増やす | `classes/io.py`, `docs/input_format.md`, `tests/` | `stb-dat-format` |
| CLI コマンドを増やす | `stb_cli/main.py`（Full 専用なら `full_commands.py`） | `stb-dev-setup` |
| GUI の表示 | `stb_gui/model_json.py`, `stb_gui/static/viewer.js` | — |
| 物件情報・通り・層・帳票設定 | `stb_project/` | `stb-project-report` |
| 検定・計算書 | `stb_checks/`, `stb_reports/` | `stb-project-report` |
| インストーラ | `installer/`, `.bat`, `docs/インストール*.md` | `stb-installer` |

## 守ること

- `classes/` に実務帳票・教育 UI のロジックを入れない。通り・層・偏心率・検定・帳票は外側の層に置く。
- `classes/` はフラット import 前提（`import classes.solve` など）。通常のパッケージ構成に変えると影響が大きい。
- `stb_engine/` は薄く保つ。CLI・GUI・Grasshopper はここを通す。
- Full 版だけの機能を追加したら `installer/editions.py` の `FULL_ONLY_*` に登録する。Simple 版のビルドは、除外したコードへの import が残っているとエラーで止まる。
- バージョン番号は直下の `VERSION` だけに書く（`tests/test_version.py` が確認する）。
