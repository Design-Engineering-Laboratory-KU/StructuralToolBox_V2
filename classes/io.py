import datetime

from nd   import Nd, NMas
from dynamic import DampingSpec, DynamicSettings
from nlspring import Skeleton
from pushover import PushoverSettings, CONTROL_LOAD, CONTROL_DISP
from elm  import Elm1D
from ejnt import EJnt
from mat  import Mat
from sec  import Sec
from cons import Cons
from ld   import PLd, ELd, ALd, GLd, Lcase, Lcmb, diagram_wsegs, is_point_segment
from mdl  import Mdl
from axis import Axis
from plt  import Plt 
from diaphragm import (
    DiaphragmMaterial, DiaphragmRegion, DiaphragmPolygon, DiaphragmOpening,
    CSTMembrane3, DiaphragmConnection, DiaphragmLoad,
    TIMBER_FLOOR, TIMBER_ROOF, TIMBER_REFERENCE_DRIFT,
    DIAP_RIGID, DIAP_FLEXIBLE,
    DIAP_SRC_DMAT, DIAP_SRC_TIMBER_FLOOR, DIAP_SRC_TIMBER_ROOF,
    make_timber_diaphragm_material,
    diap_type_from_code, diap_src_from_code,
    dcon_trgt_from_code, dcon_conn_from_code,
    dlod_type_from_code,
    ensure_diaphragm_dregs, collect_diaphragm_input_warnings,
)
from wood_wall import (
    WoodRatedWall,
    WOOD_WALL_MODEL_SHEAR_PANEL,
    WOOD_WALL_MODEL_ELEMENT,
    WWLL_LAYO_X,
    wwll_model_from_code, wwll_dir_from_code, wwll_layo_from_code,
)
import common
import numpy as np
from shell import (
    PlateMaterial, PlateSection, PlateLayer, ShellElem, SLd,
    face_stresses, layer_stresses, max_transverse_shear, principal_and_mises,
)
from dat_format import (
    SECTION_HEADERS, record_line, PMAT_FMTS, PLAY_FMTS,
)


def _mdl_items(value):
    return value if value is not None else []


def _clean_items(line):
    return [item.strip() for item in line.split(',')]


def _opt_val(items, idx, default=None):
    if len(items) <= idx or items[idx] == "":
        return default
    return items[idx]


def _opt_int(items, idx, default=None):
    v = _opt_val(items, idx)
    if v is None:
        return default
    return int(v)


def _opt_float(items, idx, default=None):
    v = _opt_val(items, idx)
    if v is None:
        return default
    return float(v)


def _lookup_index_error(by_id, id_value, label):
    try:
        return by_id[id_value]
    except KeyError:
        raise IndexError("{0} id not found: {1}".format(label, id_value)) from None


def _find_by_id(by_id, id_value, label):
    if id_value not in by_id:
        raise ValueError("{0} id not found: {1}".format(label, id_value))
    return by_id[id_value]


def _register_unique_id(by_id, id_value, record_type, obj):
    if id_value in by_id:
        raise ValueError("duplicate {0} id: {1}".format(record_type, id_value))
    by_id[id_value] = obj


def _next_dmat_id(dmats_by_id, used_ids):
    ids = list(dmats_by_id.keys()) + list(used_ids)
    return (max(ids) + 1) if ids else 1


def _wave_direction(value):
    text = str(value).strip().upper()
    if text in ("X", "Y", "Z"):
        return "XYZ".index(text)
    try:
        direction = int(text)
    except ValueError:
        direction = -1
    if direction not in (0, 1, 2):
        raise ValueError("WAVE DIR must be 0 (X), 1 (Y) or 2 (Z)")
    return direction


def _nonlinear_lines(_mdl):
    """Input echo of the SKEL, NLEJ, NLAX, NLWW, PUSH, PSTA and PLAT records."""

    lns = ""
    skels = getattr(_mdl, "skels", None) or {}
    if skels:
        lns += "# --- SKELETON CURVE(SKEL) ---\n"
        lns += "# SKEL,     ID,       NAME, HYST, SIDE,       F1,       A2,       F2,       A3, ...\n"
        for sid in sorted(skels):
            sk = skels[sid]
            vals = []
            for i, f in enumerate(sk.forces):
                vals.append("{0:>8g}".format(f * 1.0e-3))
                vals.append("{0:>8g}".format(sk.ratios[i]))
            lns += ", ".join(["SKEL", "{0:>6}".format(sk.id), "{0:>10}".format(sk.name),
                              "{0:>4}".format(sk.hyst), "{0:>4}".format(sk.side)] + vals) + "\n"
        lns += "\n"
    nlej = getattr(_mdl, "nlej", None) or []
    if nlej:
        lns += "# --- NONLINEAR MEMBER-END SPRING(NLEJ) ---\n"
        lns += "# NLEJ,   ELEM,    Ryi,    Rzi,    Ryj,    Rzj   (SKEL ids)\n"
        for eid, sids in nlej:
            lns += ", ".join(["NLEJ", "{0:>6}".format(eid)] +
                             ["{0:>6}".format("" if s is None else s) for s in sids]) + "\n"
        lns += "\n"
    for name, title, items in (("NLAX", "NONLINEAR AXIAL SPRING", getattr(_mdl, "nlax", None) or []),
                               ("NLWW", "NONLINEAR WALL SPRING", getattr(_mdl, "nlww", None) or [])):
        if items:
            lns += "# --- {0}({1}) ---\n".format(title, name)
            lns += "# {0},     ID,   SKEL\n".format(name)
            for oid, sid in items:
                lns += "{0}, {1:>6}, {2:>6}\n".format(name, oid, sid)
            lns += "\n"
    push = getattr(_mdl, "push", None)
    if push is not None and not push.is_empty():
        if push.control is not None:
            lns += "# --- PUSHOVER SETTINGS(PUSH) ---\n"
            lns += "# PUSH, CTRL,   TARGET,  STEPS,   NODE,  DIR, PDELTA\n"
            target = push.target
            if target is not None and push.control == CONTROL_DISP:
                target = target * 1.0e3
            vals = [push.control, target, push.steps, push.node, push.direction,
                    None if push.pdelta is None else int(push.pdelta)]
            lns += ", ".join(["PUSH"] + ["{0:>6}".format("" if v is None else v) for v in vals]) + "\n\n"
        for name, title, cases in (("PSTA", "INITIAL LOAD CASES", push.static_load_cases),
                                   ("PLAT", "LATERAL LOAD CASES", push.lateral_load_cases)):
            if cases:
                lns += "# --- PUSHOVER {0}({1}) ---\n".format(title, name)
                lns += "# {0},     LC,   FACTOR\n".format(name)
                for lc, factor in sorted(cases.items()):
                    lns += "{0}, {1:>6}, {2:>8}\n".format(name, lc, factor)
                lns += "\n"
    return lns


def _dynamic_settings_lines(dyna):
    """Input echo of the DYNA, DAMP, WAVE, DLVL, DSTA and DOUT records."""

    if dyna is None or dyna.is_empty():
        return ""

    def num(value, fmt):
        return fmt.format("" if value is None else value)

    lns = ""
    if dyna.dt is not None or dyna.duration is not None or dyna.snapshot_dt is not None \
            or dyna.pdelta is not None or dyna.tangent_damping is not None:
        lns += "# --- TIME HISTORY SETTINGS(DYNA) ---\n"
        lns += "#   PDELTA, KDAMP (nonlinear analysis): 1=P-DELTA EFFECT, 1=DAMPING FOLLOWS THE TANGENT STIFFNESS\n"
        lns += "# DYNA,       DT,     TEND,     SNAP, PDELTA,  KDAMP\n"
        lns += "#            (s)       (s)       (s)\n"
        lns += ", ".join(["DYNA"] + [num(v, "{0:>8}") for v in
                                    (dyna.dt, dyna.duration, dyna.snapshot_dt)]
                         + ["{0:>6}".format("" if v is None else int(v))
                            for v in (dyna.pdelta, dyna.tangent_damping)]) + "\n\n"
    if dyna.damping is not None:
        d = dyna.damping
        lns += "# --- DAMPING(DAMP) ---\n"
        lns += "#   TYPE: 0=NONE  1=STIFFNESS PROPORTIONAL  2=RAYLEIGH\n"
        lns += "# DAMP, TYPE,       H1,       H2,  MODE1,  MODE2,       T1,       T2\n"
        lns += ", ".join([
            "DAMP", "{0:>4}".format(d.type), "{0:>8}".format(d.h1), "{0:>8}".format(d.h2),
            "{0:>6}".format(d.mode1), "{0:>6}".format(d.mode2),
            num(d.t1, "{0:>8}"), num(d.t2, "{0:>8}"),
        ]) + "\n\n"
    if dyna.waves:
        lns += "# --- GROUND MOTION(WAVE) ---\n"
        lns += "#   DIR: 0=X  1=Y  2=Z\n"
        lns += "# WAVE,  DIR,                     FILE,    SCALE\n"
        for direction, fname, scale in dyna.waves:
            lns += ", ".join(["WAVE", "{0:>4}".format(direction),
                              "{0:>24}".format(fname), "{0:>8}".format(scale)]) + "\n"
        lns += "\n"
    if dyna.levels:
        lns += "# --- LEVELS FOR THE LEVEL RESPONSE(DLVL) ---\n"
        lns += "# DLVL, Z, Z, ...   (m)\n"
        lns += ", ".join(["DLVL"] + ["{0:>8}".format(z) for z in dyna.levels]) + "\n\n"
    if dyna.static_load_cases:
        lns += "# --- STATIC LOAD CASES TO COMBINE(DSTA) ---\n"
        lns += "# DSTA,     LC,   FACTOR\n"
        for lc, factor in sorted(dyna.static_load_cases.items()):
            lns += "DSTA, {0:>6}, {1:>8}\n".format(lc, factor)
        lns += "\n"
    if dyna.out_nodes or dyna.out_elems or dyna.out_walls:
        lns += "# --- TIME HISTORY OUTPUT(DOUT) ---\n"
        lns += "#   TYPE: 0=NODE  1=ELEMENT  2=WALL(WWLL)\n"
        for kind, ids in ((0, dyna.out_nodes), (1, dyna.out_elems), (2, dyna.out_walls)):
            if ids:
                lns += ", ".join(["DOUT", "{0:>4}".format(kind)] +
                                 ["{0:>6}".format(i) for i in ids]) + "\n"
        lns += "\n"
    return lns


