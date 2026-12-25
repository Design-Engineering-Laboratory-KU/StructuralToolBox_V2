---
name: stb-grasshopper
description: Structural Toolbox の Grasshopper 連携。StbGrasshopper.gha（C#、Rhino 8、net7.0）のコンポーネント、リボンのグループ、アイコン、ビルド、Python の探し方、.ghx サンプルの生成（tools/gh_samples）、stb_out_parser.py。Grasshopper コンポーネントを追加・変更するとき、.gha をビルドするとき、サンプル .ghx を作り直すとき、Grasshopper から解析が動かない原因を調べるときに使う。
---

# Grasshopper 連携

正本:
- `grasshopper/gha/README.md` — コンポーネントの入出力、ビルド、実行時の Python の探し方（**主にここ**）
- `grasshopper/samples/README.md` — サンプル `.ghx` と書き出しスクリプト

## 仕組み

- コンポーネントは Rhino の中で Python を動かさない。`.venv` の Python で `python -m stb_cli solve` を外部実行し、`.out` を読む。
- `STb Analyze`（`STb Model` から）と `STb Analyze from file`（`.dat` から）が同じソルバを呼ぶ。
- `Python Exe` と `Repo Root` は空のままにする。探す順は `Repo Root` → `.gha` の隣の `StbGrasshopper.location.txt` → `%LOCALAPPDATA%\StructuralToolbox` → `~/Library/Application Support/StructuralToolbox` → `.gha` より上のフォルダ。**PATH の Python は使わず、見つからなければエラー**（解析ライブラリが無いため）。使われた Python は `Summary` に出る。
- リボンは `STB` タブ。グループは `StbCategories.cs` の番号付き（`00.Param` 〜 `08.Post`, `99.Info`）。

## ビルド

```bash
dotnet build grasshopper/gha/StbGrasshopper.csproj -c Release     # → bin/Release/StbGrasshopper.gha
```

- 参照は NuGet の `RhinoCommon` / `Grasshopper` 8.32.26160.13001（Rhino 8 SR32）。Rhino が無くてもビルドできる。`RhinoSdkVersion` を、対応する最も古い SR より上げない。
- Windows ではビルド後に `%APPDATA%\Grasshopper\Libraries` へ自動コピーされる。**Rhino を終了してから**ビルドする。
- Mac の配置先: `~/Library/Application Support/McNeel/Rhinoceros/8.0/Plug-ins/Grasshopper (b45a29b1-4343-4035-989e-044e8580d9cf)/Libraries/`
- `bin/`, `obj/` は Git 対象外。インストーラは毎回ビルドし直して `.gha` 1 ファイルだけを同梱する → `stb-installer`。

## コンポーネントを追加・変更するとき

1. `grasshopper/gha/*.cs` を直す。新規ならグループを `StbCategories.cs` から選ぶ。コンポーネントの GUID は一度決めたら変えない（既存の `.gh` が開けなくなる）。
2. 入出力の数や順序を変えたら、サンプルを書き出すスクリプトも直して書き直す。スクリプトは GUID と入出力の順序を直接書いている。

   ```bash
   python tools/gh_samples/build_analyze_file_ghx.py     # → grasshopper/samples/stb_analyze_rhino8.ghx
   ```

   `building_grid_frame.ghx` は書き出し後に Grasshopper で手を入れてある。`build_grid_frame_ghx.py` を再実行すると**その編集が消える**ので、必要なときだけ実行する。
3. アイコンは `tools/icons/build_gh_icons.py` → `Resources/Icons`。`Resources/Icons-original` は手描きの元絵で、変更しない。
4. `grasshopper/gha/README.md` の Components とリボンの表を直す。
5. テスト: `tests/test_grasshopper_integration.py`, `tests/test_gh_samples.py`。
6. 書き出した `.ghx` は、配布前に一度 Grasshopper で開いて確かめる（XML として正しくても、コンポーネントに結び付かないことがある）。これは自動では確認できないので、利用者に頼む。

## `.dat` との対応（形式を変えたら両方直す）

- 書く側 `STB Assemble Model`: `EJNT` / `PLOD` / `ELOD` / `EPLD` / `ALOD` / `GLOD` / `LCMB`。ID は自動採番、重なった節点は統合。
- シェル: `STb Shell`（メッシュ 1 面 = `SHEL` 1 要素、等方の `PSEC` だけ）→ `STB Assemble Model` の最後の入力 `STb Shell`。`STb Shell Load` は `SLOD`。結果は `STb Shell Results`（`.out` の `SFRC` / `SSTR` と `.dat` の `NODE` / `SHEL` を読む）。コードは `StbShellTypes.cs`, `StbShellComponents.cs`。`PMAT` / `PLAY`（CLT）は Grasshopper からは作れず、`.dat` に直接書く。
- 読む側 `STb Assembly from file`: `MATE` / `SECT` / `NODE` / `ELEM` / `EJNT` / `CONS` / `PLOD` / `ELOD` / `EPLD` / `ALOD` / `GLOD` / `LCMB`。その他（`LNME`, `DIAP` など）は remark に出すだけだが、解析は元のファイルで行うので欠落しない。
- 結果: `NDSP`, `REAC`, `EFRC`, `EWLD`, `SPRP`, `SFRC`, `SSTR`。断面力図と応力は `.out` に `EWLD` があるとき、部分荷重・点荷重でも正確。
- Python 側のパーサは `grasshopper/stb_out_parser.py`、スクリプト版は `grasshopper/stb_analyze_script.py`。

形式そのものは `stb-dat-format`。

## 取り違えやすい点

- 荷重ケース: Analyze の `Load Case = -1`（既定）は全ケースを保持。結果コンポーネントの負の値は「全ケース」。
- `STB Area Tributary` の線荷重を、元の面荷重と一緒に `STB Assemble Model` へ入れない（二重になる）。
- `STb Load Combination` の組合せ LC 自体に荷重を載せない。組み合わせる LC には荷重が要る。
- `STb Area Load from Mesh` は境界部材が 5 本以上のパネルを飛ばす（`ALOD` は 4 本まで。警告が出る）。
- サンプル `.ghx` に PC 固有の絶対パスを入れない。パスはパネルで編集できる値にする。
