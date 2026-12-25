import argparse
import importlib.util
import os
import sys

# Exit codes for scripts and Grasshopper wrappers.
EXIT_OK = 0
EXIT_INPUT = 1
EXIT_SOLVE = 2
EXIT_GUI_ALREADY = 10


def _ensure_project_root_on_path():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)


def _stb_version():
    _ensure_project_root_on_path()
    from stb_engine.version import __version__

    return __version__


def _stderr(msg):
    sys.stderr.write(msg)
    if not msg.endswith("\n"):
        sys.stderr.write("\n")


def _read_lines(path):
    if not os.path.isfile(path):
        raise IOError("Input file not found: " + path)

    f = open(path, "r", encoding="utf-8")
    lines = f.read().splitlines()
    f.close()
    return lines


def _solve_with_stdout_control(mdl, quiet):
    from stb_engine import solve_model

    if quiet:
        old_stdout = sys.stdout
        devnull = open(os.devnull, "w")
        sys.stdout = devnull
        try:
            solve_model(mdl)
        finally:
            sys.stdout.close()
            sys.stdout = old_stdout
    else:
        solve_model(mdl)


def cmd_version(args):
    print("stb " + _stb_version())
    return EXIT_OK


def cmd_doctor(args):
    _ensure_project_root_on_path()
    from stb_engine import runtime

    print("stb " + _stb_version())
    for line in runtime.describe():
        print("  " + line)

    missing = []
    print("  libraries:")
    names = ("numpy", "scipy", "shapely", "fastapi", "uvicorn", "httpx")
    if importlib.util.find_spec("stb_reports") is not None:
        names += ("reportlab", "pypdf")
    for name in names:
        try:
            mod = __import__(name)
        except ImportError:
            missing.append(name)
            print("    {0:<10} (missing)".format(name))
            continue
        print("    {0:<10} {1}".format(name, getattr(mod, "__version__", "?")))

    if missing:
        _stderr("Missing libraries: " + ", ".join(missing))
        _stderr("Re-run the first-time setup (Install_once) to repair the install.")
        return EXIT_INPUT

    if not runtime.is_bundled() and getattr(args, "require_bundled", False):
        _stderr("This is not the bundled Python of an installer-based install.")
        return EXIT_INPUT

    return EXIT_OK


def _warn_unknown_records(mdl):
    """Say which lines of the input were skipped because of their record name."""

    from classes.io import unknown_record_warnings

    for w in unknown_record_warnings(mdl):
        _stderr("Warning: " + w)


def cmd_validate(args):
    _ensure_project_root_on_path()
    from stb_engine import parse_input
    from stb_engine.errors import StbParseError

    try:
        lines = _read_lines(args.input)
        mdl = parse_input(lines)
    except IOError as ex:
        _stderr(str(ex))
        return EXIT_INPUT
    except StbParseError as ex:
        _stderr("Parse error: " + str(ex))
        return EXIT_INPUT

    _warn_unknown_records(mdl)

    if args.verbose:
        print("Input OK: " + args.input)
        print("  nodes:      " + str(len(mdl.nds)))
        print("  elements:   " + str(len(mdl.elms)))
        print("  materials:  " + str(len(mdl.mats)))
        print("  sections:   " + str(len(mdl.secs)))
        print("  load cases: " + str(mdl.lcs))

    return EXIT_OK


