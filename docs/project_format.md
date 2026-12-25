# Project sidecar format (`model.project.json`)

`model.project.json` is an optional JSON file placed next to an existing
analysis input file. It does not replace or change the low-level `.dat` format.
The `.dat` file remains the source for nodes, elements, sections, loads, and
analysis cases. The project file adds the minimum building-level information
needed for practice reports and classroom views.

Default sidecar name:

| Analysis file | Project file |
|---|---|
| `model.dat` | `model.project.json` |
| `data/input01.dat` | `data/input01.project.json` |

## Minimal example

```json
{
  "schema": 1,
  "model": {
    "dat": "model.dat"
  },
  "building": {
    "name": "Sample wooden single-story building",
    "location": "Tokyo",
    "use": "residential",
    "structure": "wood",
    "calculation_route": "route-1",
    "designer": {
      "name": "Structural Toolbox User",
      "qualification": "",
      "license_number": "",
      "contact": ""
    }
  },
  "grids": [
    {"name": "X1", "direction": "x", "coordinate": 0.0},
    {"name": "X2", "direction": "x", "coordinate": 3.64},
    {"name": "Y1", "direction": "y", "coordinate": 0.0},
    {"name": "Y2", "direction": "y", "coordinate": 2.73}
  ],
  "stories": [
    {"name": "1", "elevation": 0.0, "height": 3.0}
  ],
  "member_classes": [
    {
      "name": "main_columns",
      "kind": "column",
      "element_ids": [1, 2, 3, 4],
      "story": "1",
      "use": "wood column",
      "notes": ""
    },
    {
      "name": "roof_beams",
      "kind": "beam",
      "element_ids": [5, 6],
      "story": "1",
      "use": "wood beam",
      "notes": ""
    }
  ],
  "report": {
    "title": "Structural calculation draft",
    "mode": "practice",
    "language": "ja",
    "format": "markdown",
    "include_manual_items": true,
    "include_warnings": true
  }
}
```

## Fields

`schema`
: Schema version. The first supported version is `1`.

`model.dat`
: Path to the existing analysis `.dat` file, relative to this JSON file.

`building`
: Building overview for report front matter: name, location, use, structure,
  calculation route, and designer information. `structure_label` (optional) is
  the text the reports print for the structure, e.g. `"木造（一部 鉄骨造）"`;
  `structure` itself stays the keyword the checks read (`wood`). Empty designer
  fields print as `-`.

`grids`
: Grid lines used by practice and education layers. `direction` is `x` or `y`;
  `coordinate` uses the same metre coordinate system as `NODE` records.

`stories`
: Story definitions. `elevation` and `height` are metres. For the first MVP,
  a wooden single-story project can define one story with `name: "1"`.

`member_classes`
: Meaning added on top of `.dat` element IDs. Supported `kind` values are
  `beam`, `column`, `brace`, `foundation_beam`, `panel`, `support`,
  `lateral_resisting_element`, and `other`.

`report`
: Report generation settings. `mode` is `practice`, `education`, or `debug`.
  `format` is `markdown`, `html`, or `pdf`; the MVP starts from Markdown.

