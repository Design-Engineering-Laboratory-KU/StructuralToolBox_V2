# Structural Toolbox プロジェクト見取り図

この文書は、プロジェクト全体の構成を見失わないための参照メモです。  
確認申請用・学校演習用の機能を追加するときは、まずこの見取り図に立ち返って、どの層に置くべきかを確認します。

## 全体像

```mermaid
flowchart TD
  dat[".dat 入力"] --> classes["classes/: 解析コア"]
  classes --> engine["stb_engine/: 公開API"]
  engine --> cli["stb_cli/: コマンド"]
  engine --> gui["stb_gui/: ブラウザGUI"]
  engine --> gh["grasshopper/: Grasshopper プラグイン"]
  project["stb_project/: project.json"] --> loads["stb_loads/: 荷重拾い"]
  project --> checks["stb_checks/: 検定"]
  loads --> dat
  engine --> checks
  checks --> reports["stb_reports/: 計算書"]
  project --> reports
  engine --> reports
  reports --> cli
  reports --> gui
  installer["installer/: インストーラのビルド"] -.-> cli
  installer -.-> gui
```

| 場所 | 役割 | 版 |
| --- | --- | --- |
| `classes/` | 解析エンジン本体。節点、部材、材料、荷重、剛性行列、求解、固有値解析、結果出力 | Simple / Full |
| `stb_engine/` | `classes/` を包む薄い公開API。CLI・GUI・Grasshopper・Python API はここを通る | Simple / Full |
| `stb_cli/` | `stb` コマンド | Simple / Full（`full_commands.py` は Full のみ） |
| `stb_gui/` | FastAPI + ブラウザGUI。モデル表示・編集、Solve、結果表示、固有値 | Simple / Full（計算書などの画面は Full のみ） |
| `stb_project/` | `model.project.json` 用。建物情報、通り、層、部材分類、荷重条件、検定・帳票の設定 | Simple / Full |
| `stb_loads/` | 地震力（Ai 分布）、風荷重、重量集計、荷重組合せ。`.dat` へ荷重を書き出す | Simple / Full |
| `stb_checks/` | 木造・鋼管・接合・床・基礎の検定、壁量計算 | Full |
| `stb_reports/` | 構造計算書と壁量計算書（Markdown / HTML / PDF） | Full |
| `stb_practice/` | 演習用のサマリー、層間変形角・剛性率などの指標 | Full |
| `grasshopper/` | Grasshopper プラグイン `StbGrasshopper.gha`（C#）とサンプル | Simple / Full |
| `installer/` | Windows（ZIP / Setup.exe）と Mac インストーラのビルド専用 | — |
| `tests/` | 回帰テスト | — |
| `data/`, `examples/` | サンプル `.dat` / `.project.json` | — |
| `docs/` | 入力形式、セットアップ、インストール手順、インストーラ作成手順 | — |

Simple 版と Full 版の差は `installer/editions.py` の 1 か所で決めます。

確認申請用の帳票範囲は、[`report_gap_map.md`](report_gap_map.md) で ASTIM計算書PDFとの差分、木造平屋MVP対応、対象外項目を固定しています。

## 解析の流れ

```mermaid
flowchart LR
  input[".dat"] --> read["classes/io.py: ReadLines"]
  read --> model["classes/mdl.py: Mdl"]
  model --> solve["classes/solve.py: Solve"]
  solve --> result["変位・反力・部材応力"]
  result --> output["classes/io.py: RegisterResultData"]
  output --> out[".out / GUI Results"]
  model --> modal["classes/modal.py: 固有値解析"]
  modal --> eig[".eig / GUI 固有値"]
```

実際の構造解析は `classes/` にあります。  
`stb_engine/`, `stb_cli/`, `stb_gui/` は、それを使いやすくする外側の層です。

## 主要 Python ファイル

### `classes/`

