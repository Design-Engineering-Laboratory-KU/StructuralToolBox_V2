---
name: stb-project-report
description: Structural Toolbox の model.project.json（建物情報、grids、stories、member_classes、report、wall_quantity、design_checks、load_conditions、foundation）と、そこから作る構造計算書（stb report、PDF §1〜§15）・壁量計算書（stb wallcalc）・木造/鋼/接合/床/基礎の検定・地震/風荷重（stb loads）。project.json を書く・直すとき、計算書の章や表を変えるとき、検定や荷重拾いを追加するとき、ASTIM 計算書との対応範囲を確かめるときに使う。
---

# `project.json`・計算書・検定

正本:
- `docs/project_format.md` — キーの定義と計算方法（664 行。下の表で節を選んで読む）
- `docs/report_gap_map.md` — ASTIM 計算書の章との対応と、対象外・手作業確認の範囲

## 位置づけ

- `model.dat` の隣に `model.project.json` を置く（任意）。`.dat` は変えない。節点・部材・荷重は `.dat`、建物としての意味付けは `project.json`。
- サイドカーが無ければ `load_project_for_dat()` は `None` を返す（`required=True` で例外）。`.dat` だけの使い方を壊さない。
- 必須の骨格: `schema: 1`、`model.dat`（JSON からの相対パス）、`building`、`grids`、`stories`、`member_classes`、`report`。
- `member_classes[].kind`: `beam`, `column`, `brace`, `foundation_beam`, `panel`, `support`, `lateral_resisting_element`, `other`。
- `building.structure` は検定が読むキーワード（`wood` など）。表示用の文は `structure_label`。

## コマンド（Full 版のみ）

```bash
.venv/bin/stb report   model.project.json -o tests/_tmp_out/book.pdf -v     # .md / .html / .pdf
.venv/bin/stb wallcalc model.project.json -o tests/_tmp_out/wq.html -v      # 解析不要（読むだけ）
.venv/bin/stb loads seismic|wind|combinations …                                   # 表示だけ、または --write-dat
```

`stb loads … --write-dat` は連動する `.dat` を書き換える。実行前に対象の `.dat` を確認する。
見本: `data/practice_wood_single_story.*`、`data/sample_wall_quantity_2f.*`。

## `docs/project_format.md` のどこを読むか

| やること | 節 | コード |
| --- | --- | --- |
| 骨格・キーの意味 | Minimal example / Fields | `stb_project/schema.py` |
| 壁量計算（必要壁量、存在壁量、四分割法、N値、柱の小径） | 壁量計算 (`wall_quantity`) | `stb_project/wall_quantity_settings.py`, `stb_checks/wall_quantity.py`, `wall_balance.py`, `n_value.py`, `column_size.py`, `stb_reports/wall_quantity_*.py` |
| 計算書 PDF の章立て・添付・図の設定 | 構造計算書 (PDF) / `report` | `stb_reports/calc_book/`, `stb_reports/pdf.py`, `runner.py` |
| 層間変形角・剛性率 | `design_checks.story_drift` | `stb_practice/structural_indices.py` |
| 地震用重量、Ai 分布、`method` | `load_conditions.seismic` | `stb_loads/seismic.py`, `mass_level.py`, `applied_seismic.py` |
| 風荷重 | 風圧力の節 | `stb_loads/wind*.py` |
| 木造部材の検定、たわみ | `design_checks.wood` | `stb_checks/wood.py`, `wood_standard.py`, `beam_spans.py` |
| 鋼管、別添で検定する部材 | `design_checks.steel`, `attachment_checks` | `stb_checks/steel_standard.py` |
| 接合金物、床 | `joint_*` / 床の検定 | `stb_checks/wood_joints.py`, `wood_floors.py` |
| 基礎（接地圧、転倒、基礎梁） | 基礎 (`foundation`) | `stb_checks/foundation.py`, `foundation_beams.py`, `stb_project/foundation_settings.py` |
| 解析結果を Python で読む | 解析結果をスクリプトで使う | `stb_engine/results.py` |

## 取り違えやすい点

- 単位が節ごとに違う。`project.json` は kN・kN/m²・mm・m が混ざるので、その節の表で確かめる。
- 地震の `method`: `ai_distribution`（既定。ツールが DLOD を出力）と `direct_dat`（`.dat` に直接入力。DLOD は出力しない。`--write-dat` はエラー）。
- 地震用重量は既定で `LNME` TYPE 1 + TYPE 3。DLOD の圧力は層せん断力 Qi ではなく階の地震力 Fi。
- 層間変形角は節点の高さの差（実長）で割る。階高では割らない。
- 設計用一次固有周期は式（T = (0.02 + 0.01α)h）か直接入力。固有値解析の結果は使わない。
- `design_checks.wood.materials` が空だと簡易法（荷重継続期間・座屈を考慮しない）になり、帳票に明記される。
- 基礎盤の断面検定は未対応。`report.attachments` で別添の PDF を結合する。
- 基礎梁の自重を解析モデルに入れているなら `beam_lines` と二重に数えない。
- `Python` から読む結果は N・N·m。`e.forces[行, 添字]` の添字は `list(mdl.lcs).index(荷重ケース番号)`。

## 変更するときの進め方

1. 対象範囲を `docs/report_gap_map.md` で確かめる（木造平屋 MVP が基準。対象外・手作業確認とした項目を黙って「対応」にしない）。
2. キーを足すなら `stb_project/` のスキーマ → 検定・荷重（`stb_checks/`, `stb_loads/`）→ 帳票（`stb_reports/`）の順。解析コア `classes/` には入れない。
3. 省略時は従来と同じ出力にする。未対応や仮定は警告として帳票に出す（日本語の文は `stb_reports/warning_text.py`）。
4. `docs/project_format.md` に、キー・単位・既定値・計算方法を書く。
5. テスト: `tests/test_project_schema.py`, `test_report_draft.py`, `test_calc_book.py`, `test_wall_quantity*.py`, `test_wood_*.py`, `test_foundation*.py`, `test_seismic_ai_distribution.py`, `test_wind_loads.py`, `test_structural_indices.py` から該当するもの。
6. PDF は実際に作って開いて見る（改ページ・図・フォント）。本文は MS 明朝 / MS ゴシック、無い環境では同梱の BIZ UD ゴシックになるので、Mac と Windows で見た目が変わる。
7. GUI にも出すなら `stb_gui/report_view.py`, `project_view.py`, `project_edit.py`, `wall_quantity_view.py`, `loads_view.py`。Full 専用のファイルを増やしたら `installer/editions.py` に登録する。

## 性格

出力は確認申請用の下書き・検算用です。法規への適合や審査機関ごとの様式は設計者が最終確認する前提で、帳票もその旨を書きます。
