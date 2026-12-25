"""Pushover (load increment) analysis view for the GUI."""

from __future__ import annotations

import base64
import copy
import os

import numpy as np

from stb_gui.dynamic_view import FORCE_COMPONENTS, parse_static_load_cases
from stb_gui.model_json import model_display_path, resolve_model_path, shell_edge_pairs

# The last result, so that saving the .psh text and fetching the forces of a
# component do not run the analysis again.
_LAST = {"key": None, "model": None, "forces": None}

# A hinge is drawn this far from its end of the member (ratio of the length),
# so that the hinges of the members meeting at a joint can be told apart.
HINGE_OFFSET = 0.06


def _b64(array):
    return base64.b64encode(np.ascontiguousarray(array, dtype="<f4").tobytes()).decode("ascii")


def _load_cases(text, what):
    cases = parse_static_load_cases(text)
    if cases == "mass":
        raise ValueError("Invalid {0} load cases: {1}".format(what, text))
    return cases


def _cases_text(cases):
    return ",".join(str(lc) if f == 1.0 else "{0}:{1:g}".format(lc, f)
                    for lc, f in sorted(cases.items()))


def spring_list(mdl, res, index, event_step=int):
    """The nonlinear springs of a result, with where to draw each of them
    (node indices and weights) and when it passed the points of its skeleton.
    event_step turns the step of an event into the frame shown for it.
    """

    from classes.nlsystem import SPRING_AXIAL, SPRING_EJNT, SPRING_KIND_NAMES, SPRING_WALL

    elems = {e.id: e for e in mdl.elms}
    # Where each spring is drawn: node indices and weights.
    panels = {}
    for panel in getattr(mdl, "wshears", None) or []:
        panels.setdefault(panel.wall_id, []).append(panel)
    seen_panels = {}
    events = {}
    for step, i, seg in res.events:
        events.setdefault(i, []).append([event_step(step), int(seg)])
    springs = []
    for i, s in enumerate(res.springs):
        if s.kind == SPRING_WALL:
            k = seen_panels.get(s.owner_id, 0)
            seen_panels[s.owner_id] = k + 1
            corners = panels[s.owner_id][k].nodes()
            at = [[index[n.id], 0.25] for n in corners]
            unit, scale = "kN", 1.0e3
        else:
            e = elems[s.owner_id]
            a, b = index[e.n0.id], index[e.n1.id]
            if s.kind == SPRING_AXIAL:
                at = [[a, 0.5], [b, 0.5]]
                unit, scale = "kN", 1.0e3
            else:
                near = HINGE_OFFSET
                at = [[a, 1.0 - near], [b, near]] if s.comp.endswith("i") else [[a, near], [b, 1.0 - near]]
                unit, scale = "kNm", 1.0
        springs.append({
            "kind": SPRING_KIND_NAMES[s.kind],
            "id": s.owner_id,
            "comp": s.comp,
            "wall": getattr(s, "wall_id", None),
            "at": at,
            "events": events.get(i, []),
            "force_unit": unit,
            "def_unit": "rad" if s.kind == SPRING_EJNT else "mm",
            "def_scale": scale,
            "yield_force": float(s.state.curve.f[0]) * 1.0e-3,
        })
    return springs


def pushover_defaults(path):
    """Settings written in the model file (PUSH, PSTA, PLAT), for the form."""

    from stb_gui.model_session import get_parsed_model

    full = resolve_model_path(path)
    mdl = get_parsed_model(full)
    s = getattr(mdl, "push", None)
    names = {c.lc: c.lname for c in getattr(mdl, "lcases", None) or []}
    out = {
        "path": model_display_path(full),
        "from_file": s is not None,
        "static_lc": "", "lateral_lc": "",
        "control": 1, "target": None, "steps": 50, "node": None, "direction": "",
        "pdelta": False,
        "load_cases": [
            {"load_case": lc, "name": names.get(lc, "")}
            for lc in (list(mdl.lcs) if mdl.lcs is not None else [])
        ],
        "springs": (sum(sum(1 for s_ in sids if s_ is not None) for _, sids in mdl.nlej)
                    + len(mdl.nlax) + len(mdl.nlww)),
    }
    if s is not None:
        out["static_lc"] = _cases_text(s.static_load_cases)
        out["lateral_lc"] = _cases_text(s.lateral_load_cases)
        if s.control is not None:
            out["control"] = s.control
            if s.target is not None:
                out["target"] = s.target * 1.0e3 if s.control == 1 else s.target
        if s.steps:
            out["steps"] = s.steps
        out["node"] = s.node
        out["direction"] = "" if s.direction is None else "xyz"[s.direction]
        out["pdelta"] = bool(s.pdelta)
    return out


