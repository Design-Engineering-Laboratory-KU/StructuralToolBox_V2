import importlib.util
import logging
import os
import signal
import socket
import threading
import time
from typing import Optional

from stb_gui.browser import open_gui_browser
from stb_gui.file_dialog import choose_dat_file


def _invalidate_caches(full):
    from stb_gui.model_session import invalidate_model_session
    from stb_loads.equilibrium import invalidate_solved_model_cache

    invalidate_model_session(full)
    invalidate_solved_model_cache(full)


def _open_browser_when_ready(host, port, url, timeout_s=20.0):
    """Open the GUI window after the HTTP port is accepting connections."""

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if _port_is_open(host, port):
            try:
                open_gui_browser(url)
            except Exception:
                pass
            _watch_native_app()
            return
        time.sleep(0.05)


def _watch_native_app():
    """Stop the server when the Structural Toolbox app (macOS) it opened exits.

    The page asks the server to stop when it is closed, but a web view that is
    torn down with its window does not always deliver that request, and the
    heartbeat timeout is long. The exit of the app is a sure sign.
    """

    try:
        from stb_gui.browser import native_app_process
        process = native_app_process()
    except Exception:
        process = None
    if process is None or not _GUI_WATCH_CLIENT:
        return

    def _wait():
        process.wait()
        # An app that never showed the page (failed to start) is left to the
        # first-heartbeat watchdog, so that its error can still be read here.
        if _GUI_WATCH_CLIENT and _GUI_LAST_HEARTBEAT is not None:
            _terminate_gui_server()

    threading.Thread(target=_wait, daemon=True, name="stb-gui-app-watch").start()

_STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

_GUI_WATCH_CLIENT = False
_GUI_LAST_HEARTBEAT = None
_GUI_WATCHDOG_STARTED = False
_GUI_HEARTBEAT_INTERVAL = 4.0
# Background browser tabs throttle timers; keep a generous margin when enabled.
_GUI_HEARTBEAT_TIMEOUT = 120.0
# Without a console nobody can stop a server whose GUI window never connected
# (browser failed to start, window closed while loading). Give up after this.
_GUI_FIRST_HEARTBEAT_TIMEOUT = 180.0
_GUI_EXPECT_CLIENT = False
_GUI_STARTED_AT = time.time()


def _terminate_gui_server():
    print("\nStructural Toolbox: server stopped.")
    if os.name == "nt":
        os._exit(0)
    os.kill(os.getpid(), signal.SIGINT)


def _start_gui_client_watchdog():
    global _GUI_WATCHDOG_STARTED
    if _GUI_WATCHDOG_STARTED or not _GUI_WATCH_CLIENT:
        return
    _GUI_WATCHDOG_STARTED = True

    def _loop():
        while True:
            time.sleep(_GUI_HEARTBEAT_INTERVAL)
            if not _GUI_WATCH_CLIENT:
                continue
            last = _GUI_LAST_HEARTBEAT
            if last is None:
                if _GUI_EXPECT_CLIENT and time.time() - _GUI_STARTED_AT > _GUI_FIRST_HEARTBEAT_TIMEOUT:
                    print("Structural Toolbox: no GUI window connected; stopping.")
                    _terminate_gui_server()
                continue
            if time.time() - last > _GUI_HEARTBEAT_TIMEOUT:
                _terminate_gui_server()

    threading.Thread(target=_loop, daemon=True, name="stb-gui-watchdog").start()


