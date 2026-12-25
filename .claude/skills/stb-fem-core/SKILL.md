---
name: stb-fem-core
description: Structural Toolbox の解析コア（classes/elm.py, mdl.py, solve.py）の理論。梁要素の 12 自由度、Timoshenko 梁のせん断変形、端部回転バネ（EJNT、半剛接合の λ）、固定端力の縮約、剛域、局所→全体の座標変換。要素剛性マトリックスや部材力の計算を読む・直す・検証するとき、EJNT の効き方を説明するときに使う。
---

# 解析コアの理論（要素剛性）

正本: `docs/element_stiffness_matrix.md`（式はここを読む）
理論マニュアル（式の全体、縮約、座標変換、数値例）: `docs/stiffness_matrix_theory.md` / `.pdf`（`docs/build_modal_theory_pdf.py` で作る）
数式を表示して読むとき: `python3 docs/build_stiffness_doc_html.py` → `docs/element_stiffness_matrix.html`（Git 対象外）

## どの関数が使われているか

`Mdl.CalcElemMatrices()`（`classes/mdl.py`）が要素ごとに `ek = ElmStiffMX()`、`tm = ElmTransMX()`、`ekG = tm.T @ ek @ tm` を作る。

| 関数（`classes/elm.py`） | 内容 | 状態 |
| --- | --- | --- |
| `ElmStiffMX()` | せん断変形 + 端部回転バネ | **使用中** |
| `SS0_ElmStiffMX()` | Bernoulli-Euler 梁 | 未使用（検証用） |
| `SS_ElmStiffMX()` | 柔性行列経由。端部バネ + 剛域 | 未使用 |

`SS0_` / `SS_` を直しても解析結果は変わらない。剛域は標準の解析には入っていない。

## 要点

- 自由度は 1 要素 12（両端 × 並進 3 + 回転 3）。並びは `ux, uy, uz, θx, θy, θz` を i 端、j 端の順。x が部材軸。
- 剛性は「軸」「z 軸まわり曲げ」「y 軸まわり曲げ」「ねじり」の 4 ブロック。軸とねじりは弾性のみ。
- 端部バネは λ = R/(EI) で表す。λ = 1 が剛、λ = 0 がピン。
- `EJNT` との対応（`classes/mdl.py` の `_joint_fixity_R`）:

  | 入力 | R | 意味 |
  | --- | --- | --- |
  | なし・空欄 | EI | 剛接合 |
  | `0` | 0 | ピン |
  | 正の値 r | EI·γ/(γ+6)、γ = rL/(EI) | 半剛（r → ∞ で剛に近づく） |
  | 負 | — | エラー |

  `EJNT` の値は `io.py` で kNm/rad → N·m/rad（×10³）に換算される。
- 部材荷重（`ELOD` / `ALOD` / `GLOD`）の等価節点力は、両端剛の公式で求めてから `classes/solve.py` の `_release_fixed_end_forces` で端部バネを通して縮約する。部材力にも同じ値を使う。
- 座標変換 `ElmTransMX()` は方向余弦と `BETA` から作る。部材が Z 軸に平行なときは別の分岐。

## 直すときの確認

- 極限で確かめる: バネなしで Bernoulli-Euler（せん断なし）に一致、λ = 0 でピン、一端ピンの等分布荷重で 5wL/8・3wL/8・wL²/8。
- 回帰: `tests/test_golden_results.py`（`tests/golden/*.npz`）、`tests/test_ejnt_release.py`、`tests/test_elod_partial.py`、`tests/test_epld.py`、`tests/test_engine.py`。
- 帳票や検定のための分岐をここに入れない → `stb-overview`。
- シェル要素（`SHEL`）は別ファイル `classes/shell.py`（四角形：非適合モードの膜 + MITC4、三角形：定ひずみ膜 + MITC3、ドリリングはペナルティ、積層断面の A・B・D・S）。式と検証値は `docs/shell_element_theory.md`、テストは `tests/test_shell.py`。要素の定数（`DRILL_FACTOR`, `TRI_SHEAR_ALPHA`）を変えたら、マニュアル 8 章の表を取り直す。
- 式や既定値を変えたら `docs/element_stiffness_matrix.md` も直す。