| ファイル | 役割 |
| --- | --- |
| `io.py` | `.dat` を読む `ReadLines()`、結果テキストを作る `RegisterResultData()` |
| `mdl.py` | モデル全体 `Mdl`。節点、部材、荷重、拘束、ダイアフラム等を保持 |
| `solve.py` | 剛性行列・荷重ベクトルを組み、連立方程式を解く |
| `modal.py` | 固有値解析（固有周期、振動数、モード形） |
| `dynamic.py`, `wave.py` | 時刻歴応答解析（Newmark-β 法）、地震波 `.acc` の読み込み |
| `pushover.py`, `nlspring.py`, `nlsystem.py` | 荷重増分解析（静的弾塑性、P-Δ）、非線形ばねの骨格曲線・履歴則（スリップ、バイリニア、武田型）、増分解析と時刻歴で共用するばねの組み込み |
| `nldynamic.py` | 弾塑性の時刻歴応答解析（Newmark-β 法の各ステップで Newton 反復） |
| `nd.py` | 節点 |
| `shell.py` | シェル要素（四角形・三角形、膜＋板曲げ）、板断面（等方・直交異方・積層）、面荷重。理論は [`shell_element_theory.md`](shell_element_theory.md) |
| `elm.py` | 梁・柱などの1D部材（要素剛性は [`element_stiffness_matrix.md`](element_stiffness_matrix.md)） |
| `mat.py` | 材料 |
| `sec.py` | 断面 |
| `cons.py` | 支点・拘束条件 |
| `ld.py` | 点荷重、部材荷重、面荷重、自重、荷重組合せ |
| `load_case_types.py` | `LNME` の荷重ケース種別コード |
| `ejnt.py` | 部材端部バネ・リリース |
| `diaphragm.py` | ダイアフラム、膜要素、MPC接続 |
| `wood_wall.py` | 木造耐力壁 `WWLL`（壁倍率からの置換） |
| `dat_format.py` | `.dat` の見出しコメントと行の整形 |
| `axis.py`, `plt.py` | 描画・プロット用メタ情報 |
| `common.py` | 幾何・ベクトル・共通定数 |

### `stb_engine/`

| ファイル | 役割 |
| --- | --- |
| `run.py` | `parse_input`, `solve_model`, `format_results`, `run_from_file`, `modal_model`, `dynamic_model`, `pushover_model` |
| `results.py` | 解いた結果の読み出し（部材端力、支点反力、膜要素のせん断） |
| `errors.py` | パースエラー・解析エラー用の例外 |
| `runtime.py` | 動いている Python が同梱のものかの判定（`stb doctor`） |
| `version.py` | `VERSION` ファイルからバージョンを読む |
| `__init__.py` | 外部公開APIのまとめ |

`stb_engine/` は「外部から安全に呼ぶ入口」です。薄く保ちます。

### `stb_cli/`

| ファイル | 役割 |
| --- | --- |
| `main.py` | `stb solve`, `modal`, `validate`, `gui`, `doctor`, `version` |
| `full_commands.py` | Full 版のみ: `stb report`, `wallcalc`, `loads seismic` / `wind` / `combinations` |
| `__main__.py` | `python -m stb_cli` 用 |

### `stb_gui/`

| ファイル | 役割 |
| --- | --- |
| `server.py` | FastAPIサーバー、ブラウザ起動、API定義 |
| `full_routes.py` | Full 版のみの API |
| `model_json.py` | `Mdl` をブラウザ表示用 JSON に変換 |
| `model_session.py` | 読み込んだモデルと project のキャッシュ |
| `dat_edit.py` | `.dat` の行単位の編集 |
| `modal_view.py` | 固有値解析の画面 |
| `project_view.py`, `project_edit.py`, `loads_view.py`, `practice_view.py`, `wall_quantity_view.py`, `report_view.py` | Full 版のみの画面（物件情報、荷重、検定、壁量計算、計算書） |
| `static/index.html`, `static/viewer.js`, `static/style.css` | GUI 本体。Three.js による3D表示・操作 |
| `static/i18n.js` | 画面の言語切替（英語 → 日本語） |
| `__main__.py` | `python -m stb_gui` 用 |

GUI は「見せる・編集する層」で、解析は `stb_engine` 経由です。

### `stb_project/`