def cmd_solve(args):
    _ensure_project_root_on_path()
    from stb_engine import parse_input, format_results
    from stb_engine.errors import StbParseError, StbSolveError
    from stb_project import apply_project_load_combinations_to_dat, load_project_file

    try:
        input_path = os.path.abspath(args.input)
        project = None
        if input_path.lower().endswith(".json"):
            project = load_project_file(input_path)
            dat_path = project.dat_path
            if not os.path.isabs(dat_path):
                dat_path = os.path.join(os.path.dirname(input_path), dat_path)
            apply_project_load_combinations_to_dat(dat_path, project)
        else:
            dat_path = input_path

        lines = _read_lines(dat_path)
        mdl = parse_input(lines)
        mdl.filepath = dat_path
    except IOError as ex:
        _stderr(str(ex))
        return EXIT_INPUT
    except ValueError as ex:
        _stderr(str(ex))
        return EXIT_INPUT
    except StbParseError as ex:
        _stderr("Parse error: " + str(ex))
        return EXIT_INPUT

    _warn_unknown_records(mdl)

    try:
        _solve_with_stdout_control(mdl, args.quiet)
        txt = format_results(mdl)
    except StbSolveError as ex:
        _stderr("Analysis error: " + str(ex))
        return EXIT_SOLVE

    if args.verbose:
        print("Solved: " + dat_path)
        if project is not None and project.load_conditions.load_combinations:
            print("  project:    " + (project.source_path or "(loaded)"))
            print("  LCMB->dat:  " + str(len(project.load_conditions.load_combinations)))
        print("  load cases: " + str(mdl.lcs))
        print("  analysis:   " + str(mdl.date_analysis))

    if args.output != None:
        out_path = args.output
        out_dir = os.path.dirname(os.path.abspath(out_path))
        if out_dir != "" and not os.path.isdir(out_dir):
            os.makedirs(out_dir)
        f = open(out_path, "w")
        f.write(txt)
        f.close()
        if args.verbose:
            print("  written:    " + out_path)
    else:
        sys.stdout.write(txt)

    return EXIT_OK


def _parse_mass_load_cases(text):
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
        factors[int(lc)] = float(factor) if factor.strip() else 1.0
    return factors


def _parse_wave_args(values):
    """['x=file.acc', 'y=wave.acc:1.5'] -> {0: ('file.acc', 1.0), 1: (...)}."""

    waves = {}
    for value in values:
        key, sep, rest = str(value).partition("=")
        key = key.strip().lower()
        if not sep or key not in ("x", "y", "z") or not rest.strip():
            raise ValueError(value)
        fname, scale = rest.strip(), 1.0
        # A scale follows the last colon (a Windows drive letter has one too).
        head, colon, tail = rest.strip().rpartition(":")
        if colon and head:
            try:
                scale = float(tail)
                fname = head
            except ValueError:
                pass
        direction = "xyz".index(key)
        if direction in waves:
            raise ValueError(value)
        waves[direction] = (fname, scale)
    return waves


def cmd_dynamic(args):
    _ensure_project_root_on_path()
    from stb_engine import parse_input, dynamic_model, format_dynamic_results
    from stb_engine.errors import StbParseError, StbSolveError

    try:
        mass_load_cases = _parse_mass_load_cases(args.mass_lc)
    except ValueError:
        _stderr("Invalid --mass-lc: " + str(args.mass_lc))
        return EXIT_INPUT
    static_load_cases = None
    if args.static_lc is not None:
        try:
            text = args.static_lc.strip().lower()
            static_load_cases = "mass" if text == "mass" else _parse_mass_load_cases(text or "none")
            if static_load_cases == "auto":
                raise ValueError(text)
        except ValueError:
            _stderr("Invalid --static-lc (use e.g. 0,1:0.5, mass or none): " + str(args.static_lc))
            return EXIT_INPUT
    try:
        waves = _parse_wave_args(args.wave)
    except ValueError as ex:
        _stderr("Invalid --wave (use x=file.acc[:scale]): " + str(ex))
        return EXIT_INPUT
    for name, value in (("--dt", args.dt), ("--duration", args.duration)):
        if value is not None and not value > 0.0:
            _stderr(name + " must be positive")
            return EXIT_INPUT
    if args.damping is not None and args.damping < 0.0:
        _stderr("--damping must be zero or positive")
        return EXIT_INPUT
    levels = None
    if args.levels is not None:
        try:
            levels = [float(v) for v in args.levels.split(",") if v.strip() != ""]
        except ValueError:
            _stderr("Invalid --levels (use e.g. 3.0,6.0): " + str(args.levels))
            return EXIT_INPUT

    try:
        lines = _read_lines(args.input)
        mdl = parse_input(lines)
        mdl.filepath = os.path.abspath(args.input)
    except IOError as ex:
        _stderr(str(ex))
        return EXIT_INPUT
    except StbParseError as ex:
        _stderr("Parse error: " + str(ex))
        return EXIT_INPUT

    try:
        res = dynamic_model(
            mdl,
            # Paths typed on the command line are relative to where it runs.
            waves={d: (os.path.abspath(f), s) for d, (f, s) in waves.items()} or None,
            dt=args.dt,
            duration=args.duration,
            damping=args.damping,
            mass_load_cases=mass_load_cases,
            vertical=args.vertical,
            levels=levels,
            static_load_cases=static_load_cases,
            nonlinear=False if args.linear else None,
            pdelta=True if args.pdelta else None,
            tangent_damping=True if args.tangent_damping else None,
        )
        txt = format_dynamic_results(mdl, histories=not args.no_history)
    except StbSolveError as ex:
        _stderr("Analysis error: " + str(ex))
        return EXIT_SOLVE

    if not args.quiet:
        for w in res.warnings:
            _stderr("Warning: " + w)

    if args.verbose:
        print("Time-history analysis: " + args.input)
        print("  steps:      {0} x {1:g} s".format(res.num_steps, res.dt))
        print("  T1:         {0:.5f} s".format(res.modal.periods[0]))

    if args.output != None:
        out_path = args.output
        out_dir = os.path.dirname(os.path.abspath(out_path))
        if out_dir != "" and not os.path.isdir(out_dir):
            os.makedirs(out_dir)
        f = open(out_path, "w")
        f.write(txt)
        f.close()
        if args.verbose:
            print("  written:    " + out_path)
    else:
        sys.stdout.write(txt)

    return EXIT_OK


