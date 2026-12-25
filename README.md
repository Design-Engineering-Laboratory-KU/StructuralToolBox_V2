# Structural Toolbox

3D linear static analysis and eigenvalue (natural frequency) analysis for frame structures. Use the **CLI** (`stb solve`) and **browser application** (`stb gui`); the headless engine (`stb_engine`) is the shared solver core.

## Virtual environment (each PC)

Do **not** commit or share `.venv` via Git. Create one local venv per machine (Linux / Windows each use `.venv` in the project folder, or a path outside Dropbox).

```bash
cd /path/to/stb_0_1
python3 -m venv .venv
.venv/bin/pip install -U pip
.venv/bin/pip install -e ".[gui]"
```

Multi-machine / Dropbox notes: [docs/setup_venv.md](docs/setup_venv.md).

### Installers (Windows 11 / macOS)

For classroom/home use without Git: build a Windows Setup.exe ([installer/build_windows_installer.ps1](installer/build_windows_installer.ps1), bundles **Windows embeddable Python**) or a Mac installer ([installer/build_mac.ps1](installer/build_mac.ps1)). Users do not install Python themselves. Guide: [docs/インストール.md](docs/インストール.md). Building the installers: [docs/インストーラ作成.md](docs/インストーラ作成.md).

## Command-line interface (Phase 1)

Install the `stb` command (once per virtual environment):

```bash
cd /path/to/stb_0_1
.venv/bin/pip install -e .
```

Use the `stb` inside the project virtual environment (recommended):

```bash
.venv/bin/stb solve examples/cantilever.dat -o examples/cantilever.out -q -v
```

Or activate the venv first: `source .venv/bin/activate`, then run `stb ...`.

### Troubleshooting: `ModuleNotFoundError` (e.g. shapely)

If `which stb` shows `~/.local/bin/stb`, you may be running a **user install** with system Python (`/usr/bin/python3`), not the project `.venv`. That Python often lacks solver dependencies.

Fix (pick one):

```bash
# A) Recommended: install into project .venv and call it explicitly
cd /path/to/stb_0_1
.venv/bin/pip install -e .
.venv/bin/stb solve examples/cantilever.dat -o examples/cantilever.out -q -v

# B) Remove the conflicting user entry, then use .venv only
python3 -m pip uninstall structural-toolbox
hash -r
```

Check which Python runs `stb`: `head -1 "$(which stb)"` should point to `.venv/bin/python`, not `/usr/bin/python3`.

### Commands

```bash
# Smallest sample (see examples/README.md)
.venv/bin/stb solve examples/cantilever.dat -o examples/cantilever.out -q -v

# Run analysis; write results to a file
stb solve data/input01.dat -o tests/_tmp_out/input01.out

# Same without installing (from project root)
.venv/bin/python -m stb_cli solve data/input01.dat -o tests/_tmp_out/input01.out

# Eigenvalue analysis: natural periods, frequencies and mode shapes
stb modal data/building_4f_x4y2.dat -o tests/_tmp_out/building_4f.eig -n 6
stb dynamic data/building_4f_x4y2.dat --wave x=data/sample_wave.acc --damping 0.05 -o tests/_tmp_out/building_4f.dyn

# Pushover analysis: load increments with plastic hinges, nonlinear braces and walls
stb pushover data/sample_pushover.dat -o tests/_tmp_out/sample_pushover.psh
# nonlinear time history: the same command, when the model has nonlinear springs (SKEL, NLEJ, NLAX, NLWW)
stb dynamic data/sample_pushover.dat -o tests/_tmp_out/sample_pushover.dyn

# Shell elements (slabs, walls, plates, CLT panels): the same solve command
stb solve data/sample_shell.dat -o tests/_tmp_out/sample_shell.out
stb solve data/sample_clt.dat -o tests/_tmp_out/sample_clt.out

# Parse input only (no solve)
stb validate data/input01.dat -v

# Wood wall-quantity report (壁量計算書, 2025 standard; project.json wall_quantity)
stb wallcalc data/sample_wall_quantity_2f.project.json -o tests/_tmp_out/wall_quantity.html -v

# Version
stb version

# Browser application
.venv/bin/pip install -e ".[gui]"
.venv/bin/stb gui
# or: .venv/bin/python -m stb_gui
```

### Structural Toolbox GUI

**Three.js** frame modeler and viewer in the browser. Lists models under `data/` and `examples/`. The last opened model is remembered in the browser (`localStorage`).

```bash
.venv/bin/pip install -e ".[gui]"
.venv/bin/stb gui --port 8765
```

Open http://127.0.0.1:8765/ — drag to orbit, scroll to zoom. Main bar: model, **Solve**, **Results** (forces, LC, deformation), **Options** (load arrow / label sizes; settings persist).