# Start of the warning for a line whose record name is not part of the format.
UNKNOWN_RECORD_WARNING = "Unknown record"


def unknown_record_warnings(mdl):
    """The input warnings about lines that were skipped for their record name."""

    return [w for w in (getattr(mdl, "input_warnings", None) or [])
            if w.startswith(UNKNOWN_RECORD_WARNING)]


def ReadLines(_lns):

    nds   = []
    elms  = []
    ejnts = []
    mats  = []
    secs  = []
    cons  = []
    lds   = [] 
    nmass = []
    dyna = DynamicSettings()
    skels = {}
    nlej = []
    nlax = []
    nlww = []
    push = PushoverSettings()
    elds  = []
    alds  = []
    glds  = []
    axes  = []
    plts  = []
    lcases= []
    lcmbs = []
    dmats = []
    diaps = []
    dregs = []
    dopns = []
    dcons = []
    dloads = []
    wwalls = []
    wshears = []
    wwelems = []
    dmem_specs = []
    pmats_by_id = {}
    psec_specs = []
    play_specs = []
    shel_specs = []
    shel_by_id = {}
    slds = []
    nds_by_id = {}
    elms_by_id = {}
    mats_by_id = {}
    secs_by_id = {}
    dmats_by_id = {}
    diaps_by_id = {}
    dmem_by_id = {}
    auto_dmat_ids = set()
    input_warnings = []
    unknown_records = {}

    for i in range(len(_lns)):

        l = _lns[i]

        if l.startswith('#'): continue

        items = _clean_items(l)
        key = items[0].upper() if items and items[0] else ""

        if key == "MATE":

            id   =   int(items[1])
            name =   str(items[2]).strip()
            e    = float(items[3]) * 1e6  # [N/mm2] -> [N/m2] 
            g    = float(items[4]) * 1e6  # [N/mm2] -> [N/m2] 
            gm   = float(items[5]) * 1e3  # [kN/m3] -> [N/m3] 
            al   = float(items[6])
            fy   = float(items[7]) * 1e6  # [N/mm2] -> [N/m2] 

            mat_obj = Mat(id, name, e, g, gm, al, fy)
            _register_unique_id(mats_by_id, id, "MATE", mat_obj)
            mats.append(mat_obj)

        elif key == "DMAT":

            id    = int(items[1])
            name  = str(items[2]).strip()
            ex    = float(items[3]) * 1e6  # [N/mm2] -> [N/m2]
            ey    = float(items[4]) * 1e6  # [N/mm2] -> [N/m2]
            gxy   = float(items[5]) * 1e6  # [N/mm2] -> [N/m2]
            nuxy  = float(items[6])
            gamma = float(items[7]) * 1e3 if len(items) > 7 and items[7] != "" else 0.0
            alpha = float(items[8]) if len(items) > 8 and items[8] != "" else 0.0

            dmat_obj = DiaphragmMaterial(id, name, ex, ey, gxy, nuxy, gamma, alpha)
            _register_unique_id(dmats_by_id, id, "DMAT", dmat_obj)
            dmats.append(dmat_obj)

        elif key == "SECT":

            id   = int(items[1])
            name = str(items[2]).strip()
            mat  = _lookup_index_error(mats_by_id, int(items[3]), "MATE")
            type = int(items[4])
            dims = list(map(lambda d: float(d) * 1e-3, items[5:])) # [mm] -> [m]
            
            sec_obj = Sec(id, name, mat, type, dims)
            _register_unique_id(secs_by_id, id, "SECT", sec_obj)
            secs.append(sec_obj)

        elif key == "NODE":

            id =   int(items[1]) 
            x  = float(items[2]) # [m]
            y  = float(items[3]) # [m]
            z  = float(items[4]) # [m]

            nd_obj = Nd(id, x, y, z)
            _register_unique_id(nds_by_id, id, "NODE", nd_obj)
            nds.append(nd_obj)

        elif key == "ELEM":

            id  = int(items[1])
            n0  = _lookup_index_error(nds_by_id, int(items[2]), "NODE")
            n1  = _lookup_index_error(nds_by_id, int(items[3]), "NODE")
            sec = _lookup_index_error(secs_by_id, int(items[4]), "SECT")
            if len(items) > 5:
                theta = float(items[5])
            else:
                theta = 0.0

            elm_obj = Elm1D(id, n0, n1, sec, theta)
            _register_unique_id(elms_by_id, id, "ELEM", elm_obj)
            elms.append(elm_obj) 

        elif key == "EJNT":

            eid  = int(items[1])
            jnts: list[float | None] = [0.0] * 4

            #for i in range(12):
            for i in range(4):
                try:
                    jnts[i] = float(items[i+2]) * 1e3 # [kNm/rad] -> [kNm2/rad] or [kNm] -> [Nm]
                except ValueError:
                    jnts[i] = None  

            axial = tuple(
                None if v is None else v * 1e6  # [kN/mm] -> [N/m]
                for v in (_opt_float(items, 6), _opt_float(items, 7))
            )
            ejnts.append(EJnt(eid, jnts, axial))

        elif key == "DIAP":

            id   = int(items[1])
            name = str(items[2]).strip()
            dtype = diap_type_from_code(items[3])
            src = int(items[4])
            mag_raw = _opt_val(items, 5)
            thick_mm = _opt_float(items, 6)
            theta = _opt_float(items, 7, 0.0)
            reference_drift = _opt_float(items, 8, TIMBER_REFERENCE_DRIFT)
            hmax_mm = _opt_float(items, 9)
            hmax = hmax_mm * 1e-3 if hmax_mm is not None else None

            if src in [DIAP_SRC_TIMBER_FLOOR, DIAP_SRC_TIMBER_ROOF]:
                if mag_raw is None:
                    raise ValueError("DIAP timber source requires MAG/ID multiplier")
                source = diap_src_from_code(src)
                timber_multiplier = float(mag_raw)
                thick = thick_mm * 1e-3 if thick_mm is not None else 1.0
                mat_id = _next_dmat_id(dmats_by_id, auto_dmat_ids)
                auto_dmat_ids.add(mat_id)
                mat = make_timber_diaphragm_material(
                    mat_id, "{0}_{1}".format(name, source), source,
                    timber_multiplier, reference_drift, 0.0, thick
                )
                dmats_by_id[mat_id] = mat
                dmats.append(mat)
                diap_obj = DiaphragmRegion(
                    id, name, dtype, mat, thick, theta,
                    source, hmax, reference_drift, timber_multiplier
                )
                _register_unique_id(diaps_by_id, id, "DIAP", diap_obj)
                diaps.append(diap_obj)
                continue

            if src != DIAP_SRC_DMAT:
                raise ValueError("Unknown DIAP SRC code: {0}".format(src))

            if dtype in [DIAP_RIGID, DIAP_FLEXIBLE]:
                thick = thick_mm * 1e-3 if thick_mm is not None else None
                diap_obj = DiaphragmRegion(
                    id, name, dtype, None, thick, theta, "DMAT", hmax, None, None
                )
                _register_unique_id(diaps_by_id, id, "DIAP", diap_obj)
                diaps.append(diap_obj)
                continue

            if mag_raw is None:
                raise ValueError("DIAP DMAT source requires MAG/ID (DMAT id)")
            if thick_mm is None:
                raise ValueError("DIAP thickness is required")

            mat_id = int(mag_raw)
            thick = thick_mm * 1e-3
            mat = _find_by_id(dmats_by_id, mat_id, "DMAT")
            diap_obj = DiaphragmRegion(id, name, dtype, mat, thick, theta)
            _register_unique_id(diaps_by_id, id, "DIAP", diap_obj)
            diaps.append(diap_obj)

        elif key == "DREG":

            diap_id = int(items[1])
            node_ids = [int(v) for v in items[2:] if v != ""]
            dregs.append(DiaphragmPolygon(diap_id, node_ids))

        elif key == "DOPN":

            diap_id = int(items[1])
            node_ids = [int(v) for v in items[2:] if v != ""]
            dopns.append(DiaphragmOpening(diap_id, node_ids))

        elif key == "DMEM":

            id = int(items[1])
            diap_id = int(items[2])
            nids = [int(items[3]), int(items[4]), int(items[5])]
            _register_unique_id(dmem_by_id, id, "DMEM", nids)
            dmem_specs.append((id, diap_id, nids))

        elif key == "DCON":

            diap_id = int(items[1])
            target_type = dcon_trgt_from_code(items[2])
            target_id = _opt_int(items, 3)
            conn_code = _opt_int(items, 4, 0)
            connection_type = dcon_conn_from_code(conn_code)
            tolerance = _opt_float(items, 5, common.PRES_LEN)
            spacing = _opt_float(items, 6)

            dcons.append(DiaphragmConnection(
                diap_id, target_type, target_id, connection_type,
                tolerance, spacing
            ))

        elif key == "DLOD":

            diap_id = int(items[1])
            lc = int(items[2])
            load_type = dlod_type_from_code(items[3])

            if load_type == DiaphragmLoad.AREA:
                px = float(items[4])
                py = float(items[5])
                dloads.append(DiaphragmLoad(diap_id, lc, load_type, px * 1e3, py * 1e3))
            elif load_type == DiaphragmLoad.LINE:
                node_ids = [int(items[4]), int(items[5])]
                px = float(items[6])
                py = float(items[7])
                dloads.append(DiaphragmLoad(diap_id, lc, load_type, px * 1e3, py * 1e3, node_ids))
            elif load_type == DiaphragmLoad.MEMBER_TRANSFER:
                member_id = int(items[4])
                px = float(items[5])
                py = float(items[6])
                dloads.append(DiaphragmLoad(diap_id, lc, load_type, px * 1e3, py * 1e3, None, member_id))
            elif load_type == DiaphragmLoad.MASS:
                mass = float(items[4])
                ax = float(items[5])
                ay = float(items[6])
                dloads.append(DiaphragmLoad(
                    diap_id, lc, load_type, 0.0, 0.0, None, None, mass, 0.0, ax, ay
                ))
            elif load_type == DiaphragmLoad.WEIGHT:
                weight = float(items[4])
                ax = float(items[5])
                ay = float(items[6])
                dloads.append(DiaphragmLoad(
                    diap_id, lc, load_type, 0.0, 0.0, None, None, 0.0, weight * 1e3, ax, ay
                ))

        elif key == "WWLL":

            wid = int(items[1])
            name = str(items[2]).strip()
            model = wwll_model_from_code(items[3])
            multiplier = float(items[4])
            length = _opt_float(items, 5)
            height = _opt_float(items, 6)
            direction = wwll_dir_from_code(items[7])
            ra = _opt_float(items, 8, 1.0 / 120.0)
            n1 = _opt_int(items, 9)
            n2 = _opt_int(items, 10)
            n3 = _opt_int(items, 11)
            n4 = _opt_int(items, 12)
            diap_id = _opt_int(items, 13)
            layo = _opt_int(items, 14, WWLL_LAYO_X)
            brace_layout = wwll_layo_from_code(layo)
            panel_mat = _opt_int(items, 15)
            panel_t = _opt_float(items, 16)

            wwalls.append(WoodRatedWall(
                wid, name, multiplier, length, height, direction, ra, model,
                n1, n2, n3, n4, brace_layout, diap_id, common.PRES_LEN,
                panel_mat, None if panel_t is None else panel_t * 1e-3,
            ))

        elif key == "CONS":

            nid =      int(items[1])
            tx  = bool(int(items[2]))
            ty  = bool(int(items[3]))
            tz  = bool(int(items[4]))
            rx  = bool(int(items[5]))
            ry  = bool(int(items[6]))
            rz  = bool(int(items[7]))

            cons.append(Cons(nid, tx, ty, tz, rx, ry, rz))

        elif key == "PLOD":

            nid =   int(items[1])
            lc  =   int(items[2])
            px  = float(items[3]) * 1e3 # [kN]  --> [N]
            py  = float(items[4]) * 1e3 # [kN]  --> [N]
            pz  = float(items[5]) * 1e3 # [kN]  --> [N]
            mx  = float(items[6]) * 1e3 # [kNm] --> [Nm]
            my  = float(items[7]) * 1e3 # [kNm] --> [Nm]
            mz  = float(items[8]) * 1e3 # [kNm] --> [Nm]

            lds.append(PLd(nid, lc, px, py, pz, mx, my, mz)) 

        elif key == "NMAS":

            nid  =   int(items[1])
            mass = float(items[2]) * 1e3 # [t] --> [kg]
            if mass < 0.0:
                raise ValueError("NMAS mass must be zero or positive (NODE {0})".format(nid))

            nmass.append(NMas(nid, mass))

        elif key == "DYNA":

            dyna.dt          = _opt_float(items, 1)
            dyna.duration    = _opt_float(items, 2)
            dyna.snapshot_dt = _opt_float(items, 3)
            for name, value in (("DT", dyna.dt), ("TEND", dyna.duration), ("SNAP", dyna.snapshot_dt)):
                if value is not None and not value > 0.0:
                    raise ValueError("DYNA {0} must be positive".format(name))
            # Nonlinear analysis only: P-Delta effect, tangent-stiffness damping.
            for name, at in (("PDELTA", 4), ("KDAMP", 5)):
                value = _opt_float(items, at)
                if value is not None and value not in (0.0, 1.0):
                    raise ValueError("DYNA {0} must be 0 or 1".format(name))
                if value is not None:
                    setattr(dyna, "pdelta" if at == 4 else "tangent_damping", bool(value))

        elif key == "DAMP":

            mode1 = _opt_float(items, 4)
            mode2 = _opt_float(items, 5)
            try:
                dyna.damping = DampingSpec(
                    int(items[1]),
                    _opt_float(items, 2) or 0.0,
                    _opt_float(items, 3),
                    1 if mode1 is None else int(mode1),
                    2 if mode2 is None else int(mode2),
                    _opt_float(items, 6),
                    _opt_float(items, 7),
                )
            except ValueError as ex:
                raise ValueError("DAMP: {0}".format(ex)) from None

        elif key == "WAVE":

            direction = _wave_direction(items[1])
            fname = str(items[2]).strip() if len(items) > 2 else ""
            if not fname:
                raise ValueError("WAVE needs a ground motion file")
            scale = _opt_float(items, 3)
            if any(d == direction for d, _, _ in dyna.waves):
                raise ValueError("WAVE is given twice for direction {0}".format("XYZ"[direction]))
            dyna.waves.append((direction, fname, 1.0 if scale is None else scale))

        elif key == "DLVL":

            dyna.levels.extend(float(v) for v in items[1:] if str(v).strip() != "")

        elif key == "DOUT":

            kind = int(items[1])
            if kind not in (0, 1, 2):
                raise ValueError("DOUT TYPE must be 0 (node), 1 (element) or 2 (wall)")
            ids = [int(v) for v in items[2:] if str(v).strip() != ""]
            (dyna.out_nodes, dyna.out_elems, dyna.out_walls)[kind].extend(ids)

        elif key == "SKEL":

            sid = int(items[1])
            if sid < 1:
                raise ValueError("SKEL ID must be 1 or more")
            if sid in skels:
                raise ValueError("duplicate SKEL id: {0}".format(sid))
            name = str(items[2]).strip() if len(items) > 2 else ""
            hyst = _opt_float(items, 3)
            side = _opt_float(items, 4)
            values = [float(v) for v in items[5:] if str(v).strip() != ""]
            # forces [kN, kNm] --> [N, Nm]; the stiffness ratios stay as they are
            values = [v * 1.0e3 if i % 2 == 0 else v for i, v in enumerate(values)]
            skels[sid] = Skeleton(sid, name, 0 if hyst is None else int(hyst),
                                  0 if side is None else int(side), values)

        elif key == "NLEJ":

            eid = int(items[1])
            sids = []
            for i in range(2, 6):
                v = _opt_float(items, i)
                sids.append(None if v is None or int(v) == 0 else int(v))
            if all(s is None for s in sids):
                raise ValueError("NLEJ {0} names no skeleton curve".format(eid))
            if any(e == eid for e, _ in nlej):
                raise ValueError("NLEJ is given twice for element {0}".format(eid))
            nlej.append((eid, sids))

        elif key in ("NLAX", "NLWW"):

            oid = int(items[1])
            sid = int(items[2])
            target = nlax if key == "NLAX" else nlww
            if any(o == oid for o, _ in target):
                raise ValueError("{0} is given twice for {1}".format(key, oid))
            target.append((oid, sid))

        elif key in ("PSTA", "PLAT"):

            lc = int(items[1])
            factor = _opt_float(items, 2)
            cases = push.static_load_cases if key == "PSTA" else push.lateral_load_cases
            if lc in cases:
                raise ValueError("{0} is given twice for load case {1}".format(key, lc))
            cases[lc] = 1.0 if factor is None else factor

        elif key == "PUSH":

            if push.control is not None:
                raise ValueError("PUSH is given twice")
            control = int(items[1])
            if control not in (CONTROL_LOAD, CONTROL_DISP):
                raise ValueError("PUSH CTRL must be 0 (load) or 1 (displacement)")
            push.control = control
            target = _opt_float(items, 2)
            if target is not None:
                if target == 0.0:
                    raise ValueError("PUSH TARGET must not be zero")
                push.target = target * 1.0e-3 if control == CONTROL_DISP else target   # [mm] --> [m]
            steps = _opt_float(items, 3)
            if steps is not None:
                if int(steps) < 1:
                    raise ValueError("PUSH STEPS must be 1 or more")
                push.steps = int(steps)
            node = _opt_float(items, 4)
            push.node = None if node is None else int(node)
            if len(items) > 5 and str(items[5]).strip() != "":
                try:
                    push.direction = _wave_direction(items[5])
                except ValueError:
                    raise ValueError("PUSH DIR must be 0 (X), 1 (Y) or 2 (Z)") from None
            pdelta = _opt_float(items, 6)
            push.pdelta = None if pdelta is None else bool(int(pdelta))

        elif key == "DSTA":

            lc = int(items[1])
            factor = _opt_float(items, 2)
            if lc in dyna.static_load_cases:
                raise ValueError("DSTA is given twice for load case {0}".format(lc))
            dyna.static_load_cases[lc] = 1.0 if factor is None else factor

        elif key == "ELOD":

            eid =   int(items[1])
            lc  =   int(items[2])
            isGlobal = int(items[3])
            wxi  = float(items[4]) * 1e3 # [kN/m] --> [N/m]
            wyi  = float(items[5]) * 1e3 # [kN/m] --> [N/m]
            wzi  = float(items[6]) * 1e3 # [kN/m] --> [N/m]
            wxj  = float(items[7]) * 1e3 # [kN/m] --> [N/m]
            wyj  = float(items[8]) * 1e3 # [kN/m] --> [N/m]
            wzj  = float(items[9]) * 1e3 # [kN/m] --> [N/m]

            # optional load range T0, T1 (both or neither; empty = missing)
            try:
                t0 = _opt_float(items, 10)
                t1 = _opt_float(items, 11)
            except ValueError:
                raise ValueError(
                    "ELOD on ELEM {0}: T0, T1 must be numbers".format(eid)) from None
            if (t0 is None) != (t1 is None):
                raise ValueError(
                    "ELOD on ELEM {0}: T0 and T1 must be given together".format(eid))
            if t0 is None:
                t0, t1 = 0.0, 1.0

            elds.append(ELd(eid, lc, isGlobal, wxi, wyi, wzi, wxj, wyj, wzj, False, t0, t1)) 

        elif key == "EPLD":

            eid =   int(items[1])
            lc  =   int(items[2])
            isGlobal = int(items[3])
            px  = float(items[4]) * 1e3 # [kN] --> [N]
            py  = float(items[5]) * 1e3 # [kN] --> [N]
            pz  = float(items[6]) * 1e3 # [kN] --> [N]
            try:
                t = float(items[7])
            except (IndexError, ValueError):
                raise ValueError(
                    "EPLD on ELEM {0}: T (position along the member) is required".format(eid)) from None

            elds.append(ELd(eid, lc, isGlobal, px, py, pz, px, py, pz, False, t, t, _point=True))

        elif key == "ALOD":

            lc = int(items[1])
            px = float(items[2]) * 1e3 # [kN/m2] --> [N/m2]
            py = float(items[3]) * 1e3 # [kN/m2] --> [N/m2]
            pz = float(items[4]) * 1e3 # [kN/m2] --> [N/m2]
            e1 = int(items[5])
            e2 = int(items[6])
            e3 = int(items[7])

            if len(items) > 8:
                e4 = int(items[8])
            else:
                e4 = None

            alds.append(ALd(lc, px, py, pz, e1, e2, e3, e4))
        
        elif key == "PMAT":

            id = int(items[1])
            pmat_obj = PlateMaterial(
                id, str(items[2]).strip(),
                float(items[3]) * 1e6, float(items[4]) * 1e6, float(items[5]) * 1e6,  # [N/mm2] -> [N/m2]
                float(items[6]),
                float(items[7]) * 1e6, float(items[8]) * 1e6,
                (_opt_float(items, 9, 0.0)) * 1e3,                                    # [kN/m3] -> [N/m3]
            )
            _register_unique_id(pmats_by_id, id, "PMAT", pmat_obj)

        elif key == "PSEC":

            id = int(items[1])
            mtype = _opt_int(items, 3, 0)
            if mtype not in (0, 1, 2):
                raise ValueError("PSEC {0}: MTYPE must be 0 (MATE), 1 (PMAT) or 2 (layers)".format(id))
            psec_specs.append((id, str(items[2]).strip(), mtype, _opt_int(items, 4),
                               _opt_float(items, 5), _opt_float(items, 6, 0.0)))

        elif key == "PLAY":

            sid = int(items[1])
            mtype = _opt_int(items, 4, 0)
            if mtype not in (0, 1):
                raise ValueError("PLAY of PSEC {0}: MTYPE must be 0 (MATE) or 1 (PMAT)".format(sid))
            play_specs.append((sid, int(items[2]), float(items[3]) * 1e-3, mtype,
                               int(items[5]), _opt_float(items, 6, 0.0)))

        elif key == "SHEL":

            id = int(items[1])
            nids = [int(v) for v in items[3:7] if v != "" and int(v) >= 0]
            _register_unique_id(shel_by_id, id, "SHEL", nids)
            shel_specs.append((id, int(items[2]), nids))

        elif key == "SLOD":

            lc = int(items[1])
            target = _opt_int(items, 2, 0)
            tid = _opt_int(items, 3)
            if target != 2 and tid is None:
                raise ValueError("SLOD: ID is required unless TRGT is 2 (all shells)")
            slds.append(SLd(lc, target, tid, _opt_int(items, 4, 0), float(items[5]) * 1e3))  # [kN/m2] -> [N/m2]

        elif key == "GLOD":

            lc =   int(items[1])
            gx = float(items[2])
            gy = float(items[3])
            gz = float(items[4])

            glds.append(GLd(lc, gx, gy, gz))

        elif key == "LNME":
            from load_case_types import parse_lnme_fields

            lid = int(items[1])
            label = str(items[3]).strip() if len(items) > 3 else ""
            load_type, label = parse_lnme_fields(items[2], label)
            lcases.append(Lcase(lid, load_type, label))

        elif key == "LCMB":

            fcs = []
            lcs = []

            lc  = int(items[1])
            name = str(items[2]).strip()

            datalen = len(items)-3

            for i in range(datalen):
                if i % 2 == 0:
                    fcs.append(float(items[i+3]))
                else:
                    lcs.append(int(items[i+3]))

            lcmbs.append(Lcmb(lc, name, fcs, lcs))

        elif key == "AXIS":

            id   = int(items[1])
            name = str(items[2]).strip()
            isHorizontal = bool(int(items[3]))
            nid  = int(items[4])

            if len(items) > 5:
                try: 
                    xdir = int(items[5])
                except ValueError:
                    xdir = None
            else:
                xdir = None

            axes.append(Axis(id, name, isHorizontal, nid, xdir))

        elif key == "PLOT":

            id   = int(items[1])
            name = str(items[2]).strip()
            axis = int(items[3])
            type = int(items[4])
            
            try:
                lc = int(items[5])
            except ValueError:
                lc = None

            scale = int(items[6]) 

            if len(items) > 7:
                deffac = float(items[7])
            else:
                deffac = 0

            plts.append(Plt(id, name, axis, type, lc, scale, deffac))

        elif key:
            # Not a record of this format: the line is skipped, but said so,
            # because a misspelt record (LOAD for PLOD) would otherwise drop
            # loads or members without a trace.
            unknown_records.setdefault(key, []).append(i + 1)

    for key, line_nos in unknown_records.items():
        text = UNKNOWN_RECORD_WARNING + " '{0}' on line {1}".format(key, line_nos[0])
        if len(line_nos) > 1:
            text += " and {0} more line(s)".format(len(line_nos) - 1)
        text += ": ignored."
        if key == "LOAD":
            text += " Point loads are written with PLOD."
        input_warnings.append(text)

    dmems = []
    for id, diap_id, nids in dmem_specs:
        diap = _find_by_id(diaps_by_id, diap_id, "DIAP")
        ns = [_find_by_id(nds_by_id, nid, "NODE") for nid in nids]
        dmems.append(CSTMembrane3(id, diap, ns[0], ns[1], ns[2]))

    def _plate_material(mtype, mat_id, owner):
        if mat_id is None:
            raise ValueError("{0}: MAT is required".format(owner))
        if mtype == 1:
            return _find_by_id(pmats_by_id, mat_id, "PMAT")
        return _find_by_id(mats_by_id, mat_id, "MATE")

    psecs = []
    psecs_by_id = {}
    for id, name, mtype, mat_id, t_mm, theta in psec_specs:
        mat = None if mtype == 2 else _plate_material(mtype, mat_id, "PSEC {0}".format(id))
        psec = PlateSection(id, name, mtype, mat, None if t_mm is None else t_mm * 1e-3, theta)
        _register_unique_id(psecs_by_id, id, "PSEC", psec)
        psecs.append(psec)
    for sid, no, t, mtype, mat_id, angle in play_specs:
        psec = _find_by_id(psecs_by_id, sid, "PSEC")
        if not psec.is_layered:
            raise ValueError("PLAY: PSEC {0} is not layered (MTYPE must be 2)".format(sid))
        psec.add_layer(PlateLayer(no, t, mtype, _plate_material(mtype, mat_id, "PLAY of PSEC {0}".format(sid)), angle))
    for psec in psecs:
        psec.finalize()
    shells = []
    for id, sid, nids in shel_specs:
        if len(nids) not in (3, 4):
            raise ValueError("SHEL {0}: needs 3 or 4 nodes".format(id))
        shells.append(ShellElem(
            id, _find_by_id(psecs_by_id, sid, "PSEC"),
            [_find_by_id(nds_by_id, nid, "NODE") for nid in nids]))
    for sl in slds:
        if sl.target == 0 and sl.tid not in shel_by_id:
            raise ValueError("SLOD: SHEL id not found: {0}".format(sl.tid))
        if sl.target == 1 and sl.tid not in psecs_by_id:
            raise ValueError("SLOD: PSEC id not found: {0}".format(sl.tid))

    input_warnings.extend(collect_diaphragm_input_warnings(diaps, dopns, dcons))
    dregs, dreg_warnings = ensure_diaphragm_dregs(diaps, dregs, dmems)
    input_warnings.extend(dreg_warnings)

    by_node = nds_by_id
    for w in wwalls:
        if all(v is not None for v in [w.n1, w.n2, w.n3, w.n4]):
            from wood_wall import order_wwll_corner_node_ids
            n1, n2, n3, n4, _ = order_wwll_corner_node_ids(
                [w.n1, w.n2, w.n3, w.n4], by_node
            )
            w.n1, w.n2, w.n3, w.n4 = n1, n2, n3, n4

    for w in wwalls:
        input_warnings.extend(w.resolve_length_height(nds))

    for w in wwalls:
        if w.model_requested == WOOD_WALL_MODEL_SHEAR_PANEL:
            w.generate_shear_panel(nds, wshears, dcons)
        elif w.model_requested == WOOD_WALL_MODEL_ELEMENT:
            w.generate_wall_element(nds, mats, secs, elms, ejnts, wwelems, dcons)
        else:
            w.generate_mvp_equivalent_braces(nds, mats, secs, elms, ejnts, dcons)

    for node in nds:
        nds_by_id.setdefault(node.id, node)
    input_warnings.extend(_shear_panel_warnings(list(wshears) + list(wwelems), elms, cons, nds_by_id))

    date_input = str(datetime.datetime.now().strftime('%Y/%m/%d %H:%M:%S'))
                     
    mdl = Mdl(
        nds, elms, ejnts, mats, secs, cons, lds, elds, alds, glds,
        lcases, lcmbs, axes, plts, date_input,
        dmats, diaps, dregs, dopns, dmems, dcons, dloads, wwalls, wshears,
        input_warnings,
        list(pmats_by_id.values()), psecs, shells, slds
    )
    mdl.wwelems = wwelems
    if shells:
        for b in mdl.ShellBatches():
            warped = b.warped()
            if warped:
                mdl.input_warnings.append(
                    "SHEL {0}{1}: the four nodes are far from one plane; split into triangles "
                    "for a better result.".format(
                        ", ".join(str(i) for i in warped[:10]), " ..." if len(warped) > 10 else ""))
    for nm in nmass:
        nm.FindNd(mdl.nodes_by_id)
    mdl.nmass = nmass
    mdl.dyna = None if dyna.is_empty() else dyna
    mdl.skels = skels
    mdl.nlej = nlej
    mdl.nlax = nlax
    mdl.nlww = nlww
    mdl.push = None if push.is_empty() else push
    for what, items in (("NLEJ", nlej), ("NLAX", nlax), ("NLWW", nlww)):
        for oid, sids in items:
            for sid in (sids if isinstance(sids, list) else [sids]):
                if sid is not None and sid not in skels:
                    raise ValueError("{0} {1}: SKEL id not found: {2}".format(what, oid, sid))

    return mdl

