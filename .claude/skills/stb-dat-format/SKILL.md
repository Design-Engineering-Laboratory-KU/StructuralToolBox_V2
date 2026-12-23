---
name: stb-dat-format
description: Structural Toolbox の入力ファイル .dat（MATE, SECT, NODE, ELEM, EJNT, CONS, PLOD, ELOD, EPLD, ALOD, GLOD, DLOD, DIAP, DMEM, DCON, WWLL, NMAS, LNME, LCMB など）と出力 .out / .eig（NDSP, REAC, EFRC, EWLD, MODE, MSHP）の形式。.dat を書く・直す・読むとき、単位やコード値を確かめるとき、レコードの種類や列を追加・変更するときに使う。
---

# `.dat` 入力と `.out` / `.eig` 出力

正本: `docs/input_format.md`（列の定義はここを読む。下は取り違えやすい点だけ）
パーサ: `classes/io.py` の `ReadLines`。GUI のエディタ、`stb solve`、`stb validate` が同じものを使う。

## 書式

- 1 行 1 レコード、カンマ区切り。`#` 始まりはコメント。
- 1 列目は大文字 4 文字のレコード名。以降は位置で決まる数値（`KEY=value` は不可）。
- 区分は整数コード。各レコード群の前に列を説明する `# ---` コメントを置く。
- 順序: `MATE`, `SECT` → `NODE` → `ELEM`（`EJNT`）→ `CONS` → 荷重 → `LNME`, `LCMB` → `AXIS`, `PLOT`。
- 荷重レコードには必ず `LC`（荷重ケース番号）が要る。

## 単位（入力）

| 量 | 単位 |
| --- | --- |
| 節点座標 | m |
| E, G, Fy（`MATE`, `DMAT`） | N/mm² |
| γ | kN/m³ |
| 断面寸法、構面の厚さ | mm |
| `PLOD` | kN, kNm |
| `ELOD` / `EPLD` / `ALOD` | kN/m / kN / kN/m² |
| `GLOD` | m/s² |
| `NMAS` | t |
| `EJNT` 回転ばね / 軸ばね | kNm/rad / kN/mm |
| `BETA`, `THETA` | 度 |

内部は N, m に換算される。`.out` は変位 m・rad、力 kN・kNm。Python で `mdl` を直接読むと N・N·m。

## 取り違えやすい点

- **`LOAD` は読まれない**。エラーにならず黙って無視される（`data/input01.dat` に残っている）。点荷重は `PLOD`。
- `CONS` は `0` = 自由、`1` = 固定。
- `EJNT` は空欄 = 剛、`0` = ピン、正の値 = 半剛。負はエラー。
- `ELOD` / `EPLD` の `E_G` は `0` = 部材座標、`1` = 全体座標。`ELOD` の `T0, T1` は両方書くか両方省く（`0 <= T0 < T1 <= 1`）。三角形・台形は複数の `ELOD` を重ねる。
- `ALOD` の境界部材は閉じた三角形か四角形 1 つ（部材 3〜4 本）。
- `NMAS` は固有値解析だけに効く質量で、荷重ではない。`stb solve` は無視する。
- `WAVE`（地震波 `.acc` の参照：方向 0/1/2、ファイル、倍率）、`DAMP`（減衰：TYPE 0 なし / 1 剛性比例 / 2 Rayleigh）、`DYNA`（刻み・継続時間）、`DOUT`（履歴を出す節点・要素）、`DLVL`（層ごとの集計をする床の高さ）は時刻歴応答解析 `stb dynamic` の設定。静的解析・固有値解析は無視する。地震波そのものは `.dat` に書かず、`.acc`（`DT`、`UNIT` = gal / m/s2 / g、値の並び）に置く。
- `LNME` の TYPE: 1 DL, 2 LL, 3 LL(E), 4 S, 5 W, 6 E, 7 custom（LABEL 必須）。固有値解析の質量は既定で TYPE 1 と 3 から取る。
- `DIAP` の `HMAX`、`DCON` の `SPACING` は記録だけで解析に使われない。`DOPN`（開口）も読むだけで、開口は解析に反映されない（警告が出る）。
- `WWLL` の `MODEL`: 0 等価ブレース、1 せん断パネル、3 壁エレメント（`MAT`, `T` 必須）。2 は予約。

## 出力

| ファイル | タグ |
| --- | --- |
| `.out`（`stb solve`） | `SPRP` 断面性能、`NDSP` 変位、`REAC` 反力、`EFRC` 部材端力、`EWLD` 部材荷重の区間（断面力図用。`T0 = T1` の行は `EPLD`） |
| `.eig`（`stb modal`） | `MODE` 周期・刺激係数・有効質量比、`MASS` 節点質量、`MSHP` モード形 |
| `.dyn`（`stb dynamic`） | `BSMX` 最大ベースシア、`LVMX` 層ごとの最大（層せん断力・変位・層間変形角）、`NMAX` 節点の最大応答、`EMAX` / `EMIN` 部材端力の包絡、`THBS` / `THND` / `THEL` / `THEN` 時刻歴 |

## レコードや列を追加・変更するとき

1. `classes/io.py` の `ReadLines` と、モデル側（`classes/mdl.py` ほか）を直す。結果の入力エコーは `RegisterResultData`。
2. `docs/input_format.md` に列・単位・コード値・例を書く。
3. `tests/` にテストを足す。既存ファイルが同じ結果になることを `tests/test_golden_results.py` で確認する。
4. 他に同じレコードを読む・書く場所を確認する:
   - GUI: `stb_gui/model_json.py`、`.dat` 編集（`tests/test_gui_dat_edit.py`）
   - Grasshopper: `STb Assembly from file` が読むレコードと `STB Assemble Model` が書くレコード（`grasshopper/gha/*.cs`）、`grasshopper/stb_out_parser.py` → `stb-grasshopper`
   - `classes/dat_format.py`、`tools/fix_dat_comment_headers.py`（コメント見出し）
5. 省略した列は従来と同じ結果になるようにする（既存の `.dat` を壊さない）。

確認:

```bash
.venv/bin/stb validate mymodel.dat -v
```
