import os
import sys

# Resolve core modules (classes/) without wx, vedo, or VTK.
_STB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CLASSES_DIR = os.path.join(_STB_ROOT, "classes")
if _STB_ROOT not in sys.path:
    sys.path.insert(0, _STB_ROOT)
if _CLASSES_DIR not in sys.path:
    sys.path.insert(0, _CLASSES_DIR)

from classes.io import ReadLines, RegisterResultData
from classes.solve import Solve

from stb_engine.errors import StbParseError, StbSolveError


def read_input_file(path):
    """Read an input file and return a list of text lines."""

    f = open(path, "r", encoding="utf-8")
    lines = f.read().splitlines()
    f.close()
    return lines


def parse_input(lines):
    """Parse input lines and build a model."""

    try:
        mdl = ReadLines(lines)
    except Exception as ex:
        raise StbParseError(str(ex))

    return mdl


def solve_model(mdl, stability="error"):
    """Run static analysis on the model (in-place).

    stability="warn" keeps solving when the stability check finds a mechanism
    under load; the message is appended to mdl.input_warnings instead.
    """

    if stability not in ("error", "warn"):
        raise ValueError("stability must be 'error' or 'warn'")
    try:
        Solve(mdl, stability)
    except Exception as ex:
        raise StbSolveError(str(ex))

    return mdl


def _project_seismic_settings(mdl):
    """Seismic settings of the project file next to the model, or None."""

    path = getattr(mdl, "filepath", None)
    if not path:
        return None
    try:
        from stb_project.schema import load_project_for_dat

        project = load_project_for_dat(path)
        return project.load_conditions.seismic if project is not None else None
    except Exception:
        # A broken sidecar must not stop the analysis of the .dat itself.
        return None


def _project_story_levels(mdl):
    """Floor elevations from the storeys of the project file next to the model.

    The top of each storey is a level, so the shear and drift reported for a
    level are those of that storey. Empty without a project file (and in the
    Simple edition, which has no project layer).
    """

    path = getattr(mdl, "filepath", None)
    if not path:
        return []
    try:
        from stb_project.schema import load_project_for_dat

        project = load_project_for_dat(path)
        if project is None:
            return []
        tops = sorted({round(float(s.elevation) + float(s.height), 6)
                       for s in project.stories if float(s.height) > 0.0})
        top_z = max(float(n.z) for n in mdl.nds)
        return [z for z in tops if z <= top_z + 1.0e-2]
    except Exception:
        return []


def resolve_mass_load_cases(mdl):
    """Load cases whose vertical loads define the mass, as ({lc: factor}, notes).

    These are the seismic-weight cases, resolved as the seismic load
    calculation does: the weight load cases named in the project file next to
    the model if there is one, else LNME TYPE 1 (DL) and TYPE 3 (LL(E)), else
    the same fallbacks.
    """

    from stb_loads.load_cases import resolve_seismic_weight_load_case_factors

    factors, notes = resolve_seismic_weight_load_case_factors(
        mdl, _project_seismic_settings(mdl)
    )
    known = set(mdl.lcs or [])
    factors = {lc: f for lc, f in factors.items() if lc in known}
    notes = list(notes)

    # Self weight left out of the mass is almost always a load case that was
    # not labelled as dead load, so say so rather than silently drop it.
    missing = sorted({
        g.lc for g in getattr(mdl, "glds", [])
        if not getattr(g, "combi", False) and g.lc not in factors
    })
    if factors and missing:
        notes.append(
            "Self weight (GLOD) load case {0} is not among the mass load cases {1}; "
            "label it LNME TYPE 1 or name the cases with --mass-lc.".format(
                ", ".join(str(lc) for lc in missing),
                ", ".join(str(lc) for lc in sorted(factors)),
            )
        )
    return factors, notes