def create_app(default_model=None, watch_client=False, exit_with_browser=None):
    global _GUI_WATCH_CLIENT
    if exit_with_browser is None:
        exit_with_browser = watch_client
    _GUI_WATCH_CLIENT = bool(exit_with_browser)
    from stb_gui.model_json import (
        create_new_model_file,
        list_model_files,
        load_input_text,
        load_model_dict,
        load_results_text,
        model_display_path,
        normalize_model_relpath,
        project_root,
        register_external_model_path,
        resolve_model_path,
    )
    from stb_gui import model_json as _model_json
    default_model = normalize_model_relpath(default_model)
    try:
        from fastapi import FastAPI, HTTPException, Query, Body
        from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
    except ImportError:
        raise ImportError(
            "Structural Toolbox GUI requires fastapi and uvicorn. "
            "Install with: pip install -e \".[gui]\""
        )

    from stb_engine.version import __version__ as stb_version

    app = FastAPI(title="Structural Toolbox", version=stb_version)

    def _raise_os_error(ex: OSError) -> None:
        msg = str(ex)
        status = 404 if "Project file not found" in msg else 500
        raise HTTPException(status_code=status, detail=msg)

    @app.on_event("startup")
    def _on_startup():
        _start_gui_client_watchdog()

    try:
        from fastapi.middleware.cors import CORSMiddleware

        app.add_middleware(
            CORSMiddleware,
            allow_origins=["*"],
            allow_methods=["*"],
            allow_headers=["*"],
        )
    except ImportError:
        pass

    @app.get("/")
    def index():
        # The window's title bar shows the page title: give it the version from
        # the start (the macOS app reads the title once, when the page loads).
        with open(os.path.join(_STATIC_DIR, "index.html"), encoding="utf-8") as handle:
            html = handle.read()
        html = html.replace(
            "<title>Structural Toolbox</title>",
            "<title>Structural Toolbox v{0}</title>".format(stb_version), 1)
        return HTMLResponse(html, headers={"Cache-Control": "no-cache, must-revalidate"})

    @app.get("/static/{asset_path:path}")
    def static_asset(asset_path: str):
        full = os.path.normpath(os.path.join(_STATIC_DIR, asset_path))
        static_root = os.path.realpath(_STATIC_DIR)
        if not os.path.realpath(full).startswith(static_root + os.sep):
            raise HTTPException(status_code=404, detail="Not found")
        if not os.path.isfile(full):
            raise HTTPException(status_code=404, detail="Not found")
        cache = (
            "public, max-age=31536000, immutable"
            if asset_path.replace("\\", "/").startswith("vendor/")
            else "no-cache, must-revalidate"
        )
        return FileResponse(full, headers={"Cache-Control": cache})

    @app.get("/api/models")
    def api_models():
        models = list_model_files()
        return JSONResponse({"models": models, "default": default_model})

    @app.get("/api/model")
    def api_model(
        path: str = Query(..., description="Relative path under project root"),
        solve: int = Query(0, description="1 to run analysis and include displacements"),
    ):
        try:
            resolve_model_path(path)
            data = load_model_dict(path, solve=(solve == 1), quiet=True)
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex))
        return JSONResponse(data)

    @app.get("/api/results")
    def api_results(
        path: str = Query(..., description="Relative path under project root"),
    ):
        try:
            resolve_model_path(path)
            txt = load_results_text(path, quiet=True)
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex))
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse(txt, media_type="text/plain; charset=utf-8")

    @app.get("/api/modal")
    def api_modal(
        path: str = Query(..., description="Relative path under project root"),
        modes: int = Query(6, description="Number of modes"),
        mass_lc: str = Query("auto", description="auto, none, or '1,3:0.5'"),
        vertical: int = Query(0, description="1 to put mass on Z too"),
    ):
        from stb_gui.modal_view import build_modal_view

        try:
            data = build_modal_view(path, modes=modes, mass_lc=mass_lc, vertical=(vertical == 1))
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex))
        return JSONResponse(data)

    @app.get("/api/dynamic/defaults")
    def api_dynamic_defaults(
        path: str = Query(..., description="Relative path under project root"),
    ):
        from stb_gui.dynamic_view import dynamic_defaults

        try:
            return JSONResponse(dynamic_defaults(path))
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex))

    @app.get("/api/dynamic")
    def api_dynamic(
        path: str = Query(..., description="Relative path under project root"),
        wx: str = Query("", description=".acc file for X, relative to the model"),
        wy: str = Query("", description=".acc file for Y"),
        wz: str = Query("", description=".acc file for Z"),
        sx: float = Query(1.0, description="Scale of the X ground motion"),
        sy: float = Query(1.0),
        sz: float = Query(1.0),
        dt: Optional[float] = Query(None, description="Time step [s]"),
        duration: Optional[float] = Query(None, description="Duration [s]"),
        dtype: int = Query(1, description="Damping: 0 none, 1 stiffness, 2 Rayleigh"),
        h1: float = Query(0.05),
        h2: Optional[float] = Query(None),
        mode1: int = Query(1),
        mode2: int = Query(2),
        node: Optional[int] = Query(None, description="Node whose history is returned"),
        mass_lc: str = Query("auto"),
        static_lc: str = Query("", description="Static load cases added to the member forces"),
        linear: int = Query(0, description="1 = keep the nonlinear springs elastic"),
        pdelta: int = Query(0, description="1 = P-Delta effect (nonlinear analysis)"),
        kdamp: int = Query(0, description="1 = damping follows the tangent stiffness"),
    ):
        from stb_gui.dynamic_view import build_dynamic_view

        try:
            for name, value in (("dt", dt), ("duration", duration)):
                if value is not None and not value > 0.0:
                    raise ValueError(name + " must be positive")
            data = build_dynamic_view(
                path, [(wx, sx), (wy, sy), (wz, sz)], dt=dt, duration=duration,
                damping_type=dtype, h1=h1, h2=h2, mode1=mode1, mode2=mode2,
                node=node, mass_lc=mass_lc, static_lc=static_lc,
                linear=(linear == 1), pdelta=(pdelta == 1), tangent_damping=(kdamp == 1),
            )
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex))
        return JSONResponse(data)

    @app.get("/api/dynamic/forces")
    def api_dynamic_forces(
        key: str = Query(..., description="key of the last run"),
        component: str = Query(..., description="N, Qy, Qz, My or Mz"),
    ):
        from fastapi.responses import Response
        from stb_gui.dynamic_view import last_result_forces

        try:
            data = last_result_forces(key, component)
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex))
        if data is None:
            raise HTTPException(status_code=404, detail="Result is gone; run the analysis again")
        return Response(data, media_type="application/octet-stream")

    @app.get("/api/dynamic/text")
    def api_dynamic_text(key: str = Query(..., description="key of the last run")):
        from stb_gui.dynamic_view import last_result_text

        txt = last_result_text(key)
        if txt is None:
            raise HTTPException(status_code=404, detail="Result is gone; run the analysis again")
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse(txt, media_type="text/plain; charset=utf-8")

    @app.get("/api/pushover/defaults")
    def api_pushover_defaults(
        path: str = Query(..., description="Relative path under project root"),
    ):
        from stb_gui.pushover_view import pushover_defaults

        try:
            return JSONResponse(pushover_defaults(path))
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex))

    @app.get("/api/pushover")
    def api_pushover(
        path: str = Query(..., description="Relative path under project root"),
        static_lc: str = Query("", description="Load cases put on first, e.g. 0,1:0.5"),
        lateral_lc: str = Query("", description="Load cases multiplied by the load factor"),
        control: int = Query(1, description="0 load control, 1 displacement control"),
        target: Optional[float] = Query(None, description="Load factor, or displacement in mm"),
        steps: int = Query(50, description="Number of increments"),
        node: Optional[int] = Query(None, description="Control node"),
        direction: str = Query("", description="x, y or z; empty = that of the lateral loads"),
        pdelta: int = Query(0, description="1 = include the P-Delta effect"),
    ):
        from stb_gui.pushover_view import build_pushover_view

        try:
            if control not in (0, 1):
                raise ValueError("control must be 0 or 1")
            if steps < 1 or steps > 5000:
                raise ValueError("steps must be between 1 and 5000")
            if direction.strip().lower() not in ("", "x", "y", "z"):
                raise ValueError("direction must be x, y or z")
            data = build_pushover_view(
                path, static_lc=static_lc, lateral_lc=lateral_lc, control=control,
                target=target, steps=steps, node=node, direction=direction.strip().lower(),
                pdelta=(pdelta == 1),
            )
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex))
        return JSONResponse(data)

    @app.get("/api/pushover/forces")
    def api_pushover_forces(
        key: str = Query(..., description="key of the last run"),
        component: str = Query(..., description="N, Qy, Qz, My or Mz"),
    ):
        from fastapi.responses import Response
        from stb_gui.pushover_view import last_result_forces

        try:
            data = last_result_forces(key, component)
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex))
        if data is None:
            raise HTTPException(status_code=404, detail="Result is gone; run the analysis again")
        return Response(data, media_type="application/octet-stream")

    @app.get("/api/pushover/text")
    def api_pushover_text(
        key: str = Query(..., description="key of the last run"),
        step: Optional[int] = Query(None, description="Step to write (default: the last)"),
    ):
        from stb_gui.pushover_view import last_result_text

        try:
            txt = last_result_text(key, step)
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex))
        if txt is None:
            raise HTTPException(status_code=404, detail="Result is gone; run the analysis again")
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse(txt, media_type="text/plain; charset=utf-8")

    @app.get("/api/input")
    def api_input(
        path: str = Query(..., description="Relative path under project root"),
    ):
        try:
            resolve_model_path(path)
            txt = load_input_text(path)
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex))
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse(txt, media_type="text/plain; charset=utf-8")

    @app.put("/api/input")
    def api_input_save(
        path: str = Query(..., description="Relative path under project root"),
        text: str = Body(..., embed=True, description="Input file content"),
    ):
        try:
            from stb_gui.dat_format_headers import prepare_dat_text_for_write, write_dat_text

            full = resolve_model_path(path)
            current = load_input_text(path)
            normalized = prepare_dat_text_for_write(text)
            if prepare_dat_text_for_write(current) == normalized:
                return JSONResponse({
                    "ok": True,
                    "path": normalize_model_relpath(path),
                    "changed": False,
                })
            write_dat_text(full, text)
            _invalidate_caches(full)
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex))
        except OSError as ex:
            raise HTTPException(status_code=500, detail=str(ex))
        return JSONResponse({
            "ok": True,
            "path": normalize_model_relpath(path),
            "changed": True,
        })

    @app.post("/api/model/edit")
    def api_model_edit(
        path: str = Query(..., description="Relative path under project root"),
        body: dict = Body(..., description="Edit action payload"),
    ):
        try:
            from stb_gui.dat_edit import apply_edit_action, validate_dat_text
            from stb_gui.dat_format_headers import write_dat_text

            full = resolve_model_path(path)
            text = load_input_text(path)
            new_text, warnings = apply_edit_action(text, body)
            validate_dat_text(new_text)
            write_dat_text(full, new_text)
            _invalidate_caches(full)
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex))
        except OSError as ex:
            raise HTTPException(status_code=500, detail=str(ex))
        return JSONResponse({
            "ok": True,
            "path": normalize_model_relpath(path),
            "warnings": warnings,
            "element_ids": body.get("element_ids") or [],
            "action": body.get("action"),
        })

    @app.get("/api/model/ejnt-lines")
    def api_model_ejnt_lines(
        path: str = Query(..., description="Relative path under project root"),
        element_ids: str = Query(..., description="Comma-separated element ids"),
    ):
        try:
            from stb_gui.dat_edit import ejnt_lines_for_elements
            from stb_gui.input_format import EJNT_EDITOR_HEADER

            resolve_model_path(path)
            ids = [int(x.strip()) for x in element_ids.split(",") if x.strip()]
            text = load_input_text(path)
            rows = ejnt_lines_for_elements(text, ids)
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex))
        return JSONResponse({
            "path": normalize_model_relpath(path),
            "header": EJNT_EDITOR_HEADER,
            "lines": rows,
        })

    if importlib.util.find_spec("stb_gui.full_routes") is not None:
        importlib.import_module("stb_gui.full_routes").register(
            app, resolve_model_path, _raise_os_error, _invalidate_caches
        )

    @app.post("/api/model/new")
    def api_model_new(body: dict | None = Body(None)):
        mode = (body or {}).get("mode", "advanced")
        try:
            rel, text = create_new_model_file(mode)
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex))
        except OSError as ex:
            raise HTTPException(status_code=500, detail=str(ex))
        return JSONResponse({"ok": True, "path": rel, "text": text})

    @app.post("/api/model/open")
    def api_model_open(body: dict | None = Body(None)):
        """Show the OS open-file dialog on this computer; the chosen .dat is opened in place."""

        from stb_gui.file_dialog import DialogBusy

        if not _model_json.ALLOW_EXTERNAL_MODELS:
            raise HTTPException(status_code=501, detail="File dialog is available only on this computer")
        start = (body or {}).get("start")
        initial_dir = None
        if start:
            try:
                initial_dir = os.path.dirname(resolve_model_path(start))
            except ValueError:
                initial_dir = None
        if initial_dir is None:
            initial_dir = os.path.join(project_root(), "data")
        try:
            selected = choose_dat_file(initial_dir)
            if selected is None:
                return JSONResponse({"ok": False, "cancelled": True})
            path = register_external_model_path(selected)
        except DialogBusy as ex:
            raise HTTPException(status_code=409, detail=str(ex))
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex))
        except RuntimeError as ex:
            raise HTTPException(status_code=503, detail=str(ex))
        except OSError as ex:
            raise HTTPException(status_code=500, detail=str(ex))
        return JSONResponse({"ok": True, "path": model_display_path(path)})

    @app.get("/api/version")
    def api_version():
        return JSONResponse({"version": stb_version})

    @app.get("/api/gui-config")
    def api_gui_config():
        return JSONResponse({"exit_with_browser": _GUI_WATCH_CLIENT})

    @app.post("/api/heartbeat")
    def api_heartbeat():
        global _GUI_LAST_HEARTBEAT
        _GUI_LAST_HEARTBEAT = time.time()
        return JSONResponse({"ok": True})

    @app.post("/api/shutdown")
    def api_shutdown():
        def _stop_server():
            _terminate_gui_server()

        threading.Timer(0.3, _stop_server).start()
        return JSONResponse({"ok": True})

    return app