def build_pushover_view(path, static_lc="", lateral_lc="", control=1, target=None, steps=50,
                        node=None, direction="", pdelta=False):
    """Run the pushover analysis and return a JSON-ready dict.

    target: load factor (control 0) or displacement in mm (control 1).
    direction: "x", "y", "z" or "" (that of the lateral loads).
    """

    from classes.pushover import (
        CONTROL_DISP, SPRING_AXIAL, SPRING_EJNT, SPRING_KIND_NAMES, SPRING_WALL,
    )
    from stb_engine import pushover_model
    from stb_engine.errors import StbParseError, StbSolveError
    from stb_gui.model_session import get_parsed_model

    full = resolve_model_path(path)
    control = int(control)
    if target is not None and control == CONTROL_DISP:
        target = float(target) * 1.0e-3
    try:
        # Work on a copy: the cached model is the one the static solve uses.
        mdl = copy.deepcopy(get_parsed_model(full))
        mdl.filepath = full
        res = pushover_model(
            mdl,
            static_load_cases=_load_cases(static_lc, "initial"),
            lateral_load_cases=_load_cases(lateral_lc, "lateral"),
            control=control, target=target, steps=int(steps),
            node=None if node is None else int(node),
            direction=(direction or None), pdelta=bool(pdelta),
        )
    except (StbParseError, StbSolveError) as ex:
        raise ValueError(str(ex))

    nodes = sorted(mdl.nds, key=lambda n: n.cid)
    index = {n.id: k for k, n in enumerate(nodes)}
    elems = {e.id: e for e in mdl.elms}
    n_steps = res.num_steps

    key = repr((full, static_lc, lateral_lc, control, target, steps, node, direction, pdelta,
                os.path.getmtime(full)))
    _LAST["key"] = key
    _LAST["model"] = mdl
    _LAST["forces"] = res.elem_forces

    springs = spring_list(mdl, res, index)

    forces = res.elem_forces.astype(np.float64) * 1.0e-3
    rel = forces - forces[:1]
    order = []
    for no, (step, i, seg) in enumerate(res.events, 1):
        order.append({"no": no, "step": int(step), "spring": int(i), "point": int(seg)})

    def series(arr, places):
        return [round(float(v), places) for v in arr]

    levels = None
    if res.level_z is not None:
        drift = res.level_drift()
        levels = [
            {"z": float(z),
             "shear_kn": {"XY"[d]: series(res.level_shear[:, k, d] * 1.0e-3, 4) for d in range(2)},
             "drift": {"XY"[d]: series(drift[:, k, d], 8) for d in range(2)}}
            for k, z in enumerate(res.level_z)
        ]

    return {
        "path": model_display_path(full),
        "key": key,
        "warnings": list(res.warnings),
        "stopped": res.stopped,
        "steps": n_steps,
        "control": res.control,
        "control_node": res.control_node,
        "control_direction": "XYZ"[res.control_direction],
        "pdelta": res.pdelta,
        "static_load_cases": [{"load_case": lc, "factor": f}
                              for lc, f in sorted(res.static_load_cases.items())],
        "lateral_load_cases": [{"load_case": lc, "factor": f}
                               for lc, f in sorted(res.lateral_load_cases.items())],
        "load_factor": series(res.load_factor, 8),
        "control_disp_mm": series(res.control_disp * 1.0e3, 6),
        "base_shear_kn": {"XYZ"[d]: series(res.base_shear[:, d] * 1.0e-3, 4) for d in range(3)},
        "iterations": [int(v) for v in res.iterations],
        "yielded": [int(np.sum(row > 0)) for row in res.spring_segment],
        "max_disp_m": float(np.max(np.abs(res.disps[:, :, 0:3]))),
        "nodes": [[n.id, float(n.x), float(n.y), float(n.z)] for n in nodes],
        "elements": [[index[e.n0.id], index[e.n1.id], e.id] for e in mdl.elms],
        "shell_edges": shell_edge_pairs(mdl, index),
        # float32 little-endian, (steps + 1, nodes, 3): displacements in m
        "frames_b64": _b64(res.disps[:, :, 0:3]),
        "springs": springs,
        "order": order,
        # float32, (steps + 1, springs): force in kN or kNm, deformation in rad or mm,
        # ductility, and break points of the skeleton passed
        "spring_force_b64": _b64(res.spring_force * 1.0e-3),
        "spring_def_b64": _b64(res.spring_def * np.array([s["def_scale"] for s in springs])[None, :]
                               if springs else res.spring_def),
        "spring_ductility_b64": _b64(res.spring_ductility),
        "spring_point_b64": _b64(res.spring_segment),
        "walls": [{"id": wid, "name": res.wall_names[k],
                   "shear_kn": series(res.wall_shear[:, k] * 1.0e-3, 4)}
                  for k, wid in enumerate(res.wall_ids)],
        "levels": levels,
        # Member forces in kN and kNm, elements in the order of "elements".
        "forces": {
            "components": {name: [i, -1 if c is None else c, j]
                           for name, (i, c, j) in FORCE_COMPONENTS.items()},
            # float32, (elements, 14): the forces under the initial loads (step 0)
            "initial_b64": _b64(forces[0]),
            # float32, (elements, 14, 2): largest and smallest change from step 0
            "envelope_b64": _b64(np.stack([rel.max(axis=0), rel.min(axis=0)], axis=2)),
        },
    }


def last_result_forces(key, component):
    """Change of one force component from step 0 in every step of the run
    identified by key: float32 bytes, (steps + 1, elements, 2) with the values
    at the i and j ends in kN or kNm. None if the run is gone.
    """

    if component not in FORCE_COMPONENTS:
        raise ValueError("Unknown force component: " + str(component))
    forces = _LAST["forces"]
    if not key or _LAST["key"] != key or forces is None:
        return None
    i, _, j = FORCE_COMPONENTS[component]
    rel = forces - forces[:1]
    out = np.stack([rel[:, :, i], rel[:, :, j]], axis=2) * np.float32(1e-3)
    return np.ascontiguousarray(out, dtype="<f4").tobytes()


def last_result_text(key, step=None):
    """The .psh text of the run identified by key, or None if it is gone."""

    from stb_engine import format_pushover_results
    from stb_engine.errors import StbSolveError

    if not key or _LAST["key"] != key or _LAST["model"] is None:
        return None
    try:
        return format_pushover_results(_LAST["model"], step)
    except StbSolveError as ex:
        raise ValueError(str(ex))