def modal_model(mdl, num_modes=6, mass_load_cases="auto", vertical=False):
    """Run the eigenvalue analysis on the model; the result is ``mdl.modal``.

    mass_load_cases: "auto" takes the seismic-weight load cases, a
    {load case: factor} dict names them, and None or {} uses only the masses
    added at nodes (NMAS). NMAS masses are always included.
    vertical=True also puts the mass on the Z translations.
    """

    from classes.modal import ModalSolve

    notes = []
    try:
        if isinstance(mass_load_cases, str):
            if mass_load_cases != "auto":
                raise ValueError("mass_load_cases must be 'auto', a dict or None")
            mass_load_cases, notes = resolve_mass_load_cases(mdl)
            if not mass_load_cases and getattr(mdl, "nmass", None):
                # NMAS alone defines the mass; a missing weight case is not news.
                notes = []
        ModalSolve(mdl, num_modes, mass_load_cases, vertical)
    except Exception as ex:
        raise StbSolveError(str(ex))

    mdl.modal.warnings = notes + list(mdl.modal.warnings)
    return mdl.modal


def dynamic_model(mdl, waves=None, dt=None, duration=None, damping=None,
                  mass_load_cases="auto", vertical=False,
                  out_nodes=None, out_elems=None, snapshot_dt=None, base_dir=None,
                  levels=None, static_load_cases=None, out_walls=None,
                  snapshot_forces=False, nonlinear=None, pdelta=None,
                  tangent_damping=None):
    """Run the time-history analysis on the model; the result is ``mdl.dynamic``.

    Arguments left as None are taken from the model's DYNA, DAMP, WAVE and
    DOUT records.
    waves: {direction: wave} or {direction: (wave, scale)} with direction 0, 1,
        2 or "x", "y", "z", and wave an .acc file path or a GroundMotion.
    damping: a DampingSpec, or a damping ratio for stiffness-proportional
        damping at the first mode.
    base_dir: folder that relative .acc paths refer to (default: the folder of
        the model file).
    mass_load_cases, vertical: as for modal_model.
    levels: floor elevations [m] for the level response (storey shear, drift).
        None takes the DLVL record, else the storeys of the project file next
        to the model, if there is one.
    static_load_cases: {load case: factor} whose static member forces and wall
        shears are reported next to the envelopes and added to them (ESTA,
        ECMX, ECMN, WCMB). "mass" takes the load cases that define the mass,
        {} or "none" none, None the DSTA records. The response itself is always
        that of the ground motion alone. The model is solved statically first
        if it has not been.
    out_walls: rated wall (WWLL) ids whose shear history is recorded.
    nonlinear: follow the nonlinear springs (SKEL, NLEJ, NLAX, NLWW). None:
        nonlinear when the model has such springs. The static load cases are
        then put on the structure before the ground motion, and the response
        is the change from that state.
    pdelta, tangent_damping: for the nonlinear analysis; None takes the DYNA
        record (default off). pdelta adds the P-Delta effect of the axial
        forces under the static load cases; tangent_damping makes the
        stiffness-proportional damping follow the tangent stiffness.
    snapshot_forces: also keep the member forces of every snapshot
        (``snapshot_forces``), for drawing force diagrams over time. A number
        is the largest size in bytes to keep; above it they are left out.
    """

    import os

    from classes.dynamic import DampingSpec, DynamicSolve, DAMPING_STIFFNESS
    from classes.wave import read_ground_motion

    settings = getattr(mdl, "dyna", None)
    notes = []
    try:
        if base_dir is None:
            path = getattr(mdl, "filepath", None)
            base_dir = os.path.dirname(os.path.abspath(path)) if path else os.getcwd()

        if waves is None:
            waves = {d: (f, s) for d, f, s in (settings.waves if settings else [])}
        resolved = {}
        for direction, spec in dict(waves).items():
            if isinstance(direction, str):
                key = direction.strip().lower()
                if key not in ("x", "y", "z"):
                    raise ValueError("Ground motion direction must be x, y or z")
                direction = "xyz".index(key)
            wave, scale = spec if isinstance(spec, (tuple, list)) else (spec, 1.0)
            # Told apart by what they can do: the core modules are importable
            # under two names (classes.wave and wave), so a class check can fail.
            if not hasattr(wave, "sample"):
                fname = str(wave)
                if not os.path.isabs(fname):
                    fname = os.path.join(base_dir, fname)
                wave = read_ground_motion(fname)
            resolved[int(direction)] = (wave, float(scale))
        if not resolved:
            raise ValueError(
                "No ground motion: add a WAVE record or pass --wave x=file.acc"
            )

        if damping is None and settings is not None:
            damping = settings.damping
        if damping is not None and not hasattr(damping, "max_mode"):
            damping = DampingSpec(DAMPING_STIFFNESS, float(damping))
        if dt is None and settings is not None:
            dt = settings.dt
        if duration is None and settings is not None:
            duration = settings.duration
        if snapshot_dt is None and settings is not None:
            snapshot_dt = settings.snapshot_dt
        if out_nodes is None:
            out_nodes = settings.out_nodes if settings is not None else []
        if out_elems is None:
            out_elems = settings.out_elems if settings is not None else []
        if out_walls is None:
            out_walls = settings.out_walls if settings is not None else []

        if levels is None:
            levels = settings.levels if settings is not None and settings.levels else None
        if levels is None:
            levels = _project_story_levels(mdl)

        if isinstance(mass_load_cases, str):
            if mass_load_cases != "auto":
                raise ValueError("mass_load_cases must be 'auto', a dict or None")
            mass_load_cases, notes = resolve_mass_load_cases(mdl)
            if not mass_load_cases and getattr(mdl, "nmass", None):
                notes = []

        if static_load_cases is None:
            static_load_cases = dict(settings.static_load_cases) if settings is not None else {}
        if isinstance(static_load_cases, str):
            key = static_load_cases.strip().lower()
            if key == "mass":
                static_load_cases = dict(mass_load_cases or {})
            elif key in ("none", ""):
                static_load_cases = {}
            else:
                raise ValueError("static_load_cases must be 'mass', 'none', a dict or None")
        if static_load_cases and any(e.forces is None for e in mdl.elms):
            # The static forces to combine come from the ordinary static solve.
            Solve(mdl)

        from classes.nlsystem import has_nonlinear_springs
        if nonlinear is None:
            nonlinear = has_nonlinear_springs(mdl)
        if pdelta is None:
            pdelta = bool(settings.pdelta) if settings is not None and settings.pdelta is not None else False
        if tangent_damping is None:
            tangent_damping = bool(settings.tangent_damping) \
                if settings is not None and settings.tangent_damping is not None else False
        if nonlinear:
            from classes.nldynamic import NonlinearDynamicSolve
            NonlinearDynamicSolve(
                mdl, resolved, dt, duration, damping, mass_load_cases, vertical,
                out_nodes, out_elems, snapshot_dt, levels,
                out_walls, static_load_cases, snapshot_forces,
                pdelta, tangent_damping,
            )
        else:
            if pdelta:
                notes = notes + ["The P-Delta effect is part of the nonlinear analysis only: ignored"]
            DynamicSolve(
                mdl, resolved, dt, duration, damping, mass_load_cases, vertical,
                out_nodes, out_elems, snapshot_dt, levels,
                out_walls, static_load_cases, snapshot_forces,
            )
    except Exception as ex:
        raise StbSolveError(str(ex))

    mdl.dynamic.warnings = notes + list(mdl.dynamic.warnings)
    return mdl.dynamic