def cmd_pushover(args):
    _ensure_project_root_on_path()
    from stb_engine import parse_input, pushover_model, format_pushover_results
    from stb_engine.errors import StbParseError, StbSolveError

    cases = {}
    for name, text in (("--static-lc", args.static_lc), ("--lateral-lc", args.lateral_lc)):
        cases[name] = None
        if text is None:
            continue
        try:
            value = _parse_mass_load_cases(text.strip().lower() or "none")
            if value == "auto":
                raise ValueError(text)
            cases[name] = value
        except ValueError:
            _stderr("Invalid {0} (use e.g. 0,1:0.5): {1}".format(name, text))
            return EXIT_INPUT
    if args.steps is not None and args.steps < 1:
        _stderr("--steps must be 1 or more")
        return EXIT_INPUT
    if args.target is not None and args.target == 0.0:
        _stderr("--target must not be zero")
        return EXIT_INPUT
    levels = None
    if args.levels is not None:
        try:
            levels = [float(v) for v in args.levels.split(",") if v.strip() != ""]
        except ValueError:
            _stderr("Invalid --levels (use e.g. 3.0,6.0): " + str(args.levels))
            return EXIT_INPUT

    try:
        lines = _read_lines(args.input)
        mdl = parse_input(lines)
        mdl.filepath = os.path.abspath(args.input)
    except IOError as ex:
        _stderr(str(ex))
        return EXIT_INPUT
    except StbParseError as ex:
        _stderr("Parse error: " + str(ex))
        return EXIT_INPUT

    target = args.target
    control = args.control
    if target is not None:
        # The target of displacement control is typed in mm.
        settings = getattr(mdl, "push", None)
        by_disp = control == "disp" or (
            control is None and settings is not None and settings.control == 1)
        if by_disp:
            target = target * 1.0e-3

    try:
        res = pushover_model(
            mdl,
            static_load_cases=cases["--static-lc"],
            lateral_load_cases=cases["--lateral-lc"],
            control=control,
            target=target,
            steps=args.steps,
            node=args.node,
            direction=args.direction,
            pdelta=args.pdelta,
            levels=levels,
        )
        txt = format_pushover_results(mdl, step=args.step)
    except StbSolveError as ex:
        _stderr("Analysis error: " + str(ex))
        return EXIT_SOLVE

    if not args.quiet:
        for w in res.warnings:
            _stderr("Warning: " + w)

    if args.verbose:
        k = int(abs(res.load_factor).argmax())
        print("Pushover analysis: " + args.input)
        print("  steps:        {0}".format(res.num_steps))
        print("  springs:      {0} ({1} yielded)".format(
            len(res.springs), int((res.spring_segment[-1] > 0).sum()) if len(res.springs) else 0))
        print("  largest load factor: {0:.6g} at {1:.4g} mm (node {2}, {3})".format(
            res.load_factor[k], res.control_disp[k] * 1.0e3, res.control_node,
            "XYZ"[res.control_direction]))

    if args.output != None:
        out_path = args.output
        out_dir = os.path.dirname(os.path.abspath(out_path))
        if out_dir != "" and not os.path.isdir(out_dir):
            os.makedirs(out_dir)
        f = open(out_path, "w")
        f.write(txt)
        f.close()
        if args.verbose:
            print("  written:      " + out_path)
    else:
        sys.stdout.write(txt)

    return EXIT_OK


