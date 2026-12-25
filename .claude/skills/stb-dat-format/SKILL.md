---
name: stb-dat-format
description: Structural Toolbox の入力ファイル .dat（MATE, SECT, NODE, ELEM, EJNT, CONS, PLOD, ELOD, EPLD, ALOD, GLOD, DLOD, DIAP, DMEM, DCON, WWLL, PMAT, PSEC, PLAY, SHEL, SLOD, NMAS, SKEL, NLEJ, NLAX, NLWW, PUSH, LNME, LCMB など）と出力 .out / .eig / .dyn / .psh（NDSP, REAC, EFRC, EWLD, SFRC, SSTR, SLYR, MODE, MSHP）の形式。.dat を書く・直す・読むとき、単位やコード値を確かめるとき、レコードの種類や列を追加・変更するときに使う。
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

- **知らないレコード名の行は読み飛ばされる**（`LOAD` など）。エラーにはならず、`mdl.input_warnings` に `Unknown record ...` が入り、`stb solve` / `stb validate` は stderr に、GUI は情報欄の `[Warnings]` に出す。点荷重は `PLOD`。
- `CONS` は `0` = 自由、`1` = 固定。
- `EJNT` は空欄 = 剛、`0` = ピン、正の値 = 半剛。負はエラー。
- `ELOD` / `EPLD` の `E_G` は `0` = 部材座標、`1` = 全体座標。`ELOD` の `T0, T1` は両方書くか両方省く（`0 <= T0 < T1 <= 1`）。三角形・台形は複数の `ELOD` を重ねる。
- `ALOD` の境界部材は閉じた三角形か四角形 1 つ（部材 3〜4 本）。
- `NMAS` は固有値解析だけに効く質量で、荷重ではない。`stb solve` は無視する。
- `WAVE`（地震波 `.acc` の参照：方向 0/1/2、ファイル、倍率）、`DAMP`（減衰：TYPE 0 なし / 1 剛性比例 / 2 Rayleigh）、`DYNA`（刻み・継続時間・SNAP、4 列目 PDELTA 0/1、5 列目 KDAMP 0 初期剛性 / 1 瞬間剛性。4・5 列目は弾塑性のときだけ効く）、`DOUT`（履歴を出す節点・要素・耐力壁：TYPE 0 / 1 / 2）、`DLVL`（層ごとの集計をする床の高さ）、`DSTA`（部材力・壁せん断力の包絡に足す静的荷重ケースと係数）は時刻歴応答解析 `stb dynamic` の設定。静的解析・固有値解析は無視する。地震波そのものは `.dat` に書かず、`.acc`（`DT`、`UNIT` = gal / m/s2 / g、値の並び）に置く。
- `SKEL`（骨格曲線：ID ≥ 1、HYST 0 弾性除荷 / 1 スリップ（木造）/ 2 バイリニア（鋼、SIDE 0 のみ）/ 3 武田型（RC、F1 ひび割れ・F2 降伏、SIDE 0 のみ）、SIDE 0 両側 / 1 正側のみ / -1 負側のみ、F1, A2, F2, A3…。F は kNm（材端）または kN（軸・壁）、A は折れ点後の剛性 ÷ 初期剛性で負なら下り勾配）、`NLEJ`（材端回転 Ryi, Rzi, Ryj, Rzj に SKEL 番号。剛接の材端は降伏まで剛で、A は 6EI/L に対する比）、`NLAX`（部材の軸ばね。SIDE 1 で引張のみのブレース）、`NLWW`（耐力壁 `WWLL` のせん断ばね。MODEL 0 と 1 のみ）、`PSTA` / `PLAT`（先に載せる荷重ケース / 荷重倍率を掛ける荷重ケースと係数）、`PUSH`（CTRL 0 荷重制御 / 1 変位制御、TARGET は荷重倍率または mm、STEPS、NODE、DIR、PDELTA）は荷重増分解析 `stb pushover` の設定。静的解析・固有値解析・時刻歴応答解析は無視する（ばねは弾性のまま）。層の表は `DLVL` の高さを使う。
- `LNME` の TYPE: 1 DL, 2 LL, 3 LL(E), 4 S, 5 W, 6 E, 7 custom（LABEL 必須）。固有値解析の質量は既定で TYPE 1 と 3 から取る。
- `DIAP` の `HMAX`、`DCON` の `SPACING` は記録だけで解析に使われない。`DOPN`（開口）も読むだけで、開口は解析に反映されない（警告が出る）。
- `WWLL` の `MODEL`: 0 等価ブレース、1 せん断パネル、3 壁エレメント（`MAT`, `T` 必須）。2 は予約。
- シェル要素：`PSEC`（板断面：MTYPE 0 = `MATE` の等方、1 = `PMAT` の直交異方、2 = `PLAY` の積層。T は mm、THETA は断面 x 軸の角度）、`PMAT`（EX, EY, GXY, NUXY, GXZ, GYZ, GAMMA。`MATE` とは別の番号）、`PLAY`（PSEC, NO, T, MTYPE, MAT, ANGLE。NO 1 が下面側）、`SHEL`（ID, PSEC, N1〜N4。N4 が空なら三角形。節点は周に沿って並べ、法線はその右ねじ。`ELEM` とは別の番号）、`SLOD`（LC, TRGT 0 SHEL / 1 PSEC / 2 全部, ID, DIR 0 法線 / 1〜3 全体 X・Y・Z / 4〜6 投影面積あたり, P kN/m²）。
- シェルの局所 x は「全体 X を面に投影し THETA だけ回した向き」（法線が X から 1° 以内なら全体 Y を投影）。`MATE` を等方として使うと ν = E/2G − 1 で、0〜0.5 の外はエラー（木材は `PMAT`）。自重は `GLOD` で入る。要素分割はしない（Grasshopper のメッシュから書き出す）。