def pushover_model(mdl, static_load_cases=None, lateral_load_cases=None, control=None,
                   target=None, steps=None, node=None, direction=None, pdelta=None,
                   levels=None):
    """Run the load increment (pushover) analysis; the result is ``mdl.pushover``.

    Arguments left as None are taken from the model's PUSH, PSTA and PLAT
    records.
    static_load_cases: {load case: factor} put on first (the long-term loads).
    lateral_load_cases: {load case: factor} multiplied by the load factor.
    control: "load" (raise the load factor to ``target``) or "disp" (move
        ``node`` by ``target`` metres in ``direction``); also 0 / 1.
    steps: number of increments.
    node, direction: the node and direction (0, 1, 2 or "x", "y", "z") whose
        displacement is reported and, with displacement control, prescribed.
        Default: the lowest-numbered node at the top, in the direction of the
        lateral loads.
    pdelta: include the P-Delta effect of the axial forces under the initial
        loads.
    levels: floor elevations [m] for the level table; None takes the DLVL
        record, else the storeys of the project file next to the model.
    The nonlinear springs are those of the SKEL, NLEJ, NLAX and NLWW records.
    The model is solved statically first if it has not been.
    """

    from classes.pushover import (
        PushoverSolve, CONTROL_LOAD, CONTROL_DISP, DEFAULT_STEPS,
    )

    settings = getattr(mdl, "push", None)
    try:
        if static_load_cases is None:
            static_load_cases = dict(settings.static_load_cases) if settings is not None else {}
        if lateral_load_cases is None:
            lateral_load_cases = dict(settings.lateral_load_cases) if settings is not None else {}
        if control is None:
            control = settings.control if settings is not None and settings.control is not None \
                else CONTROL_LOAD
        if isinstance(control, str):
            key = control.strip().lower()
            if key in ("load", "0"):
                control = CONTROL_LOAD
            elif key in ("disp", "displacement", "1"):
                control = CONTROL_DISP
            else:
                raise ValueError("control must be 'load' or 'disp'")
        if target is None and settings is not None and settings.control == control:
            target = settings.target
        if steps is None:
            steps = settings.steps if settings is not None and settings.steps else DEFAULT_STEPS
        if node is None and settings is not None:
            node = settings.node
        if direction is None and settings is not None:
            direction = settings.direction
        if isinstance(direction, str):
            key = direction.strip().lower()
            if key not in ("x", "y", "z"):
                raise ValueError("direction must be x, y or z")
            direction = "xyz".index(key)
        if pdelta is None:
            pdelta = bool(settings.pdelta) if settings is not None and settings.pdelta is not None \
                else False

        if levels is None:
            dyna = getattr(mdl, "dyna", None)
            levels = dyna.levels if dyna is not None and dyna.levels else None
        if levels is None:
            levels = _project_story_levels(mdl)

        if any(e.forces is None for e in mdl.elms):
            Solve(mdl)

        PushoverSolve(
            mdl, static_load_cases, lateral_load_cases, control, target, steps,
            node, direction, pdelta, levels,
        )
    except Exception as ex:
        raise StbSolveError(str(ex))

    return mdl.pushover