| ファイル | 役割 |
| --- | --- |
| `schema.py` | `model.project.json` のスキーマ |
| `wall_quantity_settings.py`, `foundation_settings.py` | 壁量計算・基礎の設定 |
| `floor_loads.py`, `load_combinations.py`, `load_names.py` | 床荷重、荷重組合せ、荷重名 |
| `column_fc_table.py` | 柱の圧縮の基準強度 Fc の表 |

`.dat` は変えずに、建物としての意味付けを足す層です。形式は [`project_format.md`](project_format.md)。

### `stb_loads/`, `stb_checks/`, `stb_reports/`, `stb_practice/`

| 場所 | 主なファイル |
| --- | --- |
| `stb_loads/` | `seismic.py`, `mass_level.py`, `applied_seismic.py`（地震）、`wind*.py`（風）、`weight.py`, `story.py`（重量・層）、`apply.py`（`.dat` への書き出し） |
| `stb_checks/` | `wood.py`, `wood_standard.py`, `beam_spans.py`（木造部材）、`steel_standard.py`（鋼管）、`wood_joints.py`, `wood_floors.py`（接合・床）、`foundation.py`, `foundation_beams.py`（基礎）、`wall_quantity.py`, `wall_balance.py`, `n_value.py`, `column_size.py`（壁量計算） |
| `stb_reports/` | `runner.py`（CLI と GUI 共通の入口）、`draft.py`（Markdown / HTML）、`calc_book/`, `pdf.py`（計算書 PDF）、`wall_quantity_*.py`（壁量計算書）、`warning_text.py`（警告の日本語文） |
| `stb_practice/` | `summary.py`, `structural_indices.py` |

## 開発時の考え方

| やりたいこと | 触る場所 |
| --- | --- |
| 解析式・剛性・荷重処理を直す | `classes/` |
| `.dat` の入力形式を増やす | `classes/io.py`, `docs/input_format.md`, `tests/` |
| CLIコマンドを増やす | `stb_cli/main.py`（Full 専用は `full_commands.py`） |
| GUI表示を直す | `stb_gui/model_json.py`, `stb_gui/static/viewer.js` |
| 計算書PDFとの差分やMVP範囲を確認する | `docs/report_gap_map.md` |
| 確認申請用の物件情報・通り・層を扱う | `stb_project/` |
| 地震力・風荷重・重量の拾い方を直す | `stb_loads/` |
| 断面検定・壁量計算を直す | `stb_checks/` |
| 計算書・壁量計算書の出力を直す | `stb_reports/` |
| Grasshopper コンポーネントを直す | `grasshopper/gha/`（`grasshopper/gha/README.md`） |
| インストーラを直す | `installer/`, `.bat`, `docs/インストール.md`, `docs/インストーラ作成.md` |

## 保守上の注意

- `classes/` は解析コアなので、実務帳票や教育UIのロジックを入れない。
- `classes/` の import は歴史的にフラット import 前提なので、通常パッケージ化すると影響が大きい。
- 確認申請用の「通り・層・偏心率・帳票・検定」は、解析コアではなく外側の `stb_project`, `stb_loads`, `stb_checks`, `stb_reports` に置く。
- 学校演習用の機能も、解析コアを直接分岐させず、教育向けの薄いレイヤーとして作る。
- Full 版だけの機能を足したら `installer/editions.py` に登録する。Simple 版に残るコードから Full 専用のコードを import しない（Simple 版のビルドが止まる）。
- バージョン番号はリポジトリ直下の `VERSION` だけに書く。
- インストーラは `installer/` と `.bat` が担当するが、アプリ本体のロジックは `stb_cli/` と `stb_gui/` に置く。

## まとめ

このリポジトリは、**レガシーFEMコア（`classes/`）を `stb_engine` で包み、CLI・ブラウザGUI・Grasshopper から同じ解析を呼ぶ**構成です。  
入力・出力は一貫して `.dat` / `.out` が中心で、建物としての情報は `model.project.json` が補います。

確認申請用・教育用の機能は、`classes/` を肥大化させず、外側のレイヤー（`stb_project` → `stb_loads` / `stb_checks` → `stb_reports`）に置きます。