def _shear_panel_warnings(wshears, elms, cons, nodes_by_id):
    # Members generated for the walls themselves do not hold the corners in place.
    own = [e for e in elms if getattr(e, "generated_from", None) != "WOOD_RATED_WALL"]
    connected = {id(e.n0) for e in own} | {id(e.n1) for e in own}
    vertically_fixed = {id(nodes_by_id[c.nid]) for c in cons if c.csts[2] and c.nid in nodes_by_id}
    warnings = []
    for panel in wshears:
        if not panel.direction_matches_wall():
            warnings.append(
                "WOOD_RATED_WALL {0} ({1}): DIR={2} differs from the wall line; the panel acts along the wall.".format(
                    panel.wall_id, panel.name, panel.direction
                )
            )
        free = [n.id for n in panel.nodes() if id(n) not in connected and id(n) not in vertically_fixed]
        if free:
            warnings.append(
                "WOOD_RATED_WALL {0} ({1}): corner node(s) {2} have no member or vertical support; "
                "the analysis may be unstable.".format(panel.wall_id, panel.name, ", ".join(str(i) for i in free))
            )
    return warnings


def RegisterInputData(_mdl: Mdl):
    
    nds  = sorted([n for n in _mdl_items(_mdl.nds) if not getattr(n, "auto_generated", False)], key=lambda n: n.id)
    elms = sorted([e for e in _mdl_items(_mdl.elms) if not getattr(e, "auto_generated", False)], key=lambda e: e.id)
    ejnts= sorted([e for e in _mdl_items(_mdl.ejnts) if not getattr(e, "auto_generated", False)], key=lambda e: e.eid)
    mats = sorted([m for m in _mdl_items(_mdl.mats) if not getattr(m, "auto_generated", False)], key=lambda m: m.id)
    secs = sorted([s for s in _mdl_items(_mdl.secs) if not getattr(s, "auto_generated", False)], key=lambda s: s.id)
    dmats= sorted(_mdl_items(_mdl.dmats), key=lambda m: m.id)
    diaps= sorted(_mdl_items(_mdl.diaps), key=lambda d: d.id)
    dregs= list(_mdl_items(_mdl.dregs))
    dopns= list(_mdl_items(_mdl.dopns))
    dmems= sorted(_mdl_items(_mdl.dmems), key=lambda m: m.id)
    dcons= [dc for dc in _mdl_items(_mdl.dcons) if not getattr(dc, "auto_generated", False)]
    dloads = sorted(_mdl_items(_mdl.dloads), key=lambda dl: (dl.diap_id, dl.lc, dl.load_type))
    wwalls = sorted(_mdl_items(_mdl.wwalls), key=lambda w: w.id)
    cons = sorted(_mdl_items(_mdl.cons),  key=lambda c: c.nid)

    lds_w_o_combi = [l for l in _mdl_items(_mdl.lds) if not l.combi]
    lds  = sorted(lds_w_o_combi,   key=lambda l: l.nid)

    elds_w_o_combi = [l for l in _mdl_items(_mdl.elds) if not l.combi]
    elds = sorted(elds_w_o_combi,  key=lambda l: l.eid)

    alds = sorted(_mdl_items(_mdl.alds),  key=lambda l: l.lc)

    glds_w_o_combi = [l for l in _mdl_items(_mdl.glds) if not l.combi]
    glds = sorted(glds_w_o_combi,  key=lambda g: g.lc)

    lcases = sorted(_mdl_items(_mdl.lcases), key=lambda l: l.lc)
    lcmbs = sorted(_mdl_items(_mdl.lcmbs), key=lambda l: l.lc)
    axes = sorted(_mdl_items(_mdl.axes),  key=lambda a: a.id)
    plts = sorted(_mdl_items(_mdl.plts),  key=lambda p: p.id)
    
    lns  = ""

    ## header
    lns += "# --- HEADER INPUT ---\n"
    lns += "\n"
    lns += "# DATE OF INPUT DATA: " + str(_mdl.date_input or "")
    lns += "\n"
    lns += "# NUM. OF MATERIALS: " + str(len(mats)) + "\n"
    lns += "# NUM. OF DIAPHRAGM MATERIALS: " + str(len(dmats)) + "\n"
    lns += "# NUM. OF CROSS-SECTIONS " + str(len(secs)) + "\n" 
    lns += "# NUM. OF NODES: " + str(len(nds)) + "\n"
    lns += "# NUM. OF ELEMENTS: " + str(len(elms)) + "\n"
    lns += "# NUM. OF CONSTRAINED NODES: " + str(len(cons)) + "\n"
    lns += "# NUM. OF LOADS: " + str(len(lds)) + "\n"
    lns += "# NUM. OF ELEMENT LOADS: " + str(len(elds)) + "\n"
    lns += "\n"

    lns += "### <INPUT DATA> ### \n\n"

    ## analysis type
    lns += "# TYPE OF ANALYSIS: 3D LINEAR STATIC\n"
    lns += "\n"

    ## material
    lns += "# --- MATERIAL(MATE) ---\n"
    lns += "#         ID,       NAME,        E,        G,    Gamma,    Alpha,       Fy\n"
    lns += "#                           (N/mm2)   (N/mm2)   (kN/m3)       (-)   (N/mm2)\n"
    for m in mats:
        lns += m.OutputMatInfo()
    lns += "\n"

    ## diaphragm material
    lns += "# --- DIAPHRAGM MATERIAL(DMAT) ---\n"
    lns += "#         ID,       NAME,        Ex,        Ey,       Gxy,      Nuxy,    Gamma,    Alpha\n"
    lns += "#                           (N/mm2)   (N/mm2)   (N/mm2)       (-)  (kN/m3)       (-)\n"
    for m in dmats:
        lns += m.OutputDMatInfo()
    lns += "\n"

    ## cross section
    lns += "# --- SECTION(SECT) ---\n"
    lns += "#         ID,       NAME,    MAT,   TYPE,  DIM 1,  DIM 2,  DIM 3,  DIM 4\n"
    lns += "#                                            (mm)    (mm)    (mm)    (mm)\n"
    lns += "#       (TYPE 0: RECT., 1: CIRC., 2: I, 3: CHS, 4: RHS) \n"
    for s in secs:
        lns += s.OutputSecInfo()
    lns += "\n"

    ## node 
    lns += "# --- NODE ---\n"
    lns += "#         ID,         X,         Y,         Z,  CONST.\n"
    lns += "#                    (m)        (m)        (m)\n"
    for n in nds:
        lns += n.OutputNdInfo()
    lns += "\n"

    ## element
    lns += "# --- ELEMENT(ELEM) ---\n"
    lns += "#         ID,     Ni,     Nj,    SEC,     Beta\n"
    lns += "#                                         (deg)\n"
    for e in elms:
        lns += e.OutputElmInfo()
    lns += "\n"

    ## plates and shell elements (written only when the model has them)
    pmats = sorted(_mdl_items(getattr(_mdl, "pmats", None)), key=lambda m: m.id)
    psecs = sorted(_mdl_items(getattr(_mdl, "psecs", None)), key=lambda s: s.id)
    shells = sorted(_mdl_items(getattr(_mdl, "shells", None)), key=lambda s: s.id)
    if pmats:
        lns += "\n".join(SECTION_HEADERS["PMAT"]) + "\n"
        for m in pmats:
            lns += record_line("PMAT", PMAT_FMTS, [
                m.id, m.name, m.Ex * 1e-6, m.Ey * 1e-6, m.Gxy * 1e-6, m.nuxy,
                m.Gxz * 1e-6, m.Gyz * 1e-6, m.gamma * 1e-3]) + "\n"
        lns += "\n"
    if psecs:
        lns += "\n".join(SECTION_HEADERS["PSEC"]) + "\n"
        for s in psecs:
            lns += s.OutputPSecInfo()
        lns += "\n"
        if any(s.is_layered for s in psecs):
            lns += "\n".join(SECTION_HEADERS["PLAY"]) + "\n"
            for s in psecs:
                if not s.is_layered:
                    continue
                for l in s.layers:
                    lns += record_line("PLAY", PLAY_FMTS, [
                        s.id, l.no, l.t * 1e3, l.mtype, l.mat.id, l.angle]) + "\n"
            lns += "\n"
    if shells:
        lns += "\n".join(SECTION_HEADERS["SHEL"]) + "\n"
        for s in shells:
            lns += s.OutputShelInfo()
        lns += "\n"

    ## diaphragms and membrane elements
    lns += "# --- DIAPHRAGM REGION(DIAP) ---\n"
    lns += "#         ID,       NAME,  TYPE,  SRC, MAG/ID,      T, THETA,      RA, HMAX\n"
    lns += "#   TYPE: 0=RIGID  1=SEMI  2=FLEX\n"
    lns += "#   SRC:  0=DMAT  1=TIMBER_FLOOR  2=TIMBER_ROOF\n"
    lns += "#   MAG/ID: SRC=0 -> DMAT ID, SRC=1/2 -> multiplier\n"
    lns += "#   T, HMAX: (mm)   RA: (rad)\n"
    lns += "#   HMAX is optional metadata only (not used by the current solver).\n"
    for d in diaps:
        lns += d.OutputDiapInfo()
    lns += "\n"

    lns += "# --- DIAPHRAGM OUTER POLYGON(DREG) ---\n"
    lns += "#    DIAP ID,  NODE1,  NODE2,  NODE3, ...\n"
    lns += "#   Optional when DMEM is supplied; outer boundary is derived from DMEM if omitted.\n"
    for r in dregs:
        if getattr(r, "auto_generated", False):
            continue
        lns += "DREG, {0: >6}".format(r.diap_id)
        for nid in r.node_ids:
            lns += ", {0: >6}".format(nid)
        lns += "\n"
    lns += "\n"

    lns += "# --- DIAPHRAGM OPENING(DOPN) ---\n"
    lns += "#    DIAP ID,  NODE1,  NODE2,  NODE3, ...\n"
    lns += "#   Parsed only; opening cut-outs are not applied in the current solver.\n"
    for o in dopns:
        lns += "DOPN, {0: >6}".format(o.diap_id)
        for nid in o.node_ids:
            lns += ", {0: >6}".format(nid)
        lns += "\n"
    lns += "\n"

    lns += "# --- DIAPHRAGM MEMBRANE ELEMENT(DMEM) ---\n"
    lns += "#         ID,    DIAP,     N1,     N2,     N3\n"
    for m in dmems:
        lns += m.OutputDMemInfo()
    lns += "\n"

    lns += "# --- DIAPHRAGM CONNECTION(DCON) ---\n"
    lns += "#    DIAP, TRGT,    ID, CONN,   TOL, SPACING\n"
    lns += "#   SPACING is optional metadata only (not used by the current MPC generator).\n"
    lns += "#   TRGT: 0=AUTO  1=ELEM  2=NODE\n"
    lns += "#   CONN: 0=RIGID  1=OPEN\n"
    for dc in dcons:
        lns += dc.OutputDConInfo()
    lns += "\n"

    lns += "# --- DIAPHRAGM LOAD(DLOD) ---\n"
    lns += "#    DIAP,  LC, TYPE,  (TYPE-dependent columns)\n"
    lns += "#   TYPE: 0=AREA(PX,PY kN/m2)  1=LINE(N1,N2,PX,PY)  2=MBTR(ELEM,PX,PY)\n"
    lns += "#         3=MASS(MASS,AX,AY kg/m2)  4=WGHT(WGHT,AX,AY kN/m2)\n"
    for dl in dloads:
        lns += dl.OutputDLoadInfo()
    lns += "\n"

    lns += "# --- WOOD RATED WALL(WWLL) ---\n"
    lns += "#         ID,     NAME, MODEL,    M,      L,      H, DIR,       RA, N1, N2, N3, N4, DIAP, LAYO\n"
    lns += "#   MODEL: 0=BRACE  1=PANEL  2=MEMBRANE(reserved)\n"
    lns += "#   DIR: 0=X  1=Y    LAYO: 0=SINGLE  1=X-BRACE\n"
    lns += "#   M: multiplier   L,H: (m, optional; derived from N1..N4 when blank)   RA: (rad)\n"
    for w in wwalls:
        lns += w.output_info()
    lns += "\n"

    ## element joints

    lns += "# --- ELEMENT JOINT(EJNT) ---\n"
    # lns += "#    ELEM ID,      Txi,      Tyi,      Tzi,      Rxi,      Ryi,      Rzi,      Txj,      Tyj,      Tzj,      Rxj,      Ryj,      Rzj\n"
    # lns += "#                (kN/m)    (kN/m)    (kN/m) (kNm/rad) (kNm/rad) (kNm/rad)    (kN/m)    (kN/m)    (kN/m) (kNm/rad) (kNm/rad) (kNm/rad)\n"
    lns += "#    ELEM ID,      Ryi,      Rzi,      Ryj,      Rzj\n"
    lns += "#             (kNm/rad) (kNm/rad) (kNm/rad) (kNm/rad)\n"
    for j in ejnts:
        lns += j.OutputElmJntInfo()
    lns += "\n"

    ## constraint
    lns += "# --- CONSTRAINT(CONS) ---\n"
    lns += "#    NODE ID,   TX,   TY,   TZ,   RX,   RY,   RZ\n"
    lns += "#   (0:FREE, 1:FIXED)\n"
    for c in cons:
        lns += c.OutputConstInfo()
    lns += "\n"

    ## load name
    lns += "# --- LOAD NAME(LNME) ---\n"
    lns += "#       LC,   TYPE,     LABEL\n"
    lns += "#   TYPE: 1=DL  2=LL  3=LL(E)  4=S  5=W  6=E  7=CUSTOM(label required)\n"
    for l in lcases:
        lns += l.OutputLnameInfo()
    lns += "\n"

    ## load combination
    lns += "# --- LOAD COMBINATION(LCMB) ---\n"
    lns += "#       LC,     NAME,   FC1,   LC1,   FC2,   LC2,   FC3,   LC3,...\n"
    for l in lcmbs:
        lns += l.OutputLcmbInfo()
    lns += "\n"

    ## shell surface loads
    slds = [l for l in _mdl_items(getattr(_mdl, "slds", None)) if not l.combi]
    if slds:
        lns += "\n".join(SECTION_HEADERS["SLOD"]) + "\n"
        for l in slds:
            lns += l.OutputSLdInfo()
        lns += "\n"

    ## load
    lns += "# --- POINT LOAD(PLOD) ---\n"
    lns += "#    NODE ID,   LC,     PX,     PY,     PZ,     MX,     MY,     MZ\n"
    lns += "#                      (kN)    (kN)    (kN)   (kNm)   (kNm)   (kNm)\n"
    for l in lds:
        lns += l.OutputLdInfo()
    lns += "\n"

    ## nodal mass (written only when present, so other outputs stay unchanged)
    nmass = sorted(_mdl_items(getattr(_mdl, "nmass", None)), key=lambda m: m.nid)
    if nmass:
        lns += "# --- NODAL MASS(NMAS) ---\n"
        lns += "#    NODE ID,       MASS\n"
        lns += "#                    (t)\n"
        for nm in nmass:
            lns += nm.OutputNMasInfo()
        lns += "\n"

    ## time-history settings (written only when present)
    lns += _dynamic_settings_lines(getattr(_mdl, "dyna", None))

    ## nonlinear springs and pushover settings (written only when present)
    lns += _nonlinear_lines(_mdl)

    ## element load
    lns += "# --- ELEMENT LOAD(ELOD) ---\n"
    lns += "#    ELEM ID,   LC,  E/G,    WXi,    WYi,    WZi,    WXj,    WYj,    WZj\n"
    lns += "#                          (kN/m)  (kN/m)  (kN/m)  (kN/m)  (kN/m)  (kN/m)\n"
    lns += "#   (E/G: Element(=0) or Global(=1) Coordinate System)\n"
    if any(el.is_partial and not el.is_point for el in elds):
        lns += "#   (optional T0, T1: load range along the member, 0 at node i, 1 at node j)\n"
    for el in elds:
        if not el.is_point:
            lns += el.OutputELdInfo()
    
    lns += "\n"

    ## element point load (written only when present, so other outputs stay unchanged)
    epls = [el for el in elds if el.is_point]
    if epls:
        lns += "# --- ELEMENT POINT LOAD(EPLD) ---\n"
        lns += "#    ELEM ID,   LC,  E/G,     PX,     PY,     PZ,      T\n"
        lns += "#                            (kN)    (kN)    (kN)    (-)\n"
        lns += "#   (T: position along the member, 0 at node i, 1 at node j)\n"
        for el in epls:
            lns += el.OutputELdInfo()
        lns += "\n"

    ## area load
    lns += "# --- AREA LOAD(ALOD) ---\n"
    lns += "#         LC,     PX,     PY,     PZ,   E1,   E2,   E3,   E4\n"
    lns += "#             (kN/m2) (kN/m2) (kN/m2)\n"
    for al in alds:
        lns += al.OutputALdInfo()
    lns += "\n"

    ## gravity load
    lns += "# --- GRAVITY LOAD(GLOD) ---\n"
    lns += "#         LC,     Vec X,     Vec Y,     Vec Z\n"
    lns += "#                 (m/s2)     (m/s2)     (m/s2)\n"
    for gl in glds:
        lns += gl.OutputGLdInfo()

    lns += "\n" 

    ## axis 
    lns += "# --- AXIS (AXIS) ---\n"
    lns += "#         ID,       NAME,    V/H,    NID,  x-DIR(if V)\n"
    lns += "#                  (V/H 0:V, 1:H)     (x-DIR 0:X, 1:Y)\n"
    for a in axes:
        lns += a.OutputAxisInfo()

    lns += "\n"

    ## plot
    lns += "# --- PLOT (PLOT) ---\n"
    lns += "#         ID,       NAME,   AXIS,   TYPE,     LC,  SCALE, DEFFAC\n"
    lns += "#             (TYPE 0: MODEL, 1: LOAD, 2: FORCE, 3: UTIL)\n"

    for p in plts:
        lns += p.OutputPltInfo()
    
    lns += "\n\n"

    # lns += "### <END OF INPUT DATA> ### \n\n"

    return lns

