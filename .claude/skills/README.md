# Structural Toolbox のスキル一覧

リポジトリ内の md を、作業の種類ごとに引けるようにまとめたものです。
各スキルは要点と注意点だけを持ち、詳細は元の md を読みに行きます（内容の正本は元の md です）。

| スキル | 使う場面 | 元の md |
| --- | --- | --- |
| `stb-overview` | どの層に何を置くかを決める | `docs/project_overview.md` |
| `stb-dev-setup` | venv 作成、CLI / GUI の実行、テスト | `README.md`, `docs/setup_venv.md`, `examples/README.md` |
| `stb-dat-format` | `.dat` / `.out` / `.eig` を書く・読む・拡張する | `docs/input_format.md` |
| `stb-project-report` | `project.json`、計算書、壁量計算書、検定 | `docs/project_format.md`, `docs/report_gap_map.md` |
| `stb-fem-core` | 要素剛性・端部バネなど解析コアの理論 | `docs/element_stiffness_matrix.md` |
| `stb-installer` | Windows / Mac インストーラのビルドと不具合調査 | `docs/インストーラ作成.md`, `docs/インストール.md` |
| `stb-grasshopper` | `.gha` コンポーネントと `.ghx` サンプル | `grasshopper/gha/README.md`, `grasshopper/samples/README.md` |

## スキルにしていない md

| ファイル | 理由 |
| --- | --- |
| `stb_gui/static/vendor/three/README.md` | 同梱ライブラリの説明 |
| `tests/_tmp_out/*.md` | テストの出力 |
| `installer/dist/_build/**` | ビルド時にコピーされた md |

## 更新するとき

元の md を直したら、該当スキルの「要点」と「注意」に影響がないかだけ確認します。
スキルへ md の本文を写さないでください（二重管理になります）。
