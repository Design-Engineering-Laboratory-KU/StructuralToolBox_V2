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
  calculation route, and designer information.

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

`summary.overall_status` combines the 壁量, 四分割法, N値 and 柱の小径 results.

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
- `conditions` は `kind` または `member_class` のどちらか一方を指定します。`member_class` の指定が `kind` より優先します。

| 条件 | 既定値 | 内容 |
| --- | --- | --- |
| `*_reduction_percent` | 0 | 断面積、断面係数、せん断用断面積、断面二次モーメントの低減率 |
| `buckling_factor_y` / `_z` | 1.0 | 座屈長さ lk = 係数 × 部材長。梁の弱軸の値は横補剛間隔としても使う |
| `lateral_buckling_coefficient` | 1.9 | 横座屈の有効長さ le = 係数 × 弱軸の lk |
| `biaxial_bending` | true | true: 2軸の曲げを加算。false: 軸ごとに検定して大きい方を採用 |
| `slenderness_limit` | 150 | 柱の細長比の制限値。超えると NG（0で判定しない） |
| `check_bearing`, `bearing_area_loss_mm2` | false, 0 | 柱の軸圧縮によるめり込みの検定（`materials[].bearing` が必要） |
| `deflection_ratio_*`, `deflection_mm_*` | 0 | 梁のたわみ制限 L/n と mm。長期、長期積雪、短期積雪ごとに指定。両方指定すると、どちらかを満たせば OK |

算定式は次のとおりです。

- 軸力: 圧縮は σ/(η·fc)、引張は σ/ft。η は λ≤30 で 1.0、λ≤100 で 1.3−0.01λ、それ以上で 3000/λ²。
- 曲げ: 軸力の比に σb/fb を加算します。材端と中央で評価します。
- せん断: τ = 1.5Q/As。
- 横座屈（梁）: Cs = √(le·d/b²)、Ck = √(0.6E/fb長期)。Cs≤10 で Cb=1、Cs≤Ck で 1−(Cs/Ck)⁴/3、それ以上で 0.4E/(Cs²·fb長期)。Cs>50 は NG。
- たわみ（梁）: 材端と中央の曲げモーメントから部材弦に対する中央たわみを求めます（せん断変形は含みません）。片持ちは先端の相対変位です。

未対応: 燃えしろ、矩形以外の断面。たわみは節点間の部材ごとの評価で、クリープは制限値（例: 1/500）で考慮します。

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

## Python API

```python
from stb_project import load_project_for_dat

project = load_project_for_dat("data/input01.dat")
if project is not None:
    print(project.building.name)
```

`load_project_for_dat()` returns `None` when the sidecar file is missing unless
`required=True` is passed. This keeps existing `.dat` workflows unchanged.