def gui_open_url(host, port):
    return "http://{0}:{1}/".format(host, port)


def _is_loopback_host(host):
    name = str(host or "").strip().lower()
    return name in ("127.0.0.1", "localhost", "::1", "[::1]") or name.startswith("127.")


def _console_address(host, port, url, open_browser):
    # Editors such as Cursor / VS Code open URLs printed in their terminal in a
    # built-in browser pane, duplicating the standalone GUI window.
    if open_browser:
        return "{0} port {1}".format(host, port)
    return url


class _HideStartupUrlFilter(logging.Filter):
    def filter(self, record):
        return not str(record.msg).startswith("Uvicorn running on")


def _port_is_open(host, port):
    try:
        with socket.create_connection((host, port), timeout=0.3):
            return True
    except OSError:
        return False


def run_server(
    host="127.0.0.1",
    port=8765,
    default_model=None,
    open_browser=True,
    log_file=None,
    exit_with_browser=True,
):
    from stb_gui.model_json import project_root

    url = gui_open_url(host, port)
    address = _console_address(host, port, url, open_browser)

    if _port_is_open(host, port):
        print("Structural Toolbox: already running at {0}".format(address))
        print("  project root: {0}".format(project_root()))
        print("  Opening a new GUI window for it. To stop that server, close its GUI window.")
        if open_browser:
            try:
                open_gui_browser(url)
            except Exception:
                pass
        return "already_running"

    global _GUI_EXPECT_CLIENT, _GUI_STARTED_AT
    _GUI_EXPECT_CLIENT = bool(open_browser and exit_with_browser)
    _GUI_STARTED_AT = time.time()

    if open_browser:
        threading.Thread(
            target=_open_browser_when_ready,
            args=(host, port, url),
            daemon=True,
            name="stb-gui-browser",
        ).start()

    try:
        import uvicorn
    except ImportError:
        raise ImportError(
            "Structural Toolbox GUI requires uvicorn. "
            "Install with: pip install -e \".[gui]\""
        )

    from stb_gui.model_json import set_external_models_allowed

    # Files outside the install folder are opened in place only for a local GUI.
    set_external_models_allowed(_is_loopback_host(host))
    app = create_app(default_model=default_model, exit_with_browser=exit_with_browser)

    print("Structural Toolbox: {0}".format(address))
    print("  project root: {0}".format(project_root()))
    try:
        from stb_engine import runtime

        print("  {0}".format(runtime.summary_line()))
    except ImportError:
        pass
    from stb_gui.applog import log_path as _console_log_path

    if _console_log_path():
        print("  Log file: {0}".format(_console_log_path()))
        print("  Close the GUI window to stop the server.")
    else:
        print("  Close the GUI window or press Ctrl+C here to stop the server.")
    if not exit_with_browser:
        print("  (--no-exit-with-browser: server keeps running after the browser tab closes.)")
    if log_file:
        print("  Log file: {0}".format(os.path.abspath(log_file)))

    log_config = None
    if log_file:
        log_path = os.path.abspath(log_file)
        log_config = {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {
                "default": {
                    "format": "%(asctime)s %(levelname)s %(message)s",
                },
            },
            "handlers": {
                "file": {
                    "class": "logging.FileHandler",
                    "filename": log_path,
                    "encoding": "utf-8",
                    "formatter": "default",
                },
                "console": {
                    "class": "logging.StreamHandler",
                    "formatter": "default",
                },
            },
            "loggers": {
                "uvicorn": {"handlers": ["file", "console"], "level": "INFO"},
                "uvicorn.error": {"handlers": ["file", "console"], "level": "INFO"},
                "uvicorn.access": {"handlers": ["file", "console"], "level": "INFO"},
            },
        }

    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_level="info",
        log_config=log_config,
    )
    if open_browser:
        logging.getLogger("uvicorn.error").addFilter(_HideStartupUrlFilter())
    uvicorn.Server(config).run()
    return "stopped"
