# Grasshopper Sample Definitions

| File | What it shows | Written by |
| --- | --- | --- |
| `stb_analyze_rhino8.ghx` | Analyze an existing `.dat` file and look at the results: load cases, displacements, member forces and the deformed shape | `tools/gh_samples/build_analyze_file_ghx.py` |
| `building_grid_frame.ghx` | Parametric 2-story frame built with `STb Grid Frame`, with materials, sections, supports and loads | `tools/gh_samples/build_grid_frame_ghx.py`, then edited in Grasshopper |

Both need `StbGrasshopper.gha` (Rhino 8). The installer puts it in the Grasshopper
libraries folder.

## Use `stb_analyze_rhino8.ghx`

1. Open the file in Grasshopper.
2. Replace the text of the `DAT Path` panel with the full path of a `.dat` file,
   for example `data/building_2f_x1y2.dat` in the Structural Toolbox install folder.
3. Turn `Run` on. The `Summary` panel shows whether the analysis succeeded.
4. `LC` picks the load case shown by `STB Disp`, `STB Forces` and `STB Def`.

`Python Exe` and `Repo Root` are empty, so the installed Structural Toolbox is found
automatically. See `grasshopper/gha/README.md` for the search order.

## How the samples are written

`.ghx` is XML, but it is a serialized Grasshopper document: each component stores
its identifier, parameter layout and connections. The scripts in `tools/gh_samples`
write that structure directly, using the component GUIDs and the input and output
order of `grasshopper/gha/*.cs`. When a component gains or loses a parameter, update
the script and write the sample again:

```bash
python tools/gh_samples/build_analyze_file_ghx.py
```

Open a written sample in Grasshopper once before releasing it. A file can be valid
XML and still fail to bind to the components.

`building_grid_frame.ghx` was edited in Grasshopper after it was written, so running
its script again replaces those edits.

## Notes for cross-platform use

- Keep paths as editable panel values rather than hard-coding them inside custom
  components.
- Leave `Python Exe` and `Repo Root` empty so the same definition works on
  Windows and macOS, and on installer-based installs.
- The `.ghx` sample should not include machine-specific absolute paths unless it
  is clearly marked as a local smoke-test file.