def RegisterResultData(_mdl: Mdl):

    nds  = sorted(_mdl_items(_mdl.nds),  key=lambda n: n.id)
    elms = sorted(_mdl_items(_mdl.elms), key=lambda e: e.id)
    #mats = sorted(_mdl.mats, key=lambda m: m.id)
    secs = sorted(_mdl_items(_mdl.secs), key=lambda s: s.id)
    #cons = sorted(_mdl.cons, key=lambda c: c.nid)
    #lds  = sorted(_mdl.lds,  key=lambda l: l.nid)
    #elds = sorted(_mdl.elds, key=lambda l: l.eid)
    #glds = sorted(_mdl.glds, key=lambda g: g.lc)

    model_lcs = _mdl_items(_mdl.lcs)
    lcs  = sorted(model_lcs)
    model_cons = _mdl_items(_mdl.cons)
    model_dmems = _mdl_items(_mdl.dmems)

    lns  = ""

    ## header
    # lns += "# --- HEADER ---\n"
    # lns += "\n"
    # lns += "# DATE OF ANALYSIS: " + _mdl.date_analysis 
    # lns += "\n"
    # lns += "# NUM. OF MATERIALS: " + str(len(mats)) + "\n"
    # lns += "# NUM. OF CROSS-SECTIONS " + str(len(secs)) + "\n" 
    # lns += "# NUM. OF NODES: " + str(len(nds)) + "\n"
    # lns += "# NUM. OF ELEMENTS: " + str(len(elms)) + "\n"
    # lns += "# NUM. OF CONSTRAINED NODES: " + str(len(cons)) + "\n"
    # lns += "# NUM. OF LOADS: " + str(len(lds)) + "\n"
    # lns += "# NUM. OF ELEMENT LOADS: " + str(len(elds)) + "\n"
    # lns += "\n"

    lns += "# --- HEADER OUTPUT --- \n" 
    lns += "# DATE OF ANALYSIS: " + str(_mdl.date_analysis or "") + "\n\n"

    ## section properties
    lns += "# --- SECTION PROPS ---\n"
    lns += "#      SEC,          A,       Asy,       Asz,         J,        Iy,        Iz,        Wy,        Wz,        iy,        iz\n"
    lns += "#                 (mm2)      (mm2)      (mm2)      (mm4)      (mm4)      (mm4)      (mm3)      (mm3)       (mm)       (mm)\n"

    for s in secs:
        props = ["SPRP",
                 "{: >6}".format(s.id), 
                 "{:10.3e}".format(s.A * 1e6), 
                 "{:10.3e}".format(s.Asy * 1e6), 
                 "{:10.3e}".format(s.Asz * 1e6),
                 "{:10.3e}".format(s.J * 1e12),  
                 "{:10.3e}".format(s.Iy * 1e12), 
                 "{:10.3e}".format(s.Iz * 1e12), 
                 "{:10.3e}".format(s.Wy * 1e9), 
                 "{:10.3e}".format(s.Wz * 1e9), 
                 "{:10.3e}".format(s.iy * 1e3), 
                 "{:10.3e}".format(s.iz * 1e3), 
                 ]
        lns += ','.join(props) + "\n"
    
    lns += "\n"

    ## nodal displacements
    lns += "# --- NODAL DISPLACEMENT ---\n"
    lns += "#        LC,  NODE,         X,         Y,         Z,   Theta X,   Theta Y,   Theta Z\n"
    lns += "#                          (m)        (m)        (m)      (rad)      (rad)      (rad)\n"
    
    for lc in lcs:
        # lc : loadcase
        # clc: computational loadcase id 

        clc = model_lcs.index(lc) 
        for n in nds: 
            ds = n.disps[:, clc]
            props = ["NDSP", 
                     "{: >6}".format(lc), 
                     "{: >6}".format(n.id), 
                     "{:10.3e}".format(ds[0]), 
                     "{:10.3e}".format(ds[1]), 
                     "{:10.3e}".format(ds[2]), 
                     "{:10.3e}".format(ds[3]), 
                     "{:10.3e}".format(ds[4]), 
                     "{:10.3e}".format(ds[5])]
            lns += ','.join(props) + "\n"

    lns += "\n"

    ## reaction forces
    lns += "# --- REACTION FORCE ---\n"
    lns += "#        LC,  NODE,           TX,           TY,           TZ,           RX,           RY,           RZ\n"
    lns += "#                            (kN)         (kN)         (kN)        (kNm)        (kNm)        (kNm)\n"

    for i in range(len(model_lcs)):
        lc   = model_lcs[i]
        #csts = list(filter(lambda l: l.lc == lc, _))

        for c in model_cons:
            nid   = c.nd.id
            rs    = c.nd.reacts[i] # [lc][vals]
            # 7 significant digits (other records use 4) so that reactions
            # summed from the .out file balance the applied loads.
            props = ["REAC",
                     "{: >6}".format(lc),
                     "{: >6}".format(nid),
                     "{:13.6e}".format(rs[0] * 1e-3),
                     "{:13.6e}".format(rs[1] * 1e-3),
                     "{:13.6e}".format(rs[2] * 1e-3),
                     "{:13.6e}".format(rs[3] * 1e-3),
                     "{:13.6e}".format(rs[4] * 1e-3),
                     "{:13.6e}".format(rs[5] * 1e-3)
                    ]

            lns += ','.join(props) + "\n"
    lns += "\n"            

    ## element forces
    lns += "# --- ELEMENT FORCE ---\n"
    # lns += "#        LC,  ELEM,        Pi,       Vyi,       Vzi,       Mxi,       Myi,       Mzi         Pj,       Vyj,       Vzj,       Mxj,       Myj,       Mzj,       Myc,       Mzc\n"
    lns += "#        LC,  ELEM,        Ni,       Qyi,       Qzi,       Mxi,       Myi,       Mzi         Nj,       Qyj,       Qzj,       Mxj,       Myj,       Mzj,       Myc,       Mzc\n"
    lns += "#                         (kN)       (kN)       (kN)      (kNm)      (kNm)      (kNm)       (kN)       (kN)       (kN)      (kNm)      (kNm)      (kNm)      (kNm)      (kNm)\n"
    
    for lc in lcs:
        # lc : loadcase
        # clc: computational loadcase id 

        clc = model_lcs.index(lc) 
        for e in elms: 
            ef = e.forces[:, clc]

            fs = [] # forces
            for i in range(14):
                if abs(ef[i]) < common.PRES_ZERO:
                    fs.append(0)
                else:
                    fs.append(ef[i])
                    
            props = ["EFRC", 
                     "{: >6}".format(lc), 
                     "{: >6}".format(e.id), 
                     "{:10.3e}".format(fs[0] * 1e-3), 
                     "{:10.3e}".format(fs[1] * 1e-3), 
                     "{:10.3e}".format(fs[2] * 1e-3), 
                     "{:10.3e}".format(fs[3] * 1e-3), 
                     "{:10.3e}".format(fs[4] * 1e-3), 
                     "{:10.3e}".format(fs[5] * 1e-3), 
                     "{:10.3e}".format(fs[6] * 1e-3), 
                     "{:10.3e}".format(fs[7] * 1e-3), 
                     "{:10.3e}".format(fs[8] * 1e-3), 
                     "{:10.3e}".format(fs[9] * 1e-3), 
                     "{:10.3e}".format(fs[10]* 1e-3), 
                     "{:10.3e}".format(fs[11]* 1e-3), 
                     "{:10.3e}".format(fs[12]* 1e-3), 
                     "{:10.3e}".format(fs[13]* 1e-3)    ]

            lns += ','.join(props) + "\n"

    lns += "\n"

    ## element load segments (local axes, diagram convention)
    # The block is written only when at least one member carries a line load,
    # so outputs of models without member loads stay unchanged.
    ewld_rows = ""
    has_point = False
    for lc in lcs:
        clc = model_lcs.index(lc)
        for e in elms:
            for seg in diagram_wsegs(e, clc):
                has_point = has_point or is_point_segment(seg[0], seg[1])
                props = ["EWLD",
                         "{: >6}".format(lc),
                         "{: >6}".format(e.id)]
                props += ["{:10.3e}".format(v) for v in seg]
                ewld_rows += ','.join(props) + "\n"

    if ewld_rows:
        lns += "# --- ELEMENT LOAD SEGMENT (local axes, diagram convention) ---\n"
        lns += "#        LC,  ELEM,        T0,        T1,       WXi,       WYi,       WZi,       WXj,       WYj,       WZj\n"
        lns += "#                          (-)        (-)    (kN/m)    (kN/m)    (kN/m)    (kN/m)    (kN/m)    (kN/m)\n"
        if has_point:
            lns += "#   (T0 = T1: concentrated load (EPLD) at T0; W values are the force in kN)\n"
        lns += ewld_rows
        lns += "\n"

    ## membrane element strains, stresses and membrane forces
    if model_dmems:
        lns += "# --- MEMBRANE ELEMENT STRESS ---\n"
        lns += "#        LC,  DMEM,       EXX,       EYY,      GXY,        SX,        SY,       TXY,        NX,        NY,       NXY\n"
        lns += "#                           (-)       (-)       (-)   (N/mm2)   (N/mm2)   (N/mm2)    (kN/m)    (kN/m)    (kN/m)\n"
        for lc in lcs:
            clc = model_lcs.index(lc)
            for m in model_dmems:
                if m.strains is None or m.stresses is None or m.mforces is None:
                    continue
                strain = m.strains[:, clc]
                stress = m.stresses[:, clc]
                mforce = m.mforces[:, clc]
                props = [
                    "MSTR",
                    "{: >6}".format(lc),
                    "{: >6}".format(m.id),
                    "{:10.3e}".format(strain[0]),
                    "{:10.3e}".format(strain[1]),
                    "{:10.3e}".format(strain[2]),
                    "{:10.3e}".format(stress[0] * 1e-6),
                    "{:10.3e}".format(stress[1] * 1e-6),
                    "{:10.3e}".format(stress[2] * 1e-6),
                    "{:10.3e}".format(mforce[0] * 1e-3),
                    "{:10.3e}".format(mforce[1] * 1e-3),
                    "{:10.3e}".format(mforce[2] * 1e-3),
                ]
                lns += ','.join(props) + "\n"
        lns += "\n"

    lns += _shell_result_lines(_mdl, lcs, model_lcs)

    return lns