`wall_quantity` (optional)
: 木造壁量計算（2025年4月施行の壁量基準、在来軸組構法、2階建てまで）。
  See [壁量計算 (`wall_quantity`)](#壁量計算-wall_quantity) below.

## 壁量計算 (`wall_quantity`)

Optional block for the 2025 wall-quantity check (令第46条第4項・昭56建告第1100号改正).
The calculation lives in `stb_checks/wall_quantity.py`
(`build_wall_quantity_summary(mdl, project)`); rated walls come from the model's `WWLL`
records and stories from `project.stories` (1 or 2 stories, sorted by `elevation`).

```json
"wall_quantity": {
  "enabled": true,
  "standard": "2025",
  "seismic": {
    "method": "spec",
    "c0": 0.2,
    "roof": "tile",
    "exterior_wall": "siding",
    "solar": {"mode": "standard"},
    "ceiling_insulation": {"mode": "default"},
    "wall_insulation": {"mode": "custom", "layers": [{"density_kg_m3": 16, "thickness_mm": 105}]}
  },
  "wind": {"coefficient_cm_m2": 50},
  "stories": [
    {"story": "1", "floor_area_m2": 62.93, "height_m": 2.985, "wind_area_x_m2": 30.5, "wind_area_y_m2": 24.0,
     "plan_polygons": [[[0, 0], [8.19, 0], [8.19, 7.28], [0, 7.28]]]},
    {"story": "2", "floor_area_m2": 49.68, "height_m": 2.86,  "wind_area_x_m2": 12.2, "wind_area_y_m2": 9.8,
     "plan_polygons": [[[0, 0], [6.825, 0], [6.825, 7.28], [0, 7.28]]]}
  ],
  "walls": [
    {"wwll_id": 12, "kind": "brace", "brace_section": "45x90", "brace_layout": "single"},
    {"wwll_id": 30, "exclude": true, "notes": "開口部のため除外"}
  ],
  "columns": [
    {"story": "1", "x": 8.19, "y": 3.64, "corner": false, "name": "C12"}
  ],
  "quasi_walls": [
    {"name": "Q1", "story": "1", "direction": "x", "length_m": 0.91, "type": "quasi",
     "material": "panel", "base_multiplier": 2.5, "material_height_m": 2.1, "clear_height_m": 2.6,
     "x": 3.64, "y": 0.0}
  ],
  "quasi_over_half_verified": false
}
```

### 地震力に対する必要壁量

`Lw = (Ai·C0·Σwi) / (0.0196·Afi)` [cm/m²], `Ai = 1 + (1/√αi − αi)·2T/(1+3T)`, `T = 0.03h`.
The result is rounded up to an integer and multiplied by the floor area.

| `seismic` key | Meaning |
| --- | --- |
| `method` | `spec` (default): Σwi is built the same way as the 日本住宅・木材技術センター 表計算ツール（在来軸組工法用 ver1.2）. `direct`: Σwi per story is given by `stories[].weight_kN` (the load each story carries, kN). |
| `c0` | 標準せん断力係数 (default 0.2; 0.3 where 令88条2項の軟弱地盤 is designated) |
| `building_height_m` | 建物の高さ h. Default = 0.9 + Σ階高 + 0.5 (the tool's convention) |
| `single_story_lw_cm_m2` | 平屋の床面積に乗ずる数値 for 四分割法 (1F side strips with no 2nd floor above). Computed automatically with `spec`; give it for `direct`. |
| `roof` | `tile` 瓦屋根（ふき土無）1300 / `slate` スレート屋根 1000 / `metal` 金属板ぶき 650 N/m² |
| `exterior_wall` | `earth` 土塗り壁等 1000 / `mortar` モルタル等 890 / `siding` サイディング 600 / `metal` 金属板張 500 / `wood_board` 下見板張 350 N/m² |
| `solar.mode` | `none`, `standard` (260 N/m²), `mass` (`mass_kg` spread over the largest floor area) |
| `ceiling_insulation`, `wall_insulation` | `default` (100 / 70 N/m²) or `custom` with density × thickness layers (wall: up to 2 layers) |

`spec` also uses the tool's fixed values: 開口部（トリプルガラス）400, 内壁 200 N/m² per 2.8 m story height,
床 610, 積載（地震用）600 N/m². Wall loads are converted to floor-area loads with the tool's 6 m × 16.5 m
reference plan and 9 % opening ratio. Results reproduce the MLIT 補足資料 example (1F 46 / 2F 28 cm/m²)
and the 早見表 values (see `tests/test_wall_quantity.py`).

`stories[].height_m` is the tool's 階高: 2F = 小屋梁・桁上端〜2階床梁上端, 1F = 2階床梁上端〜土台上端.
It defaults to `project.stories[].height`.

### 風圧力に対する必要壁量

`stories[].wind_area_x_m2 × wind.coefficient_cm_m2` (default 50; 特定行政庁が指定する区域は 50〜75).
`wind_area_x_m2` is the 見付面積 used for the **X-direction walls** (the elevation that faces wind blowing
along X, i.e. the YZ-plane projection), measured above each floor level + 1.35 m. `wind_area_y_m2` is the
same for Y-direction walls.

### 存在壁量

- Rated walls: every `WWLL` record, assigned to the story whose `elevation` matches the bottom nodes
  (or `walls[].story`). Amount = effective multiplier × length (cm).
- `walls[]` overrides per `wwll_id`: `kind` (`brace` applies αh = 3.5·Ld/H0 ≤ 1.0 when the wall height
  exceeds 3.2 m), `multiplier`, `story`, `exclude`.
- 倍率上限 7.0: WWLL records on the same frame (same story, direction, position, length) are summed and
  scaled down to 7.0 in total.
- `quasi_walls[]` (準耐力壁等): `type` = `quasi` (準耐力壁) or `hanging_waist` (垂れ壁・腰壁);
  multiplier = `base_multiplier` × 0.6 × `material_height_m`/`clear_height_m` (`material: panel`) or
  0.5 × ratio (`material: lath` 木ずり). Width / height conditions are reported as warnings.
  `x`, `y` are the plan coordinates of the wall **center** (needed for 四分割法 and N値計算).
- 準耐力壁等 are counted up to 1/2 of the required quantity of each story and direction. Set
  `quasi_over_half_verified: true` only when 柱の折損等の脆性的な破壊が生じないこと has been confirmed;
  then the full amount is counted.

Each story and direction passes when 存在壁量 ≥ max(地震力, 風圧力の必要壁量). The summary also lists the
applicability limits (階数 ≤ 2, 延べ面積 ≤ 300 m², 高さ ≤ 16 m).

### 壁配置のバランス（四分割法）

`stb_checks/wall_balance.py` (`summary.balance`). `stories[].plan_polygons` gives the floor outline of each
story ([[x, y], ...], m; several polygons are merged). Without it the bounding rectangle of the wall end
points is used and a warning is issued.

- The plan's extent perpendicular to the walls is split into quarters. X-direction walls use the 下/上
  strips (y), Y-direction walls the 左/右 strips (x). Walls whose line lies in a strip, including on the 1/4
  line, are counted.
- 必要壁量 = strip area (plan ∩ strip) × 床面積に乗ずる数値. In a two-story building a 1F strip uses the
  2階建ての1階 value when any part of the 2F plan lies over it, otherwise the 平屋 value
  (`single_story_lw_cm_m2`; 審査マニュアル 図3-18).
- Passes when both 壁量充足率 > 1.0, or 壁率比 (small/large) ≥ 0.5.
- 準耐力壁等 are excluded unless they exceed 1/2 of the required quantity in some story and direction.
- When a frame exceeds the 7.0 cap, the check is done both with the capped and with the actual (実態)
  multipliers, and both must pass.

### 柱頭・柱脚の接合方法（N値計算法）

`stb_checks/n_value.py` (`summary.n_values`). Columns are taken from the wall end points (WWLL bottom line
N1–N2, quasi walls from center ± length/2), and also from 1F positions below 2F wall-end columns.

- `N = A1·B1·H1/2.7 − L` (平屋, 2F, 1F with no 2F above);
  `N = A1·B1·H1/2.7 + A2·B2·H2/2.7 − L` (1F with 2F above). H is the story height; 3.2 m or less counts as
  2.7. B = 0.8 at a 出隅 column, otherwise 0.5. L = 0.4 / 0.6 for single-story-type columns, and
  1.0 / 1.6 for 1F columns with a 2nd floor above (出隅 / other).
- A = |Σ multiplier on one side − Σ on the other side| + 筋かい補正値 (表3-14), using the actual
  multipliers (after αh, without the 7.0 cap). N is computed for X and Y and the larger value governs.
- 筋かい: give `walls[].brace_section` (`15x90` (also 鉄筋φ9), `30x90`, `45x90`, `90x90`) and
  `brace_layout` (`single` / `x`; default from WWLL `LAYO`). A single brace runs from the N1 column foot
  to the column head above N2, so the N2 column takes the brace top (柱頭側 +, 柱脚側 −).
- 出隅: from `columns[].corner` when given, otherwise convex vertices of `plan_polygons`, otherwise
  L-shaped wall junctions.
- 準耐力壁等 count as multiplier 0 unless they exceed 1/2 of the required quantity, except frames whose
  準耐力壁等 multiplier exceeds 1.5.
- The joint is selected from 表3-16 (い)〜(ぬ) (N ≤ 0, 0.65, 1.0, 1.4, 1.6, 1.8, 2.8, 3.7, 4.7, 5.6).
  Above 5.6 the column is reported as 要検討 with 必要耐力 5.3·N kN.

### 柱の小径

`stb_checks/column_size.py` (`summary.column_size`), following the three methods of the 表計算ツール
(令43条1項・6項, 平12建告1349号). Optional `wall_quantity.column_size` block:

```json
"column_size": {
  "enabled": true,
  "check_model_columns": true,
  "stories": [
    {"story": "1", "jas": "JAS目視等級区分構造用製材", "species": "すぎ", "grade": "二級"},
    {"story": "2", "fc_n_mm2": 24.6, "label": "ひのき E90", "length_mm": 2700}
  ],
  "tributary_checks": [
    {"name": "C12", "story": "1", "location": "outer", "b_mm": 105, "d_mm": 105, "area_m2": 6.2}
  ]
}
```

- Column load Wd (kN/m², 固定+積載, 積載 1300 N/m² for columns, no snow) is built from the same
  specification as the seismic `spec` method, for 外周部 and 内部 columns. With `seismic.method: direct`
  give `outer_load_kN_m2` / `inner_load_kN_m2` per story.
- l (横架材相互間の垂直距離) = 階高 − 105 mm (平屋・2F) / − 120 mm (2階建ての1階), or `length_mm`.
- 必要小径 de (2-1: すぎ無等級 Fc 17.7, 2-2: the story's material) uses the 外周部 load with Ae = 5 m² and
  the 告示 buckling formula, and 有効細長比 ≤ 150. Materials are given by (`jas`, `species`, `grade`) from
  the tool's 基準強度 table (`stb_project/column_fc_table.py`) or directly by `fc_n_mm2`.
- 2-3 柱の負担可能面積 is listed for 105 and 120 square columns (外周部 / 内部); `tributary_checks`
  compare a given column size and load area against it.
- Model columns (vertical, rectangular, not auto-generated elements) are grouped by story and section and
  checked as min(b, d) ≥ de.
- Results reproduce the tool's 入力例 sheet (see `tests/test_column_size.py`).

`summary.overall_status` combines the 適用範囲, 壁量, 四分割法, N値 and 柱の小径 results.

### 適用範囲・構造計算による項目・根拠の文

| key | Meaning |
| --- | --- |
| `structural_calculation` | `true`: the building is verified by structural calculation. An 適用範囲 item out of range (階数 2 以下・延べ面積 300 m² 以下・高さ 16 m 以下) then prints `構造計算による` instead of `NG`. Without it, an item out of range makes the 総合判定 `NG` (the 総合判定 table has an 適用範囲 row). |
| `column_size.structural_calculation` | `true`: 令第43条第1項ただし書. The 柱の小径 section prints `構造計算による` and no size is calculated. |
| `seismic.weight_basis` | Source of the directly entered Σwi (a document name); printed under the 必要壁量 table. |
| `wind.area_basis` | Source of the 見付面積; printed under the 風圧力 table. |
| `columns[].uplift_kN` | Uplift of that column from the frame analysis (kN, 0 or more). The joint is chosen for the larger of this and the N値 requirement; the N値 table then shows both, and `*` marks the columns the analysis governs. |
| `attachments` | PDF files appended to the wall quantity PDF, like `report.attachments`. |

```json
"wall_quantity": {
  "structural_calculation": true,
  "seismic": { "method": "direct", "weight_basis": "荷重表（重量集計）による" },
  "wind": { "area_basis": "立面図による" },
  "column_size": { "structural_calculation": true },
  "columns": [ { "story": "1", "x": 0.0, "y": 0.0, "uplift_kN": 12.3 } ],
  "attachments": ["壁量計算書の補足.pdf"]
}
```

### 壁量計算書の出力

`stb_reports/wall_quantity_report.py` builds the 確認申請用 壁量計算書 (draft) from the summary:
一般事項・総合判定, 準拠基準・適用範囲, 地震力（単位荷重・Lw）, 風圧力, 存在壁量（壁リスト）, 壁量判定（表3-12）,
準耐力壁等の割合（表3-11）, 四分割法（表3-13・耐力壁配置図）, N値計算（柱リスト・接合部図）, 柱の小径, 警告.

- HTML: A4 print layout with SVG plan figures; open it in a browser and print / save as PDF.
- Markdown: the same tables without figures.

```bash
stb wallcalc data/sample_wall_quantity_2f.project.json -o wall_quantity.html -v
```

The input may also be a `.dat` with a `.project.json` sidecar. Only parsing is needed (no solve). In the
GUI (Advanced), **Wall quantity…** opens the report for the current model
(`GET /api/wall-quantity/report?path=...`). A complete example is
`data/sample_wall_quantity_2f.dat` + `data/sample_wall_quantity_2f.project.json` (synthetic two-story house
with a single-story 下屋, a braced wall, a 腰壁・垂れ壁 and column materials).

## 構造計算書 (PDF)

```bash
stb report data/practice_wood_single_story.project.json -o book.pdf -v
```

出力先が `.pdf` なら PDF を作ります（`--format pdf` でも指定できます）。GUI では Advanced の **Calculation book (PDF)** から作成します。

章立ては §1 一般事項から §15 エコーデータまでで、略伏図・略軸組図・応力図・変形図・支点反力図・検定比図と、応力表・変位表・木造部材の検定表を含みます。

- 通り名は `grids` の名前を使います。`grids` が空のときは、柱の位置から `X1, X2, …` / `Y1, Y2, …` を自動で付けます。
- 応力図以降の荷重ケースは `design_checks.wood.load_cases` です。未設定なら全荷重ケースを出力します。
- `report.attachments` に PDF のパスを並べると、本文の後ろに結合します。相対パスは `project.json` のフォルダが基準です。

```json
"report": { "attachments": ["地盤改良検討書.pdf"] }
```

基礎盤の断面検定は未対応です。別途計算して `attachments` で添付してください。

### 計算書の内容を足す・省く (`report`)

どれも省略できます。省略したときの出力は従来と同じです（エコーは出力、略伏図の符号は代表だけ）。

| key | 内容 |
| --- | --- |
| `standards` | 準拠した規準類の一覧。`[{"category": "規準", "name": "木質構造設計規準・同解説", "usage": "部材の検定"}]`。§2.1.2 に表で出ます |
| `material_tables` | 自由に書ける材料の表。`[{"title": "接合金物", "columns": ["記号", "耐力 (kN)"], "rows": [["HD-15", "15.0"]], "note": "..."}]`。§2.3 の末尾に出ます |
| `section_marks` | 断面名と図面の符号の対応。`{"F_GX1_120x330": "2G1"}`。§1.4 の断面表に「図面の符号」の列が加わります |
| `chapter_notes` | 章の見出しの下に入れる文。`[{"chapter": 12, "text": "基礎の検討は別添「基礎計算書」による。"}]`。`chapter` は 1〜15。§8・§11・§12・§13 では既定の 1 行の代わりに出ます（別添の資料名を書く欄） |
| `include_echo` | `false` で §15 エコーデータを省きます（既定 `true`） |
| `echo_comments` | `false` でエコーから `#` で始まる行を省きます（既定 `true`）。行番号は入力ファイルのままです |
| `figures.labels` | 略伏図・略軸組図の符号。`representative`（既定：同じ断面が一直線に続く区間ごとに 1 つ）、`all`（要素ごと）、`none`（符号なし） |
| `figures.elevation_frames` | 略軸組図に出す通り名の一覧（例 `["Y1", "X3"]`）。空ならすべての通り |
| `figures.hinges` | 略伏図・略軸組図に描くヒンジ（`EJNT` で回転を解放した部材の端）。`inline`（既定：同じ線の上で部材が続く節点のヒンジだけ。継手・ゲルバーのヒンジ）、`all`（すべての端）、`none`（描かない） |
| `figures.hinge_spring_max` | ピンとみなす回転ばねの上限（kNm/rad、既定 0.001）。これを超えるばねの端は半剛の記号（丸の中に点）で描く |

- ヒンジは白抜きの丸で、節点から少しその部材の側へ寄せて描きます（どちらの部材の端がピンかが分かります）。略伏図は鉛直荷重を運ぶ曲げ（部材の水平な軸まわり）の解放、略軸組図はその軸組の面内の回転の解放を描きます。支点（`CONS`）は △ です。図の上に凡例が出ます。

- フォント（計算書・壁量計算書の PDF と HTML）: 本文・表・図の文字は MS 明朝、見出し・表の見出し行・強調は MS ゴシックです。PDF は Windows のフォント（`msmincho.ttc`・`msgothic.ttc`）を読んで埋め込みます。このフォントがない環境では、同梱の BIZ UD ゴシックになります。
- 略伏図は層ごとに出ます。勾配のある梁（垂木・登り梁）は「屋根面（勾配のある梁と、その面の材）」の図にまとめます。この図には、屋根面の節点を結ぶ材をすべて描きます（層の高さにない水平な材＝母屋・軒先のトリマー・開口のヘッダーも含む）。どの層にも屋根面にも属さない水平な材は「層の高さにない梁」の図に出ます。図の範囲は、描く材の外形（軒先まで）です。
- §1.4 の断面表、§2.3 の材料表、§5 の断面性能表は、部材に使っている断面・材料だけを載せます。
- §8・§11・§13 は内容が 1〜2 行なので、次の章を同じページに続けます。
- `language` が `ja` のとき、警告の文は日本語で出ます（`stb_reports/warning_text.py`）。

### 層間変形角 (`design_checks.story_drift`)

```json
"design_checks": {
  "story_drift": { "limit": 200, "exclude_member_classes": ["steel-*"] }
}
```

| key | 内容 |
| --- | --- |
| `limit` | 判定の基準の分母（200 なら 1/200）。未入力なら判定を出さず「-」とします |
| `exclude_member_classes` | 対象から外す部材分類の名前。`*` を使えます |
| `include_member_classes` | 対象にする部材分類。指定するとそれ以外は対象外です |
| `min_height_m` | この高さに満たない区間は対象から外します（既定 0）。片流れ屋根の低い側の束のように、短い部材の変形角が最大に出てしまうときに使います |

層間変形角は、柱の階ごとの区間について、上下の節点の水平変位の差を、その節点の高さの差（実長）で割った値です。階の高さでは割りません。

- 梁や壁で分割された柱は、上下に連なる要素を 1 本とみなします（節点で枝分かれしないもの）。
- その 1 本を、床のレベル（`stories[].elevation`）にある節点で区切り、区間ごとに評価します。通し柱も、床のレベルに節点があれば階ごとに評価します。
- 床のレベルに節点がなく、途中に床のレベルがある区間（階をまたぐ部材）は対象から外し、警告に部材番号を出します。
§9.1 の表には、決定した部材の位置（通り）、上下の節点の番号と高さ、基準を示します。剛性率も同じ部材の値から求めます。

### 支点反力 (§12)

`foundation` が未設定のとき、§12 には次の表が出ます。

- 荷重ケース（組合せ）ごとの支点反力の合計 ΣRx・ΣRy・ΣRz と、鉛直合力の作用位置（X, Y）。
- 支点ごとの鉛直反力の最大・最小と、その荷重ケース。負の値（引抜き）には `*` が付きます。

## 地震用重量と質量レベル (`load_conditions.seismic`)

For Ai seismic weight aggregation (`stb loads seismic`), **Wi uses `LNME` TYPE 1 (DL) + TYPE 3 (LL(E))** on the referenced load cases. This can be overridden in `project.json` with **`load_conditions.seismic.weight_load_cases`**:

```json
"weight_load_cases": [
  { "load_case": 0, "factor": 1.0, "role": "DL", "name": "DL" },
  { "load_case": 3, "factor": 0.5, "role": "LL_E", "name": "LL(E)" }
]
```

Mass levels are defined per `project.json` **`load_conditions.seismic_masses`** when present; each entry has a **`mass_role`**:

- **`BASE_MASS`** (e.g. 1F floor supported on foundation, not on upper-structure diaphragms): included in ΣWi and αi denominator; **no DLOD** output.
- **`DIAPHRAGM_MASS`** (upper floors / roof): included in ΣWi and αi; **Fi** is written to **`application_diaphragm`** as TYPE 6 DLOD AREA.

If `seismic_masses` is omitted, legacy **`base_mass_policy`** redistribution applies. **DLOD AREA pressures use story seismic force Fi** (`Fi = Qi - Q(i+1)`; top story `Fi = Qi`), not layer shear Qi directly. Seismic force output uses **`LNME` TYPE 6 (E)** load cases; axis hints come from LABEL (`EQX` → +X, `EQY` → +Y).

### 地震力の与え方 (`method`・`note`・`design_values`)

```json
"seismic": {
  "c0": 0.2, "z": 1.0,
  "directions": [{ "name": "EQX", "axis": "x", "load_case": 4 }, { "name": "EQY", "axis": "y", "load_case": 5 }],
  "method": "direct_dat",
  "note": "重量は壁量計算と同じ値（W1 = 636 kN、W2 = 211 kN）とし、Ai は h = 6.3 m、T = 0.03h により求めた。",
  "design_values": [
    { "story": "2", "weight_kN": 211, "ai": 1.339, "shear_kN": 56.5 },
    { "story": "1", "weight_kN": 636, "shear_kN": 127.2 }
  ]
}
```

- **`method`**: `ai_distribution`（既定。ツールが Ai 分布を求め、`stb loads seismic --write-dat` で DLOD を出力する）か `direct_dat`（地震用荷重ケースの荷重を `.dat` に直接入力している）。`direct_dat` では DLOD を出力しない（`--write-dat` はエラー、GUI の保存時の同期もしない）。
- **`note`**: 地震力の根拠の文。計算書の「4.6 地震力」に載る。
- **`design_values`**: 設計に用いた階ごとの Wi・Ai・Qi（いずれも省略可）。計算書に「設計用地震力（設計者の入力値）」の表として載る。解析には使わない。

計算書の「4.6 地震力」には、`method` によらず、地震用荷重ケース（`directions`、なければ LNME TYPE 6）に実際に作用している水平荷重をレベル別に集計した表（Fi と上からの累計 ΣFi、合計 = Q1）を必ず載せる。`direct_dat` ではツールの Ai 分布は参考値の 1 行だけになり、`ai_distribution` でツールの Q1 と荷重ケースの合計が 0.5% 以上違うときは注意書きが出る。

## 木造部材の検定 (`design_checks.wood`)

`materials` を1件以上設定すると、許容応力度計算で検定します。未設定のときは従来の簡易法
（`allowable_stresses` のみ、荷重継続期間・座屈は未考慮）で検定し、帳票と警告に簡易法である旨を出します。

```json
"design_checks": {
  "wood": {
    "enabled": true,
    "load_cases": [11, 12, 13],
    "load_case_durations": [
      {"load_case": 11, "duration": "LONG_TERM"},
      {"load_case": 12, "duration": "SHORT_TERM_SNOW"},
      {"load_case": 13, "duration": "SHORT_TERM"}
    ],
    "materials": [
      {
        "name": "E120-F330",
        "compression": 25.9, "tension": 22.4, "bending": 33.0, "shear": 3.0, "bearing": 6.0,
        "bending_depth_factors": [
          {"max_depth_mm": 150, "factor": 1.08},
          {"max_depth_mm": 300, "factor": 1.0}
        ]
      }
    ],
    "conditions": [
      {
        "kind": "beam",
        "area_reduction_percent": 15, "section_modulus_reduction_percent": 15,
        "shear_area_reduction_percent": 15, "inertia_reduction_percent": 15,
        "buckling_factor_z": 0.5, "biaxial_bending": false,
        "deflection_ratio_long_term": 500, "deflection_mm_long_term": 10
      },
      {"kind": "column", "biaxial_bending": false, "check_bearing": true}
    ]
  }
}
```

- `materials[].name` は `.dat` の `MATE` 名と一致させます。基準強度の単位は N/mm² です。一致する材料がない部材は「未検定」(`WARN`) になります。
- `bending_depth_factors` は、曲げの基準強度に乗じる寸法の係数です。深さが `max_depth_mm` 以下の最初の行を使います。表を超える深さには最後の行を使います。未設定なら 1.0 です。
- `duration` は `LONG_TERM`(×1.1/3)、`LONG_TERM_SNOW`(×1.43/3)、`SHORT_TERM_SNOW`(×1.6/3)、`SHORT_TERM`(×2/3) のいずれかです。`load_case_durations`、`load_combinations[].duration` の順に探し、どちらにもない荷重ケースは長期として警告します。
- `conditions` は `kind` または `member_class` のどちらか一方を指定します。`member_class` の条件は、その部材の `kind` の条件に**上書き**されます。`member_class` の条件に書いたキーだけが変わり、書いていないキーは `kind` の条件の値のままです（例：`kind: "beam"` で低減率を決め、`member_class: "R-B1-*"` で座屈長さ係数だけ変える）。
- `member_class` には `*` を使えます（`"R-B1-*"`）。名前が完全に一致する条件があれば、そちらを使います。

| 条件 | 既定値 | 内容 |
| --- | --- | --- |
| `*_reduction_percent` | 0 | 断面積、断面係数、せん断用断面積、断面二次モーメントの低減率 |
| `buckling_factor_y` / `_z` | 1.0 | 座屈長さ lk = 係数 × 部材長。梁の弱軸の値は横補剛間隔としても使う |
| `lateral_buckling_coefficient` | 1.9 | 横座屈の有効長さ le = 係数 × 弱軸の lk |
| `biaxial_bending` | true | true: 2軸の曲げを加算。false: 軸ごとに検定して大きい方を採用 |
| `slenderness_limit` | 150 | 柱の細長比の制限値。超えると NG（0で判定しない） |
| `check_bearing`, `bearing_area_loss_mm2` | false, 0 | 柱の軸圧縮によるめり込みの検定（`materials[].bearing` が必要）。`bearing_area_loss_mm2` はほぞ穴などで欠ける面積で、めり込みを受ける面積から引く |
| `bearing_material` | "" | めり込みを受ける側の材（土台・梁）の材料名。`materials` の中の名前で、その `bearing` を使う。空なら柱の材の値 |
| `reduction_at` | `all` | `ends` にすると、断面積・断面係数の低減を材端の検定だけに使い、中央は全断面で検定する（仕口の欠損が材端だけのとき）。節点ごとの指定はできないので、欠損のある節点で要素を分け、部材分類で指定する |
| `deflection_amplification_long_term` | 1.0 | 長期のたわみに乗じる変形増大係数（クリープ）。2.0 にすると「長期のたわみ × 2 ≦ L/n」で判定する |
| `deflection_ratio_*`, `deflection_mm_*` | 0 | 梁のたわみ制限 L/n と mm。長期、長期積雪、短期積雪ごとに指定。両方指定すると、どちらかを満たせば OK |

算定式は次のとおりです。

- 軸力: 圧縮は σ/(η·fc)、引張は σ/ft。η は λ≤30 で 1.0、λ≤100 で 1.3−0.01λ、それ以上で 3000/λ²。
- 曲げ: 軸力の比に σb/fb を加算します。材端と中央で評価します。
- せん断: τ = 1.5Q/As。
- 横座屈（梁）: Cs = √(le·d/b²)、Ck = √(0.6E/fb長期)。Cs≤10 で Cb=1、Cs≤Ck で 1−(Cs/Ck)⁴/3、それ以上で 0.4E/(Cs²·fb長期)。Cs>50 は NG。
- めり込みの許容応力度は、部材と同じ荷重継続期間の係数を使います（積雪時も同じ）。
- たわみ（梁）: 既定は節点間の要素ごとの評価です（`deflection_method: "element"`）。材端と中央の曲げモーメントから部材弦に対する中央たわみを求めます（せん断変形は含みません）。片持ちの要素は先端の相対変位です。判定は「長期のたわみ × `deflection_amplification_long_term` ≦ L/n」で、`deflection_mm_*` も指定すると、どちらかを満たせば OK です。

### たわみを支点間のスパンで検定する (`deflection_method: "span"`)

梁が小梁や柱で分割されていると、要素ごとの評価ではスパンが短くなります。`"span"` を指定すると、支点から支点までを 1 本の梁として検定します。

```json
"design_checks": {
  "wood": {
    "deflection_method": "span",
    "deflection_span_groups": [["F-B1-A", "F-B1-B"]],
    "deflection_cantilever_reference": "tangent",
    "deflection_min_cantilever_mm": 500
  }
}
```

| key | 既定値 | 内容 |
| --- | --- | --- |
| `deflection_method` | `element` | `span` で支点間のスパンによる検定。`conditions[]` にも書けて、部材分類ごと（または `kind` ごと）に選べる（空なら全体の指定に従う） |
| `deflection_span_groups` | なし | まとめて 1 本の梁とみなす部材分類の組（名前に `*` を使える）。ピンの継ぎ目のある梁（ゲルバー梁）で、継ぎ目をスパンの途中の点として扱うときに使う。たわみの制限値は、要素ごとにその部材分類の条件を使い、§7.12 の表は組のはじめの分類の条件で判定する |
| `deflection_cantilever_reference` | `support` | 跳ね出しのたわみの測り方。`support`：先端と支点の変位の差。`tangent`：支点での接線から測った先端のたわみ（跳ね出し自身の曲げ。要素の曲げモーメントから積分で求め、内側のスパンのたわみ角による剛体の動きとせん断変形は含まない） |
| `deflection_min_cantilever_mm` | 0 | この長さに満たない跳ね出しは、たわみを検定しない |

- 同じ部材分類（または同じ組）で、同じ断面が一直線（1° 以内）につながる要素を 1 本にまとめます。
- 支点は、長期の最初の荷重ケースで、梁が上向きの力を受ける節点です（柱・壁・受ける側の梁。梁の最大の支点反力の 5% 未満は支点としません）。梁の端は、ほかの部材か支点（`CONS`）に取り付いていて、下向きに押されていなければ、受ける力が小さくても支点とします。何も取り付かない端と、ほかの梁が載って下向きに押される端（ゲルバー梁の受け側の先端）は、跳ね出しの先端です。下向きに引き留められている端（浮き上がりを押さえる端）も跳ね出しの先端として扱うので、実態と違うときは `deflection_span_groups` か部材分類ごとの `deflection_method` で調整してください。
- たわみは、両側の支点の変位を結ぶ直線から測ります。節点の間は、要素の曲げによるたわみを加えます。
- 跳ね出し（支点から先）のスパン L は、跳ね出し長さの 2 倍です。
- 計算書の §7.12 に、部材分類ごとの最大のスパンの表と、検定比が 1.0 を超えるスパンの表が出ます。どちらにも、位置（通り）、跳ね出しかどうか、両端の節点の番号と座標、要素の番号が出ます。各要素の検定表には、その要素が属するスパンの L とたわみが出ます。

### 鋼管の部材 (`design_checks.steel`)

断面が円形鋼管（`SECT` の TYPE 3）または角形鋼管（TYPE 4）の部材は、鋼材の許容応力度で検定します。設定がなくても、`MATE` の Fy を F として検定します。

```json
"design_checks": {
  "steel": { "materials": [ { "name": "STK400", "f": 235 } ] }
}
```

- F は `steel.materials[].f`（N/mm²）、なければ `MATE` の Fy です。どちらもない鋼管は「未検定」になります。
- ft = fb = F/1.5、fs = F/(1.5√3)。fc は細長比 λ と限界細長比 Λ = √(π²E/0.6F) から求めます（λ ≦ Λ：(1 − 0.4(λ/Λ)²)F/ν、ν = 3/2 + (2/3)(λ/Λ)²。λ > Λ：0.277F/(λ/Λ)²）。短期は 1.5 倍です。
- 検定は、圧縮で σc/fc + σb/fb ≦ 1、引張で (σt + σb)/ft ≦ 1、せん断で τ/fs ≦ 1 です。円形鋼管は My と Mz の合成で、角形鋼管は 2 軸の和です。
- 座屈長さは `design_checks.wood.conditions` の `buckling_factor_y` / `_z` を使います（部材分類ごとに指定できます）。
- 細長比（柱 200、その他 250）と幅厚比・径厚比の制限を超えると、検定表に注記が出ます。
- 未対応：H 形鋼などの開断面（横座屈の検定が必要なため）。

### 別添で検定する部材 (`attachment_checks`)

```json
"design_checks": {
  "wood": { "attachment_checks": [ { "member_class": "steel-*", "reference": "別添「鋼管柱の検討」" } ] }
}
```

指定した部材分類は、計算書では検定せず「別添」と表示します。§7.13 に部材分類・断面・参照先の一覧が出て、検定比図・未検定の一覧・総合の判定には含めません。`member_class` には `*` を使えます。

未対応: 燃えしろ、矩形と鋼管以外の断面。

## 接合金物の検定 (`design_checks.wood.joint_*`)

金物の許容応力を `joint_types` に登録し、部材の端部に `joint_assignments` で割り当てると検定します。

```json
"joint_types": [
  {"name": "TH18CB", "compression_long": 14.9, "compression_short": 27.1, "tension_long": 14.9, "tension_short": 27.1,
   "shear_long": 13.4, "shear_short": 24.3},
  {"name": "HDP20-N", "compression_long": 140.2, "compression_short": 255.0, "tension_long": 14.0, "tension_short": 25.5,
   "shear_long": 4.4, "shear_short": 8.0}
],
"joint_assignments": [
  {"member_class": "beams", "i": "TH18CB", "j": "TH18CB"},
  {"member_class": "columns", "top": "HDP20-N", "bottom": "HDP20-N"},
  {"element_ids": [12], "i": "HDP20-N"}
]
```

- 単位は kN と kN・m です。`shear_weak_*` / `moment_weak_*`（弱軸）を省略すると強軸と同じ値を使います。
- `i`/`j` は梁の端部、`top`/`bottom` は柱頭・柱脚です。後の行が前の行を上書きします。
- 積雪時の許容応力は、長期（積雪）＝長期×1.3、短期（積雪）＝短期×0.8 です。荷重ケースの区分は木造部材の検定と同じです。
- `moment_*` が 0 の金物はピン接合として扱い、曲げは検定しません。0.05 kN・m を超える曲げが生じていれば注意を出します。
- `joint_interaction` は組合せの検定方法です。`linear`（既定）は N/Na + M/Ma + Q/Qa ≤ 1.0、`none` は応力ごとの検定のみです。

耐力壁周りの柱について、層間変形角 1/150 相当の設計応力を求める検討は未対応です。解析で得られた応力で検定します。

## 床の検定

`design_checks.wood.enabled` が true のとき、半剛床のダイアフラム（`DIAP` の TYPE=1 と `DMEM`）の面内せん断を自動で検定します。

- 検定式は `QD = せん断流 × L`、`Qa = 1.96 × 床倍率 × L` です。せん断流は要素の応力を全体の X-Y 方向へ変換して求めます。
- 床倍率は `DIAP` の MAG（SRC=1/2 のとき）を使います。`DMAT` を直接指定した床（SRC=0）は次のように与えます。

```json
"floor_multipliers": [{"diaphragm": 10, "multiplier": 2.0}]
```

- 計算書は柱の通りで区切った区画ごとに、区画内で最大の検定値となる要素の値を示します。三角形要素の応力なので、開口隅などでは局所的に大きくなることがあります。
- 許容せん断力は荷重継続期間によらず同じ値です。
- 剛床（TYPE=0）は面内せん断を算出しないため、検定の対象外です。

## 基礎 (`foundation`)

べた基礎の接地圧と転倒を検討します。計算書の §12 に出力します。

```json
"foundation": {
  "type": "mat",
  "soil": {"name": "砂質土", "bearing_long": 30.0, "bearing_short": 60.0, "young": 5000.0},
  "concrete": {"name": "FC21", "fc": 21.0},
  "extra_load": 1.0,
  "first_floor_height": 400,
  "embedment_depth": 300,
  "slab_types": [
    {"name": "FS1", "thickness": 220, "d_short": 140, "d_long": 123, "rebar": "SD295",
     "short": {"end": "D13@300", "mid": "D10@300"}, "long": {"end": "D13@300", "mid": "D10@300"}}
  ],
  "panels": [{"slab": "FS1", "x": ["X1", "X2"], "y": ["Y1", "Y3"]}],
  "beam_types": [
    {"name": "FG1", "b": 150, "d": 700, "top": "1-D19", "bottom": "1-D19", "dt": 72,
     "stirrup": "1-D10@200", "main_rebar": "SD345", "stirrup_rebar": "SD295"}
  ],
  "beam_lines": [{"beam": "FG1", "frame": "Y1", "span": ["X1", "X9"]}]
}
```

- 通り名は `grids` の名前です。`grids` が空のときは計算書と同じ自動の名前（`X1, Y1, …`）を使います。
- `level` を省略すると、最も低い支点の高さを基礎レベルとします。
- 基礎自重 = 耐圧版（厚さ × 単位体積重量）＋ `extra_load` ＋ 基礎梁（幅 ×（せい − 最小の版厚）× 単位体積重量 × 長さ）です。単位は kN/m² と mm です。
- 版ごとの接地圧は、支点反力を支点に接する版へ面積比で配分した値に、基礎自重の等分布圧を加えた値です。
- 長期検定は `max(Lσ, avLσ) / Lqa`、短期検定は `Sσ / Sqa` です。荷重ケースの区分は木造検定と同じです。
- 転倒は `MT < W × g` で検定します。`MT = Σ(水平力 × 支点からの高さ) + Q1 × (α + β)` で、α は `first_floor_height`（地上1階層の地盤面からの高さ）、β は `embedment_depth`（基礎底深さ）、単位は mm です。W は長期の建物重量（基礎自重を含む）、g は基礎の圧縮側最外端から重心までの距離です。
- 塔状比が 2.5 を超え、かつ長期許容地耐力が 30 kN/m² 未満の方向は、短期接地圧を検討します。`σ0 > σb` なら `σ0 + σb`、それ以外は `αe × σ0` です。αe は地盤の引張を無視した中立軸から求めます。
- `beam_lines` があれば基礎梁の検定も行います（§12.5）。常時は柱位置をピン支持とした梁に地反力を45度分割で作用させ、水平荷重時は支点反力の増分を地盤バネ（`soil.young`、省略時 5000）で支持した格子梁に作用させます。許容曲げは複筋断面（n=15）、短期設計用せん断力は `QL + 1.5·Q` です。鉄筋は SD295 と SD345 に対応します。付着と地盤バネの浮上りは未対応で、柱の引抜きが生じると警告を出します。
- 解析モデルの基礎梁に自重を入力している場合は、反力に含まれるので `beam_lines` と二重に数えないよう注意してください。

### 設計用一次固有周期と高さ

`load_conditions.seismic` の `design_period_s`（周期の直接入力）、`height_m`（高さ）、`steel_ratio_alpha`（α）で決まります。未入力のときは T = (0.02 + 0.01α)h で、h は階高の合計です。α は、`building.structure` が木造・鉄骨造（`wood`、`steel`、`木造…`、`鉄骨造` など。`鉄骨鉄筋コンクリート造` は除く）なら 1（T = 0.03h）、それ以外は 0 です。混構造などは `steel_ratio_alpha` に木造・鉄骨造の階の高さの比を入力します（入力した値が優先）。地震力の計算では固有値解析の結果を使いません（固有周期そのものは `stb modal` または GUI の「固有値…」で求められます。[input_format.md](input_format.md#eigenvalue-analysis-stb-modal) を参照）。計算書の §4.6 に、T の式と h・α の出どころを 1 行で示します。木造・鉄骨造で α に 1 未満の値を入力したときは、注記が出ます。§1.1 には、入力した高さ（`height_m`、なければ壁量計算の `building_height_m`）と、モデルの節点の高さの範囲を分けて示します。

## Python API

```python
from stb_project import load_project_for_dat

project = load_project_for_dat("data/input01.dat")
if project is not None:
    print(project.building.name)
```

`load_project_for_dat()` returns `None` when the sidecar file is missing unless
`required=True` is passed. This keeps existing `.dat` workflows unchanged.


### 解析結果をスクリプトで使う

```python
from stb_engine import run_from_file
from stb_engine.results import member_end_forces_global, support_reaction, membrane_shear_flow, shell_resultants

mdl, _text = run_from_file("model.dat")                  # 不安定なモデルは StbSolveError
mdl, _text = run_from_file("model.dat", stability="warn")  # 安定の確認を警告にして続行
```

- `stability="warn"` は、剛性が極端に小さいモードがあっても止めず、文を `mdl.input_warnings` に入れます（軸剛性をほぼ 0 にした検討用のモデルなど）。剛性行列が特異なときは、この指定でも止まります。`classes.solve.Solve(mdl, "warn")` も同じです。
- `import classes.solve` は `stb_engine` より先に書いても動きます。
- 荷重ケースの添字は `list(mdl.lcs).index(荷重ケース番号)` です。下の「添字」はこの値です。
- `e.forces[行, 添字]` は断面力です（N, N·m）。行 0〜5 が i 端の N, Qy, Qz, Mx, My, Mz、行 6〜11 が j 端、行 12・13 が中央の My, Mz。部材に沿って 1 つの符号の約束なので、荷重のない部材では i 端と j 端が同じ符号・同じ値になります（軸力は引張が正）。
- 節点が部材の端に与える力がほしいときは `member_end_forces_global(e)`（全体座標）か `member_end_forces_local(e)`（部材座標）を使います。行は i 端の Fx, Fy, Fz, Mx, My, Mz、続いて j 端です。鉛直荷重を受ける梁なら、支える節点の Fz が正になります。
- 支点反力は `n.reacts[添字, 成分]`（N, N·m。成分 0〜5 が Rx, Ry, Rz, Mx, My, Mz）、または `support_reaction(n, 添字)`。
- 水平構面の膜要素のせん断は `m.dmems[i].mforces[2, 添字]`（N/m）、または `membrane_shear_flow(m.dmems[i], 添字)`。
- シェル要素（`SHEL`）の断面力は `mdl.shells[i].forces[行, 添字]`、または `shell_resultants(mdl.shells[i], 添字)`。要素中心での値で、行 0〜7 が Nx, Ny, Nxy（N/m）、Mx, My, Mxy（N·m/m）、Qx, Qy（N/m）。要素の局所座標で、モーメントは上面（+z）引張が正です。応力は `classes/shell.py` の `face_stresses()`、`layer_stresses()` で求めます。
