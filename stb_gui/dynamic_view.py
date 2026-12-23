"""Time-history response view for the GUI (settings, histories and shapes)."""

from __future__ import annotations

import base64
import copy
import os

import numpy as np

from stb_gui.model_json import model_display_path, project_root, resolve_model_path

# Shapes sent to the browser for the animation: enough for a smooth picture,
# small enough to transfer.
GUI_SNAPSHOT_DT = 0.05
MAX_GUI_FRAMES = 1500

# The last result, so that saving the .dyn text does not run the analysis again.
_LAST = {"key": None, "text": None}


def _wave_path(dat_full, fname):
    """An .acc file named in the GUI: relative to the model file, and inside
    the project or next to the model."""

    fname = (fname or "").strip()
    if not fname:
        return None
    base = os.path.dirname(dat_full)
    full = os.path.realpath(fname if os.path.isabs(fname) else os.path.join(base, fname))
    root = os.path.realpath(project_root())
    allowed = [root, os.path.realpath(base)]
    # normcase: Windows paths compare without regard to case.
    here = os.path.normcase(full)
    allowed = [os.path.normcase(a) for a in allowed]
    if not any(here == a or here.startswith(a.rstrip(os.sep) + os.sep) for a in allowed):
        raise ValueError("Ground motion file must be inside the project: " + fname)
    if not os.path.isfile(full):
        raise ValueError("Ground motion file not found: " + fname)
    return full


def dynamic_defaults(path):
    """Settings written in the model file (DYNA, DAMP, WAVE, DOUT), for the form."""

    from stb_gui.model_session import get_parsed_model

    full = resolve_model_path(path)
    mdl = get_parsed_model(full)
    s = getattr(mdl, "dyna", None)
    waves = [{"file": "", "scale": 1.0} for _ in range(3)]
    out = {
        "path": model_display_path(full),
        "dt": None, "duration": None,
        "damping": {"type": 1, "h1": 0.05, "h2": 0.05, "mode1": 1, "mode2": 2},
        "from_file": s is not None,
        "node": None,
    }
    if s is not None:
        for direction, fname, scale in s.waves:
            waves[direction] = {"file": fname, "scale": scale}
        out["dt"] = s.dt
        out["duration"] = s.duration
        if s.damping is not None:
            d = s.damping
            out["damping"] = {"type": d.type, "h1": d.h1, "h2": d.h2,
                              "mode1": d.mode1, "mode2": d.mode2}
        if s.out_nodes:
            out["node"] = s.out_nodes[0]
    out["waves"] = waves
    return out


