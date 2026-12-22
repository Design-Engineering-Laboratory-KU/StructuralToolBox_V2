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