**Response…** (応答…) runs the time-history response analysis (`stb dynamic`) on the open model: give the ground motion file (`.acc`) per direction, the damping and the time step in a pane over the view, and it shows the maximum base shear, the history chart of a node, the base shear and the ground acceleration, and plays the deformed shape in the main view in real time (or slower or faster). The member-force diagram (N, Qy, Qz, My, Mz) can be drawn on the model as the envelope over time or at the current time, with the static forces of chosen load cases added, and the shear of the rated walls (`WWLL`) is listed. Settings written in the model file (`WAVE`, `DAMP`, `DYNA`, `DOUT`, `DSTA`) are filled in; see [docs/input_format.md](docs/input_format.md#time-history-analysis-stb-dynamic).

When the model has nonlinear springs (`SKEL` with `NLEJ`, `NLAX`, `NLWW`), **Response…** runs the nonlinear (elasto-plastic) time-history analysis: the static load cases are put on first, the springs follow their hysteresis rule (slip, bilinear, Takeda type), and the pane adds the options (keep elastic, P-Δ, tangent-stiffness damping), the table of the springs (ductility, time of yielding, largest force and deformation, cumulative and residual deformation) and their hysteresis loops in the chart, while the main view marks the yielded springs as the motion plays.

**Pushover…** (増分…) runs the static elasto-plastic analysis by load increments (`stb pushover`) on the open model: choose the load cases put on first and the ones to increase, load or displacement control, the target, the number of steps and the P-Δ effect in a pane over the view. It shows the load factor – displacement curve (and storey shear – drift per level) with the steps at which springs yield, the table of the springs at the chosen step (force, deformation, ductility) and the yielding order, while the main view shows the deformed shape of the step, the yielded springs as dots coloured by the break point reached, and optionally the member-force diagram. It needs the nonlinear springs in the model file (`SKEL` with `NLEJ`, `NLAX` or `NLWW`); `data/sample_pushover.dat` is a small example. See [docs/input_format.md](docs/input_format.md#pushover-analysis-stb-pushover).

**Shell elements** (`SHEL`: slabs, walls, plates, CLT panels) are drawn as faces. In the Results panel, **Shell result** colours them by a stress resultant (NX … QY) or a face stress (SX, SY, TXY, S1, S2, von Mises, top or bottom) of the chosen load case, with a legend; **Shell local axes** shows the x (red) and y (green) axes the results refer to. The elements come from the model file — the GUI does not mesh or edit them. `data/sample_shell.dat` (RC slab on a steel frame) and `data/sample_clt.dat` (5-layer CLT panel) are small examples. See [docs/input_format.md](docs/input_format.md#shell-elements-plates-walls-slabs) and the theory manual `docs/shell_element_theory.pdf`.

**Modal…** (固有値…) runs the eigenvalue analysis (`stb modal`) on the open model and opens a pane over the view with the settings and the table of natural periods, participation factors and effective mass ratios. The mode shape of the row selected there is drawn in the main view over the ghosted model, animated at its natural period (or slowed down, for short periods), and is removed when the window is closed. The mass comes from the dead-load / seismic live-load cases (`LNME` TYPE 1 and 3) plus the masses added at nodes with `NMAS` records; see [docs/input_format.md](docs/input_format.md#eigenvalue-analysis-stb-modal).

**Report…** (計算書…, advanced mode) runs the same thing as `stb report`: paste the full path of a `.project.json` (or a `.dat` with a sidecar) — it may be outside this folder, e.g. in Dropbox — and the report is written next to it as `<name>_report.html` (or to the path you enter, `.html` / `.md`), then opened in a new window. The last paths are remembered in the browser. The same window also writes the **wall-quantity report** (壁量計算書, `stb wallcalc`), and both can be saved as **PDF** in the calculation-book layout (A4: cover, table of contents with bookmarks, page header and footer, § chapters; the wall-quantity PDF also draws the 耐力壁配置図 and N値 plans). The CLI accepts `-o report.pdf` too.

Stop the server with **Ctrl+C**.

### Options

| Flag | Effect |
|------|--------|
| `-o`, `--output` | Result file (`.out` for `solve`, `.eig` for `modal`, `.dyn` for `dynamic`, `.psh` for `pushover`; default is stdout) |
| `-q`, `--quiet` | Suppress solver progress messages on stderr/stdout |
| `-v`, `--verbose` | Print status (node count, load cases, output path) |

Result file naming convention: `model.dat` → `model.out` (same directory unless `-o` specifies otherwise).

### Exit codes

| Code | Meaning |
|------|---------|
| `0` | Success |
| `1` | Input error (missing file, parse failure) |
| `2` | Analysis error |

### Python API (Phase 0)

```bash
.venv/bin/python -c "
from stb_engine import run_from_file
mdl, txt = run_from_file('data/input01.dat', 'tests/_tmp_out/input01.out')
print('load cases:', mdl.lcs)
"
```

**Public API:** `parse_input`, `solve_model`, `format_results`, `run_from_lines`, `run_from_file`, `modal_model`, `format_modal_results`, `dynamic_model`, `format_dynamic_results`, `pushover_model`, `format_pushover_results`

**Exceptions:** `StbParseError`, `StbSolveError`

Input and output use the same comma-separated text format (editable in the GUI).  
**Input reference:** [docs/input_format.md](docs/input_format.md) (`PLOD`, `ELOD`, `ALOD`, `GLOD`, … — not `LOAD`).

Project-level building metadata can be added without changing `.dat` files by
placing `model.project.json` next to the model.  
**Project reference:** [docs/project_format.md](docs/project_format.md).

### Tests

```bash
.venv/bin/python -m unittest tests.test_engine tests.test_cli tests.test_data_models tests.test_gui -v
```