def build_dynamic_view(path, waves, dt=None, duration=None, damping_type=1,
                       h1=0.05, h2=None, mode1=1, mode2=2, node=None, mass_lc="auto"):
    """Run the time-history analysis and return a JSON-ready dict.

    waves: [(file, scale)] for X, Y, Z; an empty file name leaves a direction out.
    node: node id whose history is returned (default: the top of the structure).
    """

    from classes.dynamic import DampingSpec
    from classes.modal import DIRECTION_NAMES
    from stb_engine import dynamic_model, format_dynamic_results
    from stb_engine.errors import StbParseError, StbSolveError
    from stb_gui.modal_view import parse_mass_load_cases
    from stb_gui.model_session import get_parsed_model

    full = resolve_model_path(path)
    wave_args = {}
    for direction, (fname, scale) in enumerate(waves):
        wpath = _wave_path(full, fname)
        if wpath is not None:
            wave_args[direction] = (wpath, float(scale))
    if not wave_args:
        raise ValueError("Give a ground motion file (.acc) for at least one direction")

    try:
        spec = DampingSpec(int(damping_type), float(h1), None if h2 is None else float(h2),
                           int(mode1), int(mode2))
        # Work on a copy: the cached model is the one the static solve uses.
        mdl = copy.deepcopy(get_parsed_model(full))
        top = max(mdl.nds, key=lambda n: (n.z, -n.id)).id
        node_id = top if node is None else int(node)
        res = dynamic_model(
            mdl, waves=wave_args, dt=dt, duration=duration, damping=spec,
            mass_load_cases=parse_mass_load_cases(mass_lc),
            out_nodes=[node_id], out_elems=[], snapshot_dt=GUI_SNAPSHOT_DT,
        )
    except (StbParseError, StbSolveError) as ex:
        raise ValueError(str(ex))

    modal = res.modal
    dirs = [DIRECTION_NAMES[d] for d in res.directions]
    nodes = sorted(mdl.nds, key=lambda n: n.cid)
    index = {n.id: k for k, n in enumerate(nodes)}

    frames = res.snapshot_disps[:, :, 0:3]
    frame_times = res.snapshot_times
    if len(frame_times) > MAX_GUI_FRAMES:
        every = int(np.ceil(len(frame_times) / float(MAX_GUI_FRAMES)))
        frames = frames[::every]
        frame_times = frame_times[::every]
    frames = np.ascontiguousarray(frames, dtype="<f4")

    def series(arr, places):
        return [round(float(v), places) for v in arr]

    hist = res.node_hist[node_id]
    weight = {d: float(modal.total_mass_kg[d]) * 9.80665 for d in res.directions}
    peaks = []
    for d in res.directions:
        k = int(np.argmax(np.abs(res.base_shear[:, d])))
        v = float(res.base_shear[k, d])
        peaks.append({
            "dir": DIRECTION_NAMES[d],
            "base_shear_kn": v * 1e-3,
            "time_s": float(res.times[k]),
            "coefficient": abs(v) / weight[d] if weight[d] > 0.0 else 0.0,
            "ground_peak": float(np.max(np.abs(res.ground_acc[:, d]))),
        })

    key = repr((full, sorted(wave_args.items()), dt, duration, damping_type, h1, h2,
                mode1, mode2, node_id, mass_lc, os.path.getmtime(full)))
    _LAST["key"] = key
    _LAST["text"] = format_dynamic_results(mdl)

    return {
        "path": model_display_path(full),
        "key": key,
        "directions": dirs,
        "warnings": list(res.warnings),
        "dt": res.dt,
        "steps": res.num_steps,
        "duration": float(res.times[-1]),
        "energy_error": res.energy_error,
        "total_mass_t": {DIRECTION_NAMES[d]: float(modal.total_mass_kg[d]) * 1e-3
                         for d in res.directions},
        "mass_load_cases": [
            {"load_case": lc, "factor": f} for lc, f in sorted(modal.mass_load_cases.items())
        ],
        "num_nodal_masses": modal.num_nodal_masses,
        "modes": [
            {"mode": i + 1, "period_s": float(modal.periods[i]),
             "damping": float(res.damping_ratios[i])}
            for i in range(modal.num_modes)
        ],
        "waves": [
            {"dir": DIRECTION_NAMES[d], "name": res.wave_names[d], "scale": res.wave_scales[d]}
            for d in range(3) if d in wave_args
        ],
        "peaks": peaks,
        "max_disp_m": float(np.max(res.max_disp[:, 0:3])),
        "times": series(res.times, 5),
        "ground_acc": {DIRECTION_NAMES[d]: series(res.ground_acc[:, d], 5)
                       for d in range(3) if d in wave_args},
        "base_shear_kn": {DIRECTION_NAMES[d]: series(res.base_shear[:, d] * 1e-3, 4)
                          for d in res.directions},
        "node": node_id,
        "node_disp_m": {"XYZ"[c]: series(hist["disp"][:, c], 7) for c in range(3)},
        "node_acc": {"XYZ"[c]: series(hist["acc"][:, c], 5) for c in range(3)},
        "nodes": [[n.id, float(n.x), float(n.y), float(n.z)] for n in nodes],
        "elements": [[index[e.n0.id], index[e.n1.id], e.id] for e in mdl.elms],
        "frame_times": series(frame_times, 5),
        # float32 little-endian, (frames, nodes, 3): displacements in m
        "frames_b64": base64.b64encode(frames.tobytes()).decode("ascii"),
    }


def last_result_text(key):
    """The .dyn text of the run identified by key, or None if it is gone."""

    return _LAST["text"] if key and _LAST["key"] == key else None