def _shell_result_lines(_mdl, lcs, model_lcs):
    """Stress resultants and stresses of the shell elements, at the centre."""

    shells = sorted(
        [s for s in _mdl_items(getattr(_mdl, "shells", None)) if s.forces is not None],
        key=lambda s: s.id)
    if not shells:
        return ""

    def row(tag, heads, values):
        return ",".join([tag] + ["{: >6}".format(h) for h in heads]
                        + ["{:11.4e}".format(v) for v in values]) + "\n"

    lns = "# --- SHELL STRESS RESULTANT (SFRC) ---\n"
    lns += "#   At the element centre, in the local axes (x: projected global X turned by THETA, z: normal).\n"
    lns += "#   M > 0: tension on the top face (local +z).\n"
    lns += "#        LC,  SHEL,         NX,         NY,        NXY,         MX,         MY,        MXY,         QX,         QY\n"
    lns += "#                       (kN/m)     (kN/m)     (kN/m)    (kNm/m)    (kNm/m)    (kNm/m)     (kN/m)     (kN/m)\n"
    for lc in lcs:
        clc = model_lcs.index(lc)
        for s in shells:
            lns += row("SFRC", [lc, s.id], s.forces[:, clc] * 1e-3)
    lns += "\n"

    lns += "# --- SHELL STRESS (SSTR) ---\n"
    lns += "#   FACE: 1 = top (local +z), -1 = bottom. S1, S2: principal stresses, VM: von Mises.\n"
    lns += "#   TXZ, TYZ: largest transverse shear stress over the thickness.\n"
    lns += "#        LC,  SHEL,  FACE,         SX,         SY,        TXY,         S1,         S2,         VM,        TXZ,        TYZ\n"
    lns += "#                                (N/mm2)    (N/mm2)    (N/mm2)    (N/mm2)    (N/mm2)    (N/mm2)    (N/mm2)    (N/mm2)\n"
    for lc in lcs:
        clc = model_lcs.index(lc)
        for s in shells:
            bottom, top = face_stresses(s.psec, s.strains[:, clc:clc + 1])
            tau = max_transverse_shear(s.psec, s.forces[:, clc:clc + 1])[:, 0]
            for face, sig in ((1, top[:, 0]), (-1, bottom[:, 0])):
                s1, s2, vm = principal_and_mises(sig)
                lns += row("SSTR", [lc, s.id, face],
                           np.array([sig[0], sig[1], sig[2], s1, s2, vm, tau[0], tau[1]]) * 1e-6)
    lns += "\n"

    layered = [s for s in shells if s.psec.is_layered]
    if layered:
        lns += "# --- SHELL LAYER STRESS (SLYR) ---\n"
        lns += "#   In the material axes of the layer (1: main axis, 2: across). POS: 1 = top of the layer, -1 = bottom.\n"
        lns += "#   T13, T23: largest transverse shear stress in the layer (T23: rolling shear of timber).\n"
        lns += "#        LC,  SHEL, LAYER,   POS,         S1,         S2,        T12,        T13,        T23\n"
        lns += "#                                       (N/mm2)    (N/mm2)    (N/mm2)    (N/mm2)    (N/mm2)\n"
        for lc in lcs:
            clc = model_lcs.index(lc)
            for s in layered:
                for lay in layer_stresses(s.psec, s.strains[:, clc:clc + 1], s.forces[:, clc:clc + 1]):
                    for pos, sig in ((1, lay["top"][:, 0]), (-1, lay["bottom"][:, 0])):
                        lns += row("SLYR", [lc, s.id, lay["no"], pos],
                                   np.array([sig[0], sig[1], sig[2], lay["t13"][0], lay["t23"][0]]) * 1e-6)
        lns += "\n"

    return lns
