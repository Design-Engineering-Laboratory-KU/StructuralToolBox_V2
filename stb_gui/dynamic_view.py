"""Time-history response view for the GUI (settings, histories and shapes)."""

from __future__ import annotations

import base64
import copy
import os

import numpy as np

from stb_gui.model_json import model_display_path, project_root, resolve_model_path, shell_edge_pairs

# Shapes sent to the browser for the animation: enough for a smooth picture,
# small enough to transfer.
GUI_SNAPSHOT_DT = 0.05
MAX_GUI_FRAMES = 1500

# Member forces of every frame are kept (for the force diagram over time) up
# to this size; larger models show the envelope only.
MAX_FORCE_FRAME_BYTES = 256 * 1024 * 1024
# Hysteresis loops are sent for this many springs (the largest ductility first).
MAX_LOOP_SPRINGS = 120

# Force diagram components: name -> index of the value at the i end, at
# mid-length (None: the two ends are joined by a straight line) and at the j end.
FORCE_COMPONENTS = {
    "N": (0, None, 6),
    "Qy": (1, None, 7),
    "Qz": (2, None, 8),
    "My": (4, 12, 10),
    "Mz": (5, 13, 11),
}

# The last result, so that saving the .dyn text and fetching the forces of a
# component do not run the analysis again.
_LAST = {"key": None, "text": None, "forces": None}


def parse_static_load_cases(text):
    """'' or 'none' (nothing), 'mass' or '0,1:0.5' (load case[:factor], comma separated)."""

    value = (text or "").strip().lower()
    if value in ("", "none"):
        return {}
    if value == "mass":
        return "mass"
    factors = {}
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        lc, _, factor = part.partition(":")
        try:
            factors[int(lc)] = float(factor) if factor.strip() else 1.0
        except ValueError:
            raise ValueError("Invalid static load cases: {0}".format(text)) from None
    return factors


def _b64(array):
    return base64.b64encode(np.ascontiguousarray(array, dtype="<f4").tobytes()).decode("ascii")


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
        "static_lc": "",
        # Nonlinear springs (SKEL with NLEJ, NLAX, NLWW): the analysis follows them.
        "springs": len(getattr(mdl, "nlej", None) or []) + len(getattr(mdl, "nlax", None) or [])
                   + len(getattr(mdl, "nlww", None) or []),
        "pdelta": False,
        "tangent_damping": False,
    }
    if s is not None:
        out["pdelta"] = bool(s.pdelta)
        out["tangent_damping"] = bool(s.tangent_damping)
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
        out["static_lc"] = ",".join(
            str(lc) if f == 1.0 else "{0}:{1:g}".format(lc, f)
            for lc, f in sorted(s.static_load_cases.items()))
    out["waves"] = waves
    return out