def format_pushover_results(mdl, step=None):
    """Format the pushover result as text (the .psh file)."""

    from classes.pushover import FormatPushoverResults

    try:
        return FormatPushoverResults(mdl, step)
    except ValueError as ex:
        raise StbSolveError(str(ex))


def format_dynamic_results(mdl, histories=True):
    """Format the time-history result as text (the .dyn file)."""

    from classes.dynamic import FormatDynamicResults

    return FormatDynamicResults(mdl, histories)


def format_modal_results(mdl):
    """Format the eigenvalue analysis result as text (the .eig file)."""

    from classes.modal import FormatModalResults

    return FormatModalResults(mdl)


def format_results(mdl):
    """Format analysis results as text (same layout as the GUI output pane)."""

    return RegisterResultData(mdl)


def run_from_lines(lines, filepath=None, stability="error"):
    """Parse, solve, and format results from a list of input lines."""

    mdl = parse_input(lines)

    if filepath != None:
        mdl.filepath = filepath

    solve_model(mdl, stability=stability)
    txt = format_results(mdl)

    return mdl, txt


def run_from_file(input_path, output_path=None, stability="error"):
    """Read an input file, run analysis, optionally write the result file."""

    lines = read_input_file(input_path)
    mdl, txt = run_from_lines(lines, filepath=input_path, stability=stability)

    if output_path != None:
        f = open(output_path, "w")
        f.write(txt)
        f.close()

    return mdl, txt
