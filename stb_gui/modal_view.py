"""Eigenvalue analysis view for the GUI (natural periods and mode shapes)."""

from __future__ import annotations

import copy

from stb_gui.model_json import model_display_path, resolve_model_path, shell_edge_pairs

MAX_MODES = 60


def parse_mass_load_cases(text):
    """'auto', 'none' or '1,3:0.5' (load case[:factor], comma separated)."""

    value = (text or "auto").strip().lower()
    if value == "auto":
        return "auto"
    if value in ("none", ""):
        return {}
    factors = {}
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        lc, _, factor = part.partition(":")
        try:
            factors[int(lc)] = float(factor) if factor.strip() else 1.0
        except ValueError:
            raise ValueError("Invalid mass load cases: {0}".format(text)) from None
    return factors


def build_modal_view(path, modes=6, mass_lc="auto", vertical=False):
    """Run the eigenvalue analysis of a model file and return a JSON-ready dict."""

    from classes.modal import DIRECTION_NAMES
    from stb_engine import format_modal_results, modal_model
    from stb_engine.errors import StbParseError, StbSolveError
    from stb_gui.model_session import get_parsed_model

    modes = int(modes)
    if modes < 1 or modes > MAX_MODES:
        raise ValueError("Number of modes must be 1 to {0}".format(MAX_MODES))

    full = resolve_model_path(path)
    try:
        # The analysis rebuilds the member load arrays, so work on a copy and
        # leave the cached model as the static solve expects it.
        mdl = copy.deepcopy(get_parsed_model(full))
        res = modal_model(
            mdl,
            num_modes=modes,
            mass_load_cases=parse_mass_load_cases(mass_lc),
            vertical=bool(vertical),
        )
    except (StbParseError, StbSolveError) as ex:
        raise ValueError(str(ex))

    dirs = [DIRECTION_NAMES[d] for d in res.directions]
    cum = res.cumulative_mass_ratio()
    mode_rows = []
    for i in range(res.num_modes):
        mode_rows.append({
            "mode": i + 1,
            "period_s": float(res.periods[i]),
            "frequency_hz": float(res.frequencies[i]),
            "omega": float(res.omegas[i]),
            "beta": {DIRECTION_NAMES[d]: float(res.participation[i, d]) for d in res.directions},
            "meff": {DIRECTION_NAMES[d]: float(res.effective_mass_ratio[i, d]) for d in res.directions},
            "cum": {DIRECTION_NAMES[d]: float(cum[i, d]) for d in res.directions},
        })

    nodes = sorted(mdl.nds, key=lambda n: n.cid)
    index = {n.id: k for k, n in enumerate(nodes)}
    supports = sorted(index[c.nd.id] for c in mdl.cons if c.nd is not None)

    return {
        "path": model_display_path(full),
        "directions": dirs,
        "mass_load_cases": [
            {"load_case": lc, "factor": f} for lc, f in sorted(res.mass_load_cases.items())
        ],
        "num_nodal_masses": res.num_nodal_masses,
        "total_mass_t": {DIRECTION_NAMES[d]: float(res.total_mass_kg[d]) * 1e-3 for d in res.directions},
        "warnings": list(res.warnings),
        "modes": mode_rows,
        "nodes": [
            [n.id, float(n.x), float(n.y), float(n.z), float(res.node_mass_kg[n.cid]) * 1e-3]
            for n in nodes
        ],
        "elements": [[index[e.n0.id], index[e.n1.id], e.id] for e in mdl.elms],
        "shell_edges": shell_edge_pairs(mdl, index),
        "supports": supports,
        "shapes": [
            [[round(float(v), 6) for v in res.shapes[i, k, 0:3]] for k in range(len(nodes))]
            for i in range(res.num_modes)
        ],
        "text": format_modal_results(mdl),
    }