def build_dynamic_view(path, waves, dt=None, duration=None, damping_type=1,
                       h1=0.05, h2=None, mode1=1, mode2=2, node=None, mass_lc="auto",
                       static_lc="", linear=False, pdelta=False, tangent_damping=False):
    """Run the time-history analysis and return a JSON-ready dict.

    waves: [(file, scale)] for X, Y, Z; an empty file name leaves a direction out.
    node: node id whose history is returned (default: the top of the structure).
    static_lc: static load cases added to the member forces, see
        parse_static_load_cases. A nonlinear analysis puts them on the
        structure before the ground motion.
    linear: keep the nonlinear springs elastic.
    pdelta, tangent_damping: options of the nonlinear analysis.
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
            out_nodes=[node_id], out_elems=[], out_walls=[], snapshot_dt=GUI_SNAPSHOT_DT,
            static_load_cases=parse_static_load_cases(static_lc),
            snapshot_forces=MAX_FORCE_FRAME_BYTES,
            nonlinear=False if linear else None,
            pdelta=bool(pdelta), tangent_damping=bool(tangent_damping),
        )
    except (StbParseError, StbSolveError) as ex:
        raise ValueError(str(ex))

    modal = res.modal
    dirs = [DIRECTION_NAMES[d] for d in res.directions]
    nodes = sorted(mdl.nds, key=lambda n: n.cid)
    index = {n.id: k for k, n in enumerate(nodes)}

    frames = res.snapshot_disps[:, :, 0:3]
    frame_times = res.snapshot_times
    force_frames = res.snapshot_forces
    if len(frame_times) > MAX_GUI_FRAMES:
        every = int(np.ceil(len(frame_times) / float(MAX_GUI_FRAMES)))
        frames = frames[::every]
        frame_times = frame_times[::every]
        if force_frames is not None:
            force_frames = force_frames[::every]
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
                mode1, mode2, node_id, mass_lc, static_lc, linear, pdelta, tangent_damping,
                os.path.getmtime(full)))
    _LAST["key"] = key
    _LAST["text"] = format_dynamic_results(mdl)
    _LAST["forces"] = force_frames

    walls = []
    for k in np.argsort(np.asarray(res.wall_ids)) if res.wall_ids else []:
        q = max(abs(float(res.wall_max[k])), abs(float(res.wall_min[k])))
        kh = float(res.wall_stiffness[k]) * float(res.wall_height[k])
        walls.append({
            "id": res.wall_ids[k],
            "name": res.wall_names[k],
            "qmax_kn": float(res.wall_max[k]) * 1e-3,
            "qmin_kn": float(res.wall_min[k]) * 1e-3,
            "angle": q / kh if kh > 0.0 else 0.0,
            "static_kn": None if res.wall_static is None else float(res.wall_static[k]) * 1e-3,
        })

    springs = []
    spring_hist = None
    if res.nonlinear and res.springs:
        from stb_gui.pushover_view import spring_list

        def frame_of(step):
            # The first frame at or after the time of the event.
            return int(min(np.searchsorted(frame_times, res.times[step] - 1.0e-9),
                           len(frame_times) - 1))

        springs = spring_list(mdl, res, index, frame_of)
        first = {}
        for step, i, seg in res.events:
            first.setdefault(i, float(res.times[step]))
        for i, sp_ in enumerate(springs):
            fs, ds = 1.0e-3, sp_["def_scale"]
            sp_.update({
                "fmax": float(res.spring_max_force[i]) * fs,
                "fmin": float(res.spring_min_force[i]) * fs,
                "dmax": float(res.spring_max_def[i]) * ds,
                "dmin": float(res.spring_min_def[i]) * ds,
                "ductility": float(res.spring_ductility[i]),
                "cumulative": float(res.spring_cum[i]) * ds,
                "final": float(res.spring_final_def[i]) * ds,
                "point": int(res.spring_segment[i]),
                "yield_time": first.get(i),
                "hist": None,
            })
        # Hysteresis loops: of the springs that worked hardest, if there are many.
        cols = list(range(len(res.spring_hist_index)))
        cols.sort(key=lambda j: -res.spring_ductility[int(res.spring_hist_index[j])])
        cols = sorted(cols[:MAX_LOOP_SPRINGS])
        if cols:
            scale_d = np.array([springs[int(res.spring_hist_index[j])]["def_scale"] for j in cols])
            spring_hist = {
                # float32, (steps + 1, springs): deformation [rad, mm] and force [kNm, kN]
                "def_b64": _b64(res.spring_hist_def[:, cols] * scale_d[None, :]),
                "force_b64": _b64(res.spring_hist_force[:, cols] * 1.0e-3),
                "count": len(cols),
            }
            for n, j in enumerate(cols):
                springs[int(res.spring_hist_index[j])]["hist"] = n

    return {
        "path": model_display_path(full),
        "key": key,
        "nonlinear": bool(res.nonlinear),
        "pdelta": bool(res.pdelta),
        "tangent_damping": bool(res.tangent_damping),
        "springs": springs,
        "spring_hist": spring_hist,
        "cut_steps": int(res.cut_steps),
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
        "shell_edges": shell_edge_pairs(mdl, index),
        # Member forces in kN and kNm, elements in the order of "elements".
        "forces": {
            "components": {name: [i, -1 if c is None else c, j]
                           for name, (i, c, j) in FORCE_COMPONENTS.items()},
            # float32, (elements, 14, 2): largest and smallest over time, ground motion alone
            "envelope_b64": _b64(np.stack([res.elem_max, res.elem_min], axis=2) * 1e-3),
            # float32, (elements, 14): static forces to add, or null
            "static_b64": None if res.elem_static is None else _b64(res.elem_static * 1e-3),
            "static_load_cases": [
                {"load_case": lc, "factor": f} for lc, f in sorted(res.static_load_cases.items())
            ],
            # Whether /api/dynamic/forces has the forces of every frame.
            "frames": force_frames is not None,
        },
        "walls": walls,
        "frame_times": series(frame_times, 5),
        # float32 little-endian, (frames, nodes, 3): displacements in m
        "frames_b64": base64.b64encode(frames.tobytes()).decode("ascii"),
    }


def last_result_forces(key, component):
    """Forces of one component in every frame of the run identified by key:
    float32 bytes, (frames, elements, 2) with the values at the i and j ends in
    kN or kNm (ground motion alone). None if the run is gone or kept no frames.
    """

    if component not in FORCE_COMPONENTS:
        raise ValueError("Unknown force component: " + str(component))
    forces = _LAST["forces"]
    if not key or _LAST["key"] != key or forces is None:
        return None
    i, _, j = FORCE_COMPONENTS[component]
    out = np.stack([forces[:, :, i], forces[:, :, j]], axis=2) * np.float32(1e-3)
    return np.ascontiguousarray(out, dtype="<f4").tobytes()


def last_result_text(key):
    """The .dyn text of the run identified by key, or None if it is gone."""

    return _LAST["text"] if key and _LAST["key"] == key else None