def cmd_modal(args):
    _ensure_project_root_on_path()
    from stb_engine import parse_input, modal_model, format_modal_results
    from stb_engine.errors import StbParseError, StbSolveError

    try:
        mass_load_cases = _parse_mass_load_cases(args.mass_lc)
    except ValueError:
        _stderr("Invalid --mass-lc: " + str(args.mass_lc))
        return EXIT_INPUT
    if args.modes < 1:
        _stderr("--modes must be 1 or more")
        return EXIT_INPUT

    try:
        lines = _read_lines(args.input)
        mdl = parse_input(lines)
        mdl.filepath = os.path.abspath(args.input)
    except IOError as ex:
        _stderr(str(ex))
        return EXIT_INPUT
    except StbParseError as ex:
        _stderr("Parse error: " + str(ex))
        return EXIT_INPUT

    try:
        res = modal_model(
            mdl,
            num_modes=args.modes,
            mass_load_cases=mass_load_cases,
            vertical=args.vertical,
        )
        txt = format_modal_results(mdl)
    except StbSolveError as ex:
        _stderr("Analysis error: " + str(ex))
        return EXIT_SOLVE

    if not args.quiet:
        for w in res.warnings:
            _stderr("Warning: " + w)

    if args.verbose:
        print("Eigenvalue analysis: " + args.input)
        print("  modes:      " + str(res.num_modes))
        print("  T1:         {0:.5f} s ({1:.5f} Hz)".format(res.periods[0], res.frequencies[0]))

    if args.output != None:
        out_path = args.output
        out_dir = os.path.dirname(os.path.abspath(out_path))
        if out_dir != "" and not os.path.isdir(out_dir):
            os.makedirs(out_dir)
        f = open(out_path, "w")
        f.write(txt)
        f.close()
        if args.verbose:
            print("  written:    " + out_path)
    else:
        sys.stdout.write(txt)

    return EXIT_OK


def cmd_gui(args):
    _ensure_project_root_on_path()
    # Launched without a console (pythonw.exe): send output to a log file.
    from stb_gui.applog import ensure_log_streams, log_path, show_error_dialog

    ensure_log_streams()
    no_console = log_path() is not None
    try:
        from stb_gui.server import run_server
    except ImportError as ex:
        _stderr(str(ex))
        _stderr("Install GUI extras: pip install -e \".[gui]\"")
        if no_console:
            show_error_dialog("必要なライブラリが見つかりません。初回セットアップを再実行してください。\n\n" + str(ex))
        return EXIT_INPUT

    try:
        result = run_server(
            host=args.host,
            port=args.port,
            open_browser=(not args.no_browser),
            log_file=getattr(args, "log_file", None),
            exit_with_browser=not getattr(args, "no_exit_with_browser", False),
        )
    except KeyboardInterrupt:
        return EXIT_OK
    except SystemExit as ex:
        # uvicorn exits with 1 when it cannot bind the port.
        if ex.code not in (None, 0) and no_console:
            show_error_dialog("サーバーを起動できませんでした（ポート {0} が使用中の可能性があります）。".format(args.port))
        raise
    except Exception as ex:
        import traceback

        traceback.print_exc()
        if no_console:
            show_error_dialog("サーバーの起動中にエラーが発生しました。\n\n" + str(ex))
        return EXIT_INPUT
    if result == "already_running":
        return EXIT_GUI_ALREADY
    return EXIT_OK