## 出力

| ファイル | タグ |
| --- | --- |
| `.out`（`stb solve`） | `SFRC` シェルの断面力（要素中心、局所座標：NX, NY, NXY kN/m、MX, MY, MXY kNm/m で上面引張が正、QX, QY kN/m）、`SSTR` シェルの上面・下面の応力（N/mm²）、`SLYR` 積層断面の層ごとの応力（T23 がローリングシア）、`SPRP` 断面性能、`NDSP` 変位、`REAC` 反力、`EFRC` 部材端力、`EWLD` 部材荷重の区間（断面力図用。`T0 = T1` の行は `EPLD`） |
| `.eig`（`stb modal`） | `MODE` 周期・刺激係数・有効質量比、`MASS` 節点質量、`MSHP` モード形 |
| `.dyn`（`stb dynamic`） | `BSMX` 最大ベースシア、`LVMX` 層ごとの最大（層せん断力・変位・層間変形角）、`NMAX` 節点の最大応答、`EMAX` / `EMIN` 部材力の包絡（材端 12 個＋中央の曲げ 2 個、地震動による分）、`ESTA` / `ECMX` / `ECMN` 長期荷重の部材力とそれを足した包絡、`WMAX` / `WCMB` 耐力壁のせん断力、`SMAX` / `SMIN` シェルの断面力の包絡（要素中心の 8 成分、`SFRC` と同じ並び）と `SSTA` / `SCMX` / `SCMN`（長期荷重とそれを足した包絡）、`THBS` / `THND` / `THEL` / `THWL` / `THEN` 時刻歴。非線形ばねがあると弾塑性で解き、`SPMX` ばねの最大・塑性率・累積塑性変形・終了時の変形、`SYLD` 降伏の順番（時刻）、`THSP` 履歴ループ（`DOUT` の要素・壁のばね）が加わる。変位・部材力は長期荷重（`DSTA`）を載せた状態からの変化 |
| `.psh`（`stb pushover`） | `PSTP` ステップごとの荷重倍率・代表点変位・ベースシア・降伏ばね数、`PYLD` 降伏の順番（ばねが骨格曲線の折れ点を越えたステップ）、`PSPR` ばねの力・変形・塑性率、`PLVL` 層せん断力と層間変形角、`PWLL` 耐力壁のせん断力、`PNDS` / `PEFC` 指定ステップの節点変位と部材力（先に載せた荷重を含む） |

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