def _build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "-q", "--quiet",
        action="store_true",
        help="Suppress solver progress messages",
    )
    common.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Print extra status messages",
    )

    parser = argparse.ArgumentParser(
        prog="stb",
        description="Structural Toolbox — static analysis and browser GUI",
    )

    sub = parser.add_subparsers(dest="command")

    p_ver = sub.add_parser("version", parents=[common], help="Show version")
    p_ver.set_defaults(func=cmd_version)

    p_doc = sub.add_parser(
        "doctor",
        parents=[common],
        help="Show which Python and libraries this install uses",
    )
    p_doc.add_argument(
        "--require-bundled",
        action="store_true",
        help="Fail unless running on the bundled Python of an installer-based install",
    )
    p_doc.set_defaults(func=cmd_doctor)

    p_val = sub.add_parser(
        "validate",
        parents=[common],
        help="Parse input only (no analysis)",
    )
    p_val.add_argument("input", help="Input model file (.dat, .stb, ...)")
    p_val.set_defaults(func=cmd_validate)

    p_sol = sub.add_parser(
        "solve",
        parents=[common],
        help="Run static analysis",
    )
    p_sol.add_argument("input", help="Input model file")
    p_sol.add_argument(
        "-o", "--output",
        help="Output results file (.out; default: stdout)",
    )
    p_sol.set_defaults(func=cmd_solve)

    p_mod = sub.add_parser(
        "modal",
        parents=[common],
        help="Run eigenvalue analysis (natural periods and mode shapes)",
    )
    p_mod.add_argument("input", help="Input model file")
    p_mod.add_argument(
        "-o", "--output",
        help="Output results file (.eig; default: stdout)",
    )
    p_mod.add_argument(
        "-n", "--modes", type=int, default=6,
        help="Number of modes (default: 6)",
    )
    p_mod.add_argument(
        "--mass-lc", default="auto",
        help="Load cases whose vertical loads become mass: 'auto' "
             "(the project file's seismic weight cases, else LNME TYPE 1 "
             "and 3; default), 'none' (NMAS only) or a list "
             "such as '1,3:0.5' (load case[:factor])",
    )
    p_mod.add_argument(
        "--vertical", action="store_true",
        help="Put the mass on the vertical (Z) translation too",
    )
    p_mod.set_defaults(func=cmd_modal)

    p_dyn = sub.add_parser(
        "dynamic",
        parents=[common],
        help="Run time-history response analysis (ground acceleration input)",
    )
    p_dyn.add_argument("input", help="Input model file")
    p_dyn.add_argument(
        "-o", "--output",
        help="Output results file (.dyn; default: stdout)",
    )
    p_dyn.add_argument(
        "--wave", action="append", default=[], metavar="DIR=FILE[:SCALE]",
        help="Ground motion, e.g. x=elcentro.acc or y=wave.acc:1.5 "
             "(repeat for more directions; replaces the WAVE records)",
    )
    p_dyn.add_argument("--dt", type=float, help="Integration time step in s (default: DYNA record, else the wave's)")
    p_dyn.add_argument("--duration", type=float, help="Duration in s (default: DYNA record, else the longest wave)")
    p_dyn.add_argument(
        "--damping", type=float, metavar="H",
        help="Damping ratio for stiffness-proportional damping at the first "
             "mode (replaces the DAMP record)",
    )
    p_dyn.add_argument(
        "--mass-lc", default="auto",
        help="Load cases whose vertical loads become mass, as for 'modal'",
    )
    p_dyn.add_argument(
        "--vertical", action="store_true",
        help="Put the mass on the vertical (Z) translation too",
    )
    p_dyn.add_argument(
        "--levels", metavar="Z1,Z2,...",
        help="Floor elevations in m for the level response (storey shear and "
             "drift). Default: the DLVL record, else the project file's storeys",
    )
    p_dyn.add_argument(
        "--static-lc", metavar="LC[:FACTOR],...",
        help="Static load cases whose member forces are added to the force "
             "envelopes, e.g. 0,1:0.5; 'mass' = the load cases that define the "
             "mass; 'none' = none (default: the DSTA records)",
    )
    p_dyn.add_argument(
        "--linear", action="store_true",
        help="Keep the nonlinear springs (SKEL, NLEJ, NLAX, NLWW) elastic. "
             "Default: nonlinear when the model has such springs",
    )
    p_dyn.add_argument(
        "--pdelta", action="store_true",
        help="Nonlinear analysis: include the P-Delta effect of the axial "
             "forces under the static load cases (default: the DYNA record)",
    )
    p_dyn.add_argument(
        "--tangent-damping", action="store_true",
        help="Nonlinear analysis: the stiffness-proportional damping follows "
             "the tangent stiffness (default: the initial stiffness)",
    )
    p_dyn.add_argument(
        "--no-history", action="store_true",
        help="Write the maximum values only, without the time histories",
    )
    p_dyn.set_defaults(func=cmd_dynamic)

    p_psh = sub.add_parser(
        "pushover",
        parents=[common],
        help="Run static elasto-plastic (load increment) analysis",
    )
    p_psh.add_argument("input", help="Input model file")
    p_psh.add_argument("-o", "--output", help="Output results file (.psh; default: stdout)")
    p_psh.add_argument(
        "--static-lc", metavar="LC[:FACTOR],...",
        help="Load cases put on before the lateral loads, e.g. 0,1:0.5 "
             "(replaces the PSTA records; 'none' = none)",
    )
    p_psh.add_argument(
        "--lateral-lc", metavar="LC[:FACTOR],...",
        help="Load cases multiplied by the load factor (replaces the PLAT records)",
    )
    p_psh.add_argument(
        "--control", choices=["load", "disp"],
        help="load: raise the load factor to --target; disp: move the control "
             "node by --target mm (default: PUSH record, else load)",
    )
    p_psh.add_argument(
        "--target", type=float,
        help="Largest load factor (load control, default 1) or displacement in mm (disp control)",
    )
    p_psh.add_argument("--steps", type=int, help="Number of increments (default: PUSH record, else 50)")
    p_psh.add_argument("--node", type=int, help="Control node id (default: a node at the top)")
    p_psh.add_argument(
        "--direction", choices=["x", "y", "z"],
        help="Direction of the control displacement (default: that of the lateral loads)",
    )
    p_psh.add_argument(
        "--pdelta", action=argparse.BooleanOptionalAction, default=None,
        help="Include the P-Delta effect of the axial forces under the initial loads",
    )
    p_psh.add_argument(
        "--levels", metavar="Z1,Z2,...",
        help="Floor elevations in m for the level table (replaces the DLVL record)",
    )
    p_psh.add_argument(
        "--step", type=int,
        help="Step whose displacements, member forces and springs are written (default: the last)",
    )
    p_psh.set_defaults(func=cmd_pushover)

    if importlib.util.find_spec("stb_cli.full_commands") is not None:
        importlib.import_module("stb_cli.full_commands").register(sub, common)

    p_gui = sub.add_parser(
        "gui",
        parents=[common],
        help="Start Structural Toolbox in the browser",
    )
    p_gui.add_argument(
        "--host", default="127.0.0.1",
        help="Bind address (default: 127.0.0.1)",
    )
    p_gui.add_argument(
        "--port", type=int, default=8765,
        help="Port (default: 8765)",
    )
    p_gui.add_argument(
        "--no-browser", action="store_true",
        help="Do not open a browser",
    )
    p_gui.add_argument(
        "--log-file",
        default=None,
        help="Also write server logs to this file (debug)",
    )
    p_gui.add_argument(
        "--no-exit-with-browser",
        action="store_true",
        help="Keep the server running after the browser tab closes (default: stop with browser)",
    )
    p_gui.set_defaults(func=cmd_gui)

    return parser


def main(argv=None):
    if argv == None:
        argv = sys.argv[1:]

    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == None:
        parser.print_help()
        return EXIT_INPUT

    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
