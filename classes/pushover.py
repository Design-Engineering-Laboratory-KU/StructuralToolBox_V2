"""Static elasto-plastic analysis (load increment analysis, "pushover").

The initial (long-term) load cases are put on first, then the lateral load
cases are increased step by step with Newton iterations. Members stay
elastic; yielding is in the nonlinear springs (see nlspring.py):

  NLEJ  rotational springs at member ends
  NLAX  axial stiffness of a member (a brace)
  NLWW  shear spring of a rated wall (shear panel model), or the braces of
        a rated wall modelled as equivalent braces

A nonlinear spring is written as its elastic stiffness minus a correction,
force = k0 x deformation - c, so the structure is the elastic one of the
static solve plus the nodal forces H c of the corrections:

  F(u) = K0 u + Kg u - H c(u)

with Kg the geometric stiffness of the P-Delta effect (optional).
"""

import datetime

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import splu

import elm
from dynamic import ElemForceRecovery, WallShearRecovery, NUM_FORCES
from nlspring import RIGID_HINGE_FACTOR, Skeleton, SpringState
from solve import Solve
from wood_wall import WOOD_WALL_MODEL_EQ_BRACE, WOOD_WALL_MODEL_SHEAR_PANEL

CONTROL_LOAD = 0
CONTROL_DISP = 1

DEFAULT_STEPS = 50
DEFAULT_LOAD_TARGET = 1.0
MAX_ITERATIONS = 40
MAX_CUTS = 12                 # a step is halved at most this many times
TOLERANCE = 1.0e-8            # residual / larger of load and restoring force
LOCAL_ITERATIONS = 60

SPRING_EJNT = 0
SPRING_AXIAL = 1
SPRING_WALL = 2
SPRING_KIND_NAMES = {SPRING_EJNT: "EJNT", SPRING_AXIAL: "AXIAL", SPRING_WALL: "WALL"}
EJNT_COMPONENTS = ("Ryi", "Rzi", "Ryj", "Rzj")


class PushoverSettings:
    """Settings held by the model (PUSH, PSTA, PLAT records)."""

    def __init__(self):
        self.static_load_cases = {}    # {load case: factor}, put on first (PSTA)
        self.lateral_load_cases = {}   # {load case: factor}, increased (PLAT)
        self.control = None            # CONTROL_LOAD / CONTROL_DISP
        self.target = None             # load factor, or displacement [m]
        self.steps = None
        self.node = None               # control node id
        self.direction = None          # 0 X, 1 Y, 2 Z
        self.pdelta = None             # bool

    def is_empty(self):
        return (not self.static_load_cases and not self.lateral_load_cases
                and self.control is None and self.target is None and self.steps is None
                and self.node is None and self.direction is None and self.pdelta is None)


class SpringInfo:
    """What a nonlinear spring is and where it sits."""

    def __init__(self, kind, owner_id, comp, state, elem_index=None, wall_index=None):
        self.kind = kind
        self.owner_id = owner_id       # element id, or wall id
        self.comp = comp               # "Ryi" .. "Rzj", "N", "Q"
        self.state = state             # SpringState
        self.elem_index = elem_index
        self.wall_index = wall_index
        self.wall_id = None            # for the braces of a rated wall

    def label(self):
        return "{0} {1} {2}".format(SPRING_KIND_NAMES[self.kind], self.owner_id, self.comp)


class PushoverResult:
    """Result of a load increment analysis. Step 0 is the state under the
    initial loads; the lateral loads grow from there."""

    def __init__(self):
        self.date_analysis = None
        self.warnings = []
        self.static_load_cases = {}
        self.lateral_load_cases = {}
        self.control = CONTROL_LOAD
        self.target = 0.0
        self.control_node = None
        self.control_direction = 0
        self.pdelta = False
        self.stopped = None           # why the analysis ended early, or None

        self.node_ids = []
        self.elem_ids = []
        self.load_factor = None       # (steps + 1,)
        self.control_disp = None      # (steps + 1,) [m], from step 0
        self.base_shear = None        # (steps + 1, 3) [N], lateral loads only
        self.iterations = None        # (steps + 1,)
        self.disps = None             # (steps + 1, nodes, 6) [m, rad]
        self.elem_forces = None       # (steps + 1, elements, 14) [N, Nm]

        self.springs = []             # SpringInfo
        self.spring_k0 = None         # (springs,)
        self.spring_dy = None         # (springs,) yield deformation
        self.spring_def = None        # (steps + 1, springs)
        self.spring_force = None      # (steps + 1, springs)
        self.spring_segment = None    # (steps + 1, springs) break points passed
        self.spring_ductility = None  # (steps + 1, springs)
        self.events = []              # (step, spring index, segment)

        self.wall_ids = []
        self.wall_names = []
        self.wall_shear = None        # (steps + 1, walls) [N]

        self.level_z = None           # (levels,) [m]
        self.level_base_z = 0.0
        self.level_shear = None       # (steps + 1, levels, 3) [N], lateral loads only
        self.level_disp = None        # (steps + 1, levels, 3) [m], from step 0

    @property
    def num_steps(self):
        return 0 if self.load_factor is None else len(self.load_factor) - 1

    def level_drift(self):
        """Drift angle of the storey below each level, (steps + 1, levels, 3)."""
        below = np.concatenate(
            [np.zeros_like(self.level_disp[:, :1, :]), self.level_disp[:, :-1, :]], axis=1)
        heights = np.diff(np.concatenate([[self.level_base_z], self.level_z]))
        return (self.level_disp - below) / heights[None, :, None]


class _Unit:
    """Springs that share one small nonlinear problem: the two end springs of
    a bending plane, or a single axial or wall spring.

    Deformations: phi = phi_e + A c, with phi_e = B u + Phi0 fac the
    deformations of the elastic structure and c = k0 phi - force(phi).
    """

    def __init__(self, first, states, A):
        self.first = first
        self.states = states
        self.m = len(states)
        self.A = np.asarray(A, dtype=np.float64).reshape(self.m, self.m)
        self.k0 = np.array([s.k0 for s in states], dtype=np.float64)
        self.A_inv = None
        self.M = None
        if self.A.any():
            self.A_inv = np.linalg.inv(self.A)
            self.M = self.A_inv - np.diag(self.k0)

    def solve(self, phi_e, guess):
        """Deformations, forces and tangent stiffnesses for elastic deformations phi_e."""
        m = self.m
        if not self.A.any():
            phi = np.array(phi_e, dtype=np.float64)
            f = np.empty(m)
            kt = np.empty(m)
            for i, s in enumerate(self.states):
                f[i], kt[i] = s.force(phi[i])
            return phi, f, kt

        # In force terms the problem is M phi + force(phi) = rhs, with M the
        # stiffness of the member behind the springs: well scaled even when a
        # spring is nearly rigid, and monotone unless a spring is softening.
        M = self.M
        rhs = self.A_inv @ phi_e
        phi = np.array(guess, dtype=np.float64)
        f = np.empty(m)
        kt = np.empty(m)

        def residual(x):
            for i, s in enumerate(self.states):
                f[i], kt[i] = s.force(x[i])
            return M @ x + f - rhs

        def small(r):
            ref = max(float(np.max(np.abs(rhs))), float(np.max(np.abs(f))), 1.0e-300)
            return float(np.max(np.abs(r))) <= 1.0e-11 * ref

        for it in range(12):
            r = residual(phi)
            if small(r):
                return phi, f.copy(), kt.copy()
            try:
                phi = phi - np.linalg.solve(M + np.diag(kt), r)
            except np.linalg.LinAlgError:
                break

        # Newton can hop between branches of a piecewise linear law for ever.
        # Solving one spring at a time, each exactly, always goes downhill.
        phi = np.array(guess, dtype=np.float64)
        for sweep in range(LOCAL_ITERATIONS * 4):
            for i in range(m):
                others = float(M[i] @ phi) - M[i, i] * phi[i]
                phi[i] = self._solve_one(i, M[i, i], rhs[i] - others, phi[i])
            r = residual(phi)
            if small(r):
                return phi, f.copy(), kt.copy()
        raise _StepFailure("a spring did not settle")

    def _solve_one(self, i, stiffness, load, x):
        """x with stiffness x + force_i(x) = load, by bracketing and bisection."""
        state = self.states[i]

        def h(v):
            fv, kv = state.force(v)
            return stiffness * v + fv - load, stiffness + kv

        hx, slope = h(x)
        if hx == 0.0:
            return x
        # Bracket the root, stepping by what the stiffest branch would need.
        step = -hx / (stiffness + state.k0)
        if step == 0.0:
            return x
        a, ha = x, hx
        for _ in range(200):
            b = a + step
            hb, _ = h(b)
            if hb == 0.0:
                return b
            if (hb > 0.0) != (ha > 0.0):
                break
            a, ha = b, hb
            step *= 2.0
        else:
            raise _StepFailure("a spring did not settle")
        lo, hi = (a, b) if ha < 0.0 else (b, a)
        x = 0.5 * (lo + hi)
        for _ in range(200):
            hx, slope = h(x)
            if hx == 0.0:
                return x
            if hx < 0.0:
                lo = x
            else:
                hi = x
            nxt = x - hx / slope if slope > 0.0 else None
            if nxt is None or not (min(lo, hi) < nxt < max(lo, hi)):
                nxt = 0.5 * (lo + hi)
            if nxt == x or abs(hi - lo) <= 1.0e-16 * max(abs(lo), abs(hi)):
                return nxt
            x = nxt
        return x


class _StepFailure(Exception):
    pass


class PushoverSolve(Solve):
    """Load increment analysis of a model that has been solved statically.

    static_load_cases:  {load case: factor} put on before the lateral loads.
    lateral_load_cases: {load case: factor} multiplied by the load factor.
    control: CONTROL_LOAD raises the load factor to ``target`` in ``steps``
        steps; CONTROL_DISP moves ``node`` by ``target`` [m] in ``direction``.
    """

    def __init__(self, _mdl, _static_load_cases=None, _lateral_load_cases=None,
                 _control=CONTROL_LOAD, _target=None, _steps=DEFAULT_STEPS,
                 _node=None, _direction=None, _pdelta=False, _levels=None):

        self.static_load_cases = {int(k): float(v) for k, v in (_static_load_cases or {}).items()}
        self.lateral_load_cases = {int(k): float(v) for k, v in (_lateral_load_cases or {}).items()}
        if not self.lateral_load_cases:
            raise ValueError("Pushover analysis needs lateral load cases (PLAT record or --lateral-lc)")
        self.control = int(_control)
        if self.control not in (CONTROL_LOAD, CONTROL_DISP):
            raise ValueError("control must be 0 (load) or 1 (displacement)")
        self.steps = int(_steps)
        if self.steps < 1:
            raise ValueError("number of steps must be 1 or more")
        self.target = _target
        self.node = _node
        self.direction = _direction
        self.pdelta = bool(_pdelta)
        self.levels = sorted(set(float(z) for z in (_levels or [])))
        # Solve.__init__ ends by calling self.solve(), overridden below.
        Solve.__init__(self, _mdl)

    # ------------------------------------------------------------ set-up

    def _load_factors(self, _cases, _what):
        lcs = list(self.mdl.lcs)
        fac = np.zeros(len(lcs), dtype=np.float64)
        for lc, factor in _cases.items():
            if lc not in lcs:
                raise ValueError("{0} load case {1} is not in the model".format(_what, lc))
            fac[lcs.index(lc)] = factor
        return fac

    def _build_springs(self, res, elem_index, wall_index):
        """Spring units and the sparse operators B, H and the force corrections."""

        mdl = self.mdl
        ndof = self.ndof
        nlc = self.num_lcs
        skels = getattr(mdl, "skels", None) or {}
        elems = {e.id: e for e in mdl.elms}

        def skel(sid, where):
            if sid not in skels:
                raise ValueError("{0}: SKEL {1} is not defined".format(where, sid))
            return skels[sid]

        units = []
        b_rows, b_cols, b_vals = [], [], []
        h_rows, h_cols, h_vals = [], [], []
        c_rows, c_cols, c_vals = [], [], []      # element force corrections
        phi0 = []
        dk_rows, dk_cols, dk_vals = [], [], []   # stiffness of the hinges at rigid ends

        def add(states, A, dofs, B, H, P0, infos, raw=None, elem_k=None):
            first = len(res.springs)
            units.append(_Unit(first, states, A))
            for i in range(len(states)):
                s = first + i
                for j, dof in enumerate(dofs):
                    if B[i, j] != 0.0:
                        b_rows.append(s); b_cols.append(dof); b_vals.append(B[i, j])
                    if H[j, i] != 0.0:
                        h_rows.append(dof); h_cols.append(s); h_vals.append(H[j, i])
                phi0.append(P0[i])
                if raw is not None:
                    col = self._correction_column(raw[:, i], elem_k)
                    for r in np.nonzero(col)[0]:
                        c_rows.append(elem_k * NUM_FORCES + r); c_cols.append(s); c_vals.append(col[r])
            res.springs.extend(infos)

        # Member-end rotational springs, one unit per bending plane.
        for eid, sids in getattr(mdl, "nlej", None) or []:
            e = elems.get(eid)
            if e is None:
                raise ValueError("NLEJ: element {0} is not in the model".format(eid))
            k = elem_index[eid]
            dofs = [ndof * e.n0.cid + d for d in range(ndof)] + [ndof * e.n1.cid + d for d in range(ndof)]
            jnt = e.jnt
            planes = (
                ("y", elm.PLANE_ROWS_Y, elm.PLANE_Y_FLIP, e.sec.mat.E * e.sec.Iy, e.PHIz,
                 (jnt.ryi, jnt.ryj), (sids[0], sids[2]), ("Ryi", "Ryj")),
                ("z", elm.PLANE_ROWS_Z, np.ones(4), e.sec.mat.E * e.sec.Iz, e.PHIy,
                 (jnt.rzi, jnt.rzj), (sids[1], sids[3]), ("Rzi", "Rzj")),
            )
            for _, rows, flip, EI, PHI, model_k, plane_sids, comps in planes:
                if plane_sids[0] is None and plane_sids[1] is None:
                    continue
                rows = list(rows)
                k_eff = list(model_k)
                states = []
                ends = []
                infos = []
                for end in (0, 1):
                    if plane_sids[end] is None:
                        continue
                    where = "NLEJ {0} {1}".format(eid, comps[end])
                    sk = skel(plane_sids[end], where)
                    if model_k[end] is None:
                        k_ref = 6.0 * EI / e.len
                        k0 = RIGID_HINGE_FACTOR * k_ref
                    else:
                        k_ref = k0 = float(model_k[end])
                    if not k0 > 0.0:
                        raise ValueError("{0}: the end is a pin; a hinge needs a stiffness".format(where))
                    k_eff[end] = k0
                    state = SpringState(sk, k0, k_ref)
                    states.append(state)
                    ends.append(end)
                    infos.append(SpringInfo(SPRING_EJNT, eid, comps[end], state, elem_index=k))

                Kb = elm.timoshenko_plane_stiffness(EI, e.len, PHI)
                K, ii, dof = elm._spring_system(Kb, k_eff[0], k_eff[1])
                ee = [0, 1, 2, 3]
                Kii_inv = np.linalg.inv(K[np.ix_(ii, ii)])
                Kie = K[np.ix_(ii, ee)]
                Kei = K[np.ix_(ee, ii)]
                m = len(states)
                S = np.zeros((len(ii), m))
                E_rot = np.zeros((m, 4))
                for s, end in enumerate(ends):
                    row = 1 if end == 0 else 3
                    S[dof[row] - 4, s] = 1.0
                    E_rot[s, row] = 1.0
                B_l = E_rot + S.T @ Kii_inv @ Kie
                A = S.T @ Kii_inv @ S
                H_l = E_rot.T + Kei @ Kii_inv @ S

                fixed = getattr(e, "elds_fixed", None)
                P0 = np.zeros((m, nlc))
                if fixed is not None:
                    f = flip[:, None] * np.asarray(fixed, dtype=np.float64)[rows, :nlc]
                    f_i = np.zeros((len(ii), nlc))
                    for row in (1, 3):
                        if dof[row] >= 4:
                            f_i[dof[row] - 4] = f[row]
                    P0 = -S.T @ Kii_inv @ f_i

                G = flip[:, None] * np.asarray(e.tm, dtype=np.float64)[rows, :]
                if any(model_k[end] is None for end in ends):
                    # The hinge at a rigid end is a very stiff spring: put the
                    # (tiny) change of the elastic stiffness into the structure
                    # so that it and the corrections describe the same member.
                    plane = np.asarray(e.ek, dtype=np.float64)[np.ix_(rows, rows)] * np.outer(flip, flip)
                    dKp = K[np.ix_(ee, ee)] - Kei @ Kii_inv @ Kie - plane
                    dK = G.T @ dKp @ G
                    local = np.zeros((12, 12))
                    local[np.ix_(rows, rows)] = dKp * np.outer(flip, flip)
                    self.recovery.kt[k] += local @ np.asarray(e.tm, dtype=np.float64)
                    for a in range(12):
                        for b in range(12):
                            if dK[a, b] != 0.0:
                                dk_rows.append(dofs[a]); dk_cols.append(dofs[b]); dk_vals.append(dK[a, b])
                raw = np.zeros((12, m))
                raw[rows, :] = -flip[:, None] * H_l
                add(states, A, dofs, B_l @ G, G.T @ H_l, P0, infos, raw=raw, elem_k=k)

        # Axial springs.
        for eid, sid in getattr(mdl, "nlax", None) or []:
            e = elems.get(eid)
            if e is None:
                raise ValueError("NLAX: element {0} is not in the model".format(eid))
            k = elem_index[eid]
            dofs = [ndof * e.n0.cid + d for d in range(ndof)] + [ndof * e.n1.cid + d for d in range(ndof)]
            tm = np.asarray(e.tm, dtype=np.float64)
            k0 = float(e.ek[0, 0])
            state = SpringState(skel(sid, "NLAX {0}".format(eid)), k0)
            B = (tm[6, :] - tm[0, :]).reshape(1, 12)
            raw = np.zeros((12, 1))
            raw[0, 0] = 1.0
            raw[6, 0] = -1.0
            add([state], np.zeros((1, 1)), dofs, B, B.T, np.zeros((1, nlc)),
                [SpringInfo(SPRING_AXIAL, eid, "N", state, elem_index=k)], raw=raw, elem_k=k)

        # Shear springs of rated walls.
        panels = {}
        for panel in getattr(mdl, "wshears", None) or []:
            panels.setdefault(panel.wall_id, []).append(panel)
        walls = {w.id: w for w in getattr(mdl, "wwalls", None) or []}
        for wid, sid in getattr(mdl, "nlww", None) or []:
            w = walls.get(wid)
            if w is None:
                raise ValueError("NLWW: wall {0} is not in the model".format(wid))
            sk = skel(sid, "NLWW {0}".format(wid))
            if getattr(w, "model_active", None) == WOOD_WALL_MODEL_EQ_BRACE:
                # The wall is a pair of braces: each follows the wall's curve
                # scaled to its share of the shear, as an axial spring.
                braces = self._wall_braces(w, elems)
                total = sum(k_b * c * c for _, k_b, c in braces)
                if not braces or not total > 0.0:
                    raise ValueError("NLWW {0}: the wall has no braces".format(wid))
                for e, k_b, coef in braces:
                    scale = (k_b * coef * coef / total) / abs(coef)
                    values = []
                    for f, ratio in zip(sk.forces, sk.ratios):
                        values += [f * scale, ratio]
                    side = sk.side if coef > 0.0 else -sk.side
                    state = SpringState(Skeleton(sk.id, sk.name, sk.hyst, side, values), k_b)
                    k = elem_index[e.id]
                    dofs = [ndof * e.n0.cid + d for d in range(ndof)] + \
                           [ndof * e.n1.cid + d for d in range(ndof)]
                    tm = np.asarray(e.tm, dtype=np.float64)
                    B = (tm[6, :] - tm[0, :]).reshape(1, 12)
                    raw = np.zeros((12, 1))
                    raw[0, 0] = 1.0
                    raw[6, 0] = -1.0
                    info = SpringInfo(SPRING_AXIAL, e.id, "N", state, elem_index=k)
                    info.wall_id = wid
                    add([state], np.zeros((1, 1)), dofs, B, B.T, np.zeros((1, nlc)), [info],
                        raw=raw, elem_k=k)
                continue
            if getattr(w, "model_active", None) != WOOD_WALL_MODEL_SHEAR_PANEL or wid not in panels:
                raise ValueError(
                    "NLWW {0}: a nonlinear wall must use the shear panel model (WWLL MODEL 1) "
                    "or the equivalent braces (MODEL 0)".format(wid))
            for panel in panels[wid]:
                weights = np.asarray(panel.stiffness_weights(), dtype=np.float64).reshape(1, 12)
                dofs = [ndof * n.cid + d for n in panel.nodes() for d in range(3)]
                state = SpringState(sk, float(panel.k))
                add([state], np.zeros((1, 1)), dofs, weights, weights.T, np.zeros((1, nlc)),
                    [SpringInfo(SPRING_WALL, wid, "Q", state, wall_index=wall_index.get(wid))])

        seen = set()
        for info in res.springs:
            key = (info.kind, info.owner_id, info.comp)
            if key in seen and info.kind != SPRING_WALL:
                raise ValueError("{0} is given twice".format(info.label()))
            seen.add(key)

        n_spr = len(res.springs)
        n_full = self.num_row
        self.units = units
        self.B = sp.csr_matrix((b_vals, (b_rows, b_cols)), shape=(n_spr, n_full))
        self.H = sp.csr_matrix((h_vals, (h_rows, h_cols)), shape=(n_full, n_spr))
        self.Phi0 = np.asarray(phi0, dtype=np.float64).reshape(n_spr, nlc)
        self.Fc = sp.csr_matrix((c_vals, (c_rows, c_cols)),
                                shape=(len(elem_index) * NUM_FORCES, n_spr))
        self.dK = sp.csr_matrix((dk_vals, (dk_rows, dk_cols)), shape=(n_full, n_full))
        self.unit_of = np.zeros(n_spr, dtype=np.int64)
        for i, u in enumerate(units):
            self.unit_of[u.first:u.first + u.m] = i
        self.k0 = np.array([s.state.k0 for s in res.springs], dtype=np.float64)
        limits = [s.state.elastic_limit() for s in res.springs]
        self.lo = np.array([l[0] for l in limits], dtype=np.float64)
        self.hi = np.array([l[1] for l in limits], dtype=np.float64)

    def _wall_braces(self, w, elems):
        """(element, axial stiffness, shear per unit axial force) of a wall's braces."""
        nodes = {n.id: n for n in self.mdl.nds}
        corners = [nodes.get(i) for i in (w.n1, w.n2, w.n3, w.n4)]
        if any(n is None for n in corners):
            return []
        bottom = sorted(corners, key=lambda n: n.z)[:2]
        edge = np.array([bottom[1].x - bottom[0].x, bottom[1].y - bottom[0].y, 0.0])
        length = float(np.linalg.norm(edge))
        if length <= 0.0:
            return []
        edge /= length
        out = []
        for eid in getattr(w, "generated_elem_ids", None) or []:
            e = elems.get(eid)
            if e is None:
                continue
            low, high = sorted((e.n0, e.n1), key=lambda n: n.z)
            vec = np.array([high.x - low.x, high.y - low.y, high.z - low.z])
            diagonal = float(np.linalg.norm(vec))
            coef = float(vec @ edge) / diagonal if diagonal > 0.0 else 0.0
            if coef != 0.0:
                out.append((e, float(e.ek[0, 0]), coef))
        return out

    def _correction_column(self, raw, k):
        """A unit correction of the raw local end forces as the 14 reported values."""
        col = np.zeros(NUM_FORCES)
        col[:12] = raw * self.recovery.signs[k]
        half = self.recovery.half[k]
        col[12] = col[4] + col[2] * half
        col[13] = col[5] - col[1] * half
        return col

    # ------------------------------------------------------------ state

    def _eval_springs(self, u, fac):
        """Deformations, corrections c and tangents of all springs at (u, fac)."""
        n = len(self.k0)
        if n == 0:
            z = np.zeros(0)
            return z, z, z, z
        phi_e = self.BT @ u + self.Phi0 @ fac
        phi = phi_e.copy()
        force = self.k0 * phi_e
        kt = self.k0.copy()
        outside = (phi_e < self.lo * (1.0 + 1.0e-12)) | (phi_e > self.hi * (1.0 + 1.0e-12))
        need = self.unit_active.copy()
        if outside.any():
            need[self.unit_of[outside]] = True
        for i in np.nonzero(need)[0]:
            unit = self.units[i]
            sl = slice(unit.first, unit.first + unit.m)
            phi[sl], force[sl], kt[sl] = unit.solve(phi_e[sl], self.phi[sl])
        return phi, force, self.k0 * phi - force, kt

    def _tangent_blocks(self, kt):
        """W = D (I - A D)^-1 over all springs (block diagonal), D = k0 - kt."""
        n = len(self.k0)
        D = self.k0 - kt
        rows, cols, vals = [], [], []
        for i in np.nonzero(np.abs(D) > 0.0)[0]:
            unit = self.units[self.unit_of[i]]
            if i != unit.first and D[unit.first] != 0.0:
                continue                      # handled with the unit's first spring
            sl = slice(unit.first, unit.first + unit.m)
            Du = D[sl]
            W = np.diag(Du) @ np.linalg.inv(np.eye(unit.m) - unit.A * Du[None, :])
            for a in range(unit.m):
                for b in range(unit.m):
                    if W[a, b] != 0.0:
                        rows.append(unit.first + a); cols.append(unit.first + b); vals.append(W[a, b])
        return sp.csr_matrix((vals, (rows, cols)), shape=(n, n))

    def _commit(self, phi, step, res):
        before = [s.state.segment() for s in res.springs]
        for i, s in enumerate(res.springs):
            s.state.commit(phi[i])
        self.phi = phi.copy()
        for i, s in enumerate(res.springs):
            seg = s.state.segment()
            if seg > before[i]:
                res.events.append((step, i, seg))
            if seg > 0 or not (self.lo[i] <= phi[i] <= self.hi[i]):
                self.unit_active[self.unit_of[i]] = True

    # ------------------------------------------------------------ Newton

    def _factorize(self, Kt, border=None):
        if border is not None:
            q, t = border
            Kt = sp.bmat([[Kt, sp.csr_matrix(-q.reshape(-1, 1))],
                          [sp.csr_matrix(t.reshape(1, -1)), None]], format="csc")
        try:
            return splu(Kt.tocsc())
        except RuntimeError:
            raise _StepFailure("the stiffness matrix is singular")

    def _iterate(self, u, lam, fac_of, lam_step=None, disp_goal=None):
        """Newton iterations to equilibrium.

        Load control: the load factors are fac_of(lam + lam_step), fixed.
        Displacement control: lam is an unknown and t.u must reach disp_goal.
        Returns (u, lam, phi, force, iterations).
        """
        K0 = self.K0
        Kg = self.Kg
        disp_control = disp_goal is not None
        if not disp_control:
            lam = lam + (lam_step or 0.0)
        u = u.copy()
        lu = None
        lu_key = None

        for it in range(MAX_ITERATIONS):
            fac = fac_of(lam)
            phi, force, c, kt = self._eval_springs(u, fac)
            P = self.P @ fac
            F = K0 @ u - (self.Hred @ c if len(c) else 0.0)
            if Kg is not None:
                F = F + Kg @ u
            R = P - F
            ref = max(float(np.linalg.norm(P)), float(np.linalg.norm(F)), 1.0)
            gap = (disp_goal - float(self.t @ u)) if disp_control else 0.0
            if it > 0 and float(np.linalg.norm(R)) <= TOLERANCE * ref \
                    and abs(gap) <= TOLERANCE * max(abs(disp_goal or 0.0), 1.0e-9):
                return u, lam, phi, force, it

            key = kt.tobytes()
            if lu is None or key != lu_key:
                Kt = K0 if Kg is None else K0 + Kg
                W = None
                if len(kt) and np.any(kt != self.k0):
                    W = self._tangent_blocks(kt)
                    Kt = Kt - self.Hred @ W @ self.BTk
                if disp_control:
                    q = self.P @ self.lat
                    if W is not None:
                        q = q + self.Hred @ (W @ (self.Phi0 @ self.lat))
                    lu = self._factorize(Kt, (q, self.t))
                else:
                    lu = self._factorize(Kt)
                lu_key = key

            if disp_control:
                sol = lu.solve(np.concatenate([R, [gap]]))
                du, dlam = sol[:-1], float(sol[-1])
            else:
                du, dlam = lu.solve(R), 0.0
            if not np.all(np.isfinite(du)) or not np.isfinite(dlam):
                raise _StepFailure("the stiffness matrix is singular")
            u = u + du
            lam = lam + dlam

        raise _StepFailure("no convergence in {0} iterations".format(MAX_ITERATIONS))

    # ------------------------------------------------------------ solve

    def solve(self):

        mdl = self.mdl
        ndof = self.ndof
        res = PushoverResult()
        res.date_analysis = str(datetime.datetime.now().strftime('%Y/%m/%d %H:%M:%S'))
        res.static_load_cases = dict(self.static_load_cases)
        res.lateral_load_cases = dict(self.lateral_load_cases)
        res.control = self.control
        res.pdelta = self.pdelta

        if any(e.forces is None for e in mdl.elms) and mdl.elms:
            raise ValueError("Static results are missing: solve the model first")

        kG_full = self.CreateGlobalStiffMX(apply_constraints=False)
        lm_full = np.array(self.CreateLoadMx(apply_constraints=False), dtype=np.float64)
        n_full = self.num_row
        nlc = self.num_lcs
        if nlc < 1:
            raise ValueError("Model has no load cases")
        P_full = lm_full.copy()
        K0, P, T, reduced_dofs = self.ReduceSystem(kG_full, lm_full)
        if T is None:
            T = sp.identity(n_full, format="csr")
        T = sp.csr_matrix(T)
        n_red = K0.shape[0]
        free = np.ones(n_red, dtype=np.float64)
        free[self.constrained_rows] = 0.0
        keep = sp.diags(free, format="csr")
        self.K0 = sp.csr_matrix(K0)
        self.P = np.asarray(P, dtype=np.float64).reshape(n_red, nlc)
        self.Kg = None

        self.ini = self._load_factors(self.static_load_cases, "Static")
        self.lat = self._load_factors(self.lateral_load_cases, "Lateral")
        if not np.any(self.P @ self.lat):
            raise ValueError("The lateral load cases put no load on the model")

        nodes = sorted(mdl.nds, key=lambda n: n.cid)
        res.node_ids = [n.id for n in nodes]
        res.elem_ids = [e.id for e in mdl.elms]
        elem_index = {eid: k for k, eid in enumerate(res.elem_ids)}
        self.recovery = ElemForceRecovery(mdl.elms, ndof)
        walls = WallShearRecovery(mdl, res.elem_ids, ndof)
        res.wall_ids = list(walls.ids)
        res.wall_names = list(walls.names)
        wall_index = {wid: i for i, wid in enumerate(walls.ids)}

        # The load term of each element's forces, from the static solve:
        # forces = recovery(u) - sum(fac_c x load_term_c) for an elastic member.
        u_static = np.zeros((n_full, nlc))
        for n in nodes:
            u_static[ndof * n.cid:ndof * n.cid + ndof, :] = np.asarray(n.disps, dtype=np.float64)[:, :nlc]
        static_forces = np.stack([np.asarray(e.forces, dtype=np.float64)[:, :nlc] for e in mdl.elms]) \
            if mdl.elms else np.zeros((0, NUM_FORCES, nlc))
        load_term = self.recovery.forces(u_static) - static_forces

        self._build_springs(res, elem_index, wall_index)
        n_spr = len(res.springs)
        self.BT = sp.csr_matrix(self.B @ T)
        self.BTk = sp.csr_matrix(self.BT @ keep)
        self.Hred = sp.csr_matrix(keep @ (T.T @ self.H))
        if self.dK.nnz:
            self.K0 = sp.csr_matrix(self.K0 + keep @ (T.T @ self.dK @ T) @ keep)
        self.phi = np.zeros(n_spr)
        self.unit_active = np.zeros(len(self.units), dtype=bool)
        if n_spr == 0:
            res.warnings.append(
                "The model has no nonlinear springs (NLEJ, NLAX, NLWW): the response stays elastic")

        # Control node and direction.
        direction = self.direction
        lateral_full = P_full @ self.lat
        if direction is None:
            sums = [abs(float(np.sum(lateral_full[d::ndof]))) for d in range(3)]
            direction = int(np.argmax(sums))
        if direction not in (0, 1, 2):
            raise ValueError("direction must be 0 (X), 1 (Y) or 2 (Z)")
        by_id = {n.id: n for n in nodes}
        if self.node is None:
            top = max(n.z for n in nodes)
            candidates = [n for n in nodes if abs(n.z - top) < 1.0e-6]
            node = min(candidates, key=lambda n: n.id)
        elif self.node in by_id:
            node = by_id[self.node]
        else:
            raise ValueError("Control node {0} is not in the model".format(self.node))
        res.control_node = node.id
        res.control_direction = direction
        self.t = np.asarray(T[ndof * node.cid + direction, :].todense()).ravel() * free
        if self.control == CONTROL_DISP and not np.any(self.t):
            raise ValueError("Control node {0} is supported in that direction".format(node.id))

        target = self.target
        if target is None:
            if self.control == CONTROL_DISP:
                raise ValueError("Displacement control needs a target displacement")
            target = DEFAULT_LOAD_TARGET
        target = float(target)
        if target == 0.0:
            raise ValueError("The target must not be zero")
        res.target = target

        # Levels.
        support_z = [c.nd.z for c in mdl.cons] or [min(n.z for n in nodes)]
        level_nodes = []
        level_weights = []
        if self.levels:
            res.level_z = np.asarray(self.levels, dtype=np.float64)
            res.level_base_z = float(min(support_z))
            z = np.array([n.z for n in nodes])
            weight = np.abs((P_full @ self.ini)[2::ndof])
            tol = 1.0e-6
            for i, lz in enumerate(self.levels):
                top_z = self.levels[i + 1] if i + 1 < len(self.levels) else np.inf
                idx = np.nonzero((z >= lz - tol) & (z < top_z - tol))[0]
                if len(idx) == 0:
                    raise ValueError("No node belongs to the level at {0} m".format(lz))
                w = weight[idx]
                if not np.sum(w) > 0.0:
                    at = np.abs(z[idx] - lz) < tol
                    w = at.astype(np.float64) if at.any() else np.ones(len(idx))
                level_nodes.append(idx)
                level_weights.append(w / np.sum(w))

        free_full = np.ones(n_full)
        for c in mdl.cons:
            for i in range(ndof):
                if c.csts[i]:
                    free_full[ndof * c.nd.cid + i] = 0.0
        lateral_free = lateral_full * free_full

        # ---- recording
        rec = {k: [] for k in ("lam", "cd", "it", "u", "ef", "phi", "force", "seg", "duct", "wall")}

        def record(u, lam, phi, force, iterations, fac):
            u_full = T @ u
            f14 = self.recovery.forces(u_full.reshape(-1, 1))[:, :, 0] - load_term @ fac
            if n_spr:
                c = self.k0 * phi - force
                f14 = f14 + (self.Fc @ c).reshape(-1, NUM_FORCES)
            q = walls.shear(u_full.reshape(-1, 1), f14[:, :, None])[:, 0] if walls.n else np.zeros(0)
            if n_spr:
                acc = {}
                for i, s in enumerate(res.springs):
                    if s.kind == SPRING_WALL and s.wall_index is not None:
                        acc.setdefault(s.wall_index, []).append(i)
                for wi, idx in acc.items():
                    # Panels of the wall that stay linear are already counted
                    # elastically; replace the elastic part of the nonlinear ones.
                    q[wi] += float(np.sum(force[idx] - self.k0[idx] * phi[idx]))
            rec["lam"].append(lam)
            rec["cd"].append(float(self.t @ u))
            rec["it"].append(iterations)
            rec["u"].append(u_full.reshape(-1, ndof))
            rec["ef"].append(f14.astype(np.float32))
            rec["phi"].append(phi.copy())
            rec["force"].append(force.copy())
            rec["seg"].append([s.state.segment() for s in res.springs])
            rec["duct"].append([s.state.ductility() for s in res.springs])
            rec["wall"].append(q)
            return f14

        # ---- initial loads
        u = np.zeros(n_red)
        ini_fac = lambda lam: self.ini * lam
        try:
            if np.any(self.ini):
                u, _, phi, force, its = self._iterate(u, 0.0, ini_fac, lam_step=1.0)
            else:
                phi, force, its = np.zeros(n_spr), np.zeros(n_spr), 0
            if self.pdelta:
                u_full = T @ u
                f14 = self.recovery.forces(u_full.reshape(-1, 1))[:, :, 0] - load_term @ self.ini
                if n_spr:
                    f14 = f14 + (self.Fc @ (self.k0 * phi - force)).reshape(-1, NUM_FORCES)
                Kg_full = self._geometric_stiffness(0.5 * (f14[:, 0] + f14[:, 6]))
                self.Kg = sp.csr_matrix(keep @ (T.T @ Kg_full @ T) @ keep)
                u, _, phi, force, more = self._iterate(u, 1.0, ini_fac, lam_step=0.0)
                its += more
        except _StepFailure as ex:
            raise ValueError("The initial loads could not be carried: {0}".format(ex))
        self._commit(phi, 0, res)
        record(u, 0.0, phi, force, its, self.ini)
        cd0 = float(self.t @ u)

        # ---- lateral loads
        lat_fac = lambda lam: self.ini + self.lat * lam
        lam = 0.0
        size = target / self.steps
        done = 0.0
        step = 0
        cuts = 0
        while abs(done) < abs(target) * (1.0 - 1.0e-12):
            inc = size / (2 ** cuts)
            if abs(done + inc) > abs(target):
                inc = target - done
            try:
                if self.control == CONTROL_DISP:
                    u_new, lam_new, phi, force, its = self._iterate(
                        u, lam, lat_fac, disp_goal=cd0 + done + inc)
                else:
                    u_new, lam_new, phi, force, its = self._iterate(u, lam, lat_fac, lam_step=inc)
            except _StepFailure as ex:
                cuts += 1
                if cuts > MAX_CUTS:
                    what = "load factor" if self.control == CONTROL_LOAD else "displacement"
                    res.stopped = (
                        "Stopped after step {0}: no equilibrium beyond {1} {2:.6g} ({3})"
                        .format(step, what, done, ex))
                    break
                continue
            u, lam = u_new, lam_new
            done += inc
            step += 1
            self._commit(phi, step, res)
            record(u, lam, phi, force, its, lat_fac(lam))
            if cuts > 0:
                cuts -= 1

        if res.stopped:
            res.warnings.append(res.stopped)

        res.load_factor = np.asarray(rec["lam"], dtype=np.float64)
        res.control_disp = np.asarray(rec["cd"], dtype=np.float64) - cd0
        res.iterations = np.asarray(rec["it"], dtype=np.int64)
        res.disps = np.stack(rec["u"])
        res.elem_forces = np.stack(rec["ef"]) if mdl.elms else np.zeros((len(rec["lam"]), 0, NUM_FORCES))
        res.spring_def = np.asarray(rec["phi"], dtype=np.float64).reshape(len(rec["lam"]), n_spr)
        res.spring_force = np.asarray(rec["force"], dtype=np.float64).reshape(len(rec["lam"]), n_spr)
        res.spring_segment = np.asarray(rec["seg"], dtype=np.int64).reshape(len(rec["lam"]), n_spr)
        res.spring_ductility = np.asarray(rec["duct"], dtype=np.float64).reshape(len(rec["lam"]), n_spr)
        res.spring_k0 = self.k0.copy()
        res.spring_dy = np.array([s.state.yield_deformation() for s in res.springs], dtype=np.float64)
        res.wall_shear = np.stack(rec["wall"]) if walls.n else np.zeros((len(rec["lam"]), 0))
        base = np.array([float(np.sum(lateral_free[d::ndof])) for d in range(3)])
        res.base_shear = res.load_factor[:, None] * base[None, :]

        if self.levels:
            z = np.array([n.z for n in nodes])
            shear = np.zeros((len(self.levels), 3))
            for i, lz in enumerate(self.levels):
                above = z >= lz - 1.0e-6
                for d in range(3):
                    shear[i, d] = float(np.sum(lateral_free[d::ndof][above]))
            res.level_shear = res.load_factor[:, None, None] * shear[None, :, :]
            rel = res.disps[:, :, :3] - res.disps[:1, :, :3]
            res.level_disp = np.stack(
                [np.einsum("n,snd->sd", w, rel[:, idx, :]) for idx, w in zip(level_nodes, level_weights)],
                axis=1)

        mdl.pushover = res
        return res

    def _geometric_stiffness(self, axial):
        """P-Delta stiffness of all members for axial forces N (tension positive).

        Each member acts as a link: a relative transverse displacement d of its
        ends meets the force N d / L. This is the storey P-Delta effect; the
        effect of the member's own curvature needs intermediate nodes.
        """
        ndof = self.ndof
        rows, cols, vals = [], [], []
        pattern = np.zeros((12, 12))
        for a, b in ((1, 7), (2, 8)):
            pattern[a, a] = pattern[b, b] = 1.0
            pattern[a, b] = pattern[b, a] = -1.0
        for k, e in enumerate(self.mdl.elms):
            if axial[k] == 0.0:
                continue
            tm = np.asarray(e.tm, dtype=np.float64)
            kg = (axial[k] / e.len) * (tm.T @ pattern @ tm)
            dofs = [ndof * e.n0.cid + d for d in range(ndof)] + [ndof * e.n1.cid + d for d in range(ndof)]
            nz = np.nonzero(kg)
            rows.extend(dofs[i] for i in nz[0])
            cols.extend(dofs[j] for j in nz[1])
            vals.extend(kg[nz])
        return sp.csr_matrix((vals, (rows, cols)), shape=(self.num_row, self.num_row))


# ---------------------------------------------------------------- output

def FormatPushoverResults(_mdl, _step=None, _tool_version=None):
    """Text of a .psh result file. ``_step`` picks the step whose displacements
    and member forces are written (default: the last one)."""

    res = getattr(_mdl, "pushover", None)
    if res is None:
        raise ValueError("Model has no pushover results")
    n_steps = res.num_steps
    step = n_steps if _step is None else int(_step)
    if step < 0 or step > n_steps:
        raise ValueError("Step {0} is outside 0..{1}".format(step, n_steps))

    def combo(cases):
        return " + ".join("LC {0} x {1:g}".format(lc, f) for lc, f in sorted(cases.items())) or "none"

    axis = "XYZ"[res.control_direction]
    lns = "# PUSHOVER ANALYSIS RESULTS\n"
    lns += "# DATE ANALYSIS: {0}\n".format(res.date_analysis)
    if _tool_version:
        lns += "# TOOL VERSION: {0}\n".format(_tool_version)
    lns += "# INITIAL LOADS: {0}\n".format(combo(res.static_load_cases))
    lns += "# LATERAL LOADS: load factor x ({0})\n".format(combo(res.lateral_load_cases))
    if res.control == CONTROL_DISP:
        lns += "# CONTROL: displacement of node {0} in {1} to {2:g} mm\n".format(
            res.control_node, axis, res.target * 1.0e3)
    else:
        lns += "# CONTROL: load factor to {0:g} (displacement of node {1} in {2} is reported)\n".format(
            res.target, res.control_node, axis)
    lns += "# P-DELTA: {0}\n".format("on" if res.pdelta else "off")
    lns += "# STEPS: {0}\n".format(n_steps)
    for w in res.warnings:
        lns += "# WARNING: {0}\n".format(w)
    lns += "\n"

    lns += "# --- STEPS(PSTP): load factor, control displacement, base shear of the lateral loads ---\n"
    lns += "# PSTP, STEP,     FACTOR,   DISP(mm),     VX(kN),     VY(kN),  ITER,  YIELDED\n"
    for s in range(n_steps + 1):
        yielded = int(np.sum(res.spring_segment[s] > 0)) if res.spring_segment.size else 0
        lns += "PSTP, {0:>4}, {1:>10.6f}, {2:>10.4f}, {3:>10.4f}, {4:>10.4f}, {5:>5}, {6:>8}\n".format(
            s, res.load_factor[s], res.control_disp[s] * 1.0e3,
            res.base_shear[s, 0] * 1.0e-3, res.base_shear[s, 1] * 1.0e-3,
            int(res.iterations[s]), yielded)
    lns += "\n"

    if res.events:
        lns += "# --- YIELDING IN ORDER(PYLD): the step in which a spring passed a point of its skeleton ---\n"
        lns += "# PYLD,   NO, STEP,     FACTOR,   DISP(mm),   KIND,     ID,  COMP, POINT\n"
        for no, (s, i, seg) in enumerate(res.events, 1):
            sp_ = res.springs[i]
            lns += "PYLD, {0:>4}, {1:>4}, {2:>10.6f}, {3:>10.4f}, {4:>6}, {5:>6}, {6:>5}, {7:>5}\n".format(
                no, s, res.load_factor[s], res.control_disp[s] * 1.0e3,
                SPRING_KIND_NAMES[sp_.kind], sp_.owner_id, sp_.comp, seg)
        lns += "\n"

    if res.springs:
        lns += "# --- SPRINGS AT STEP {0}(PSPR) ---\n".format(step)
        lns += "# force: kNm (EJNT), kN (AXIAL, WALL); deformation: rad (EJNT), mm (AXIAL, WALL)\n"
        lns += "# PSPR,   KIND,     ID,  COMP,        FORCE,        DEFORM,     DUCTILITY, POINT\n"
        for i, sp_ in enumerate(res.springs):
            scale = 1.0 if sp_.kind == SPRING_EJNT else 1.0e3
            lns += "PSPR, {0:>6}, {1:>6}, {2:>5}, {3:>12.4f}, {4:>13.6e}, {5:>13.4f}, {6:>5}\n".format(
                SPRING_KIND_NAMES[sp_.kind], sp_.owner_id, sp_.comp,
                res.spring_force[step, i] * 1.0e-3, res.spring_def[step, i] * scale,
                res.spring_ductility[step, i], int(res.spring_segment[step, i]))
        lns += "\n"

    if res.level_z is not None:
        drift = res.level_drift()
        lns += "# --- LEVELS AT STEP {0}(PLVL): storey shear of the lateral loads, displacement and drift from step 0 ---\n".format(step)
        lns += "# PLVL,      Z(m),     QX(kN),     QY(kN),     DX(mm),     DY(mm),   RX(rad),   RY(rad),    1/RX,    1/RY\n"
        for i, z in enumerate(res.level_z):
            inv = [(" {0:>7.0f}".format(1.0 / abs(r)) if abs(r) > 1.0e-12 else "       -")
                   for r in drift[step, i, :2]]
            lns += "PLVL, {0:>9.3f}, {1:>10.4f}, {2:>10.4f}, {3:>10.4f}, {4:>10.4f}, {5:>9.6f}, {6:>9.6f},{7},{8}\n".format(
                z, res.level_shear[step, i, 0] * 1.0e-3, res.level_shear[step, i, 1] * 1.0e-3,
                res.level_disp[step, i, 0] * 1.0e3, res.level_disp[step, i, 1] * 1.0e3,
                drift[step, i, 0], drift[step, i, 1], inv[0], inv[1])
        lns += "\n"

    if len(res.wall_ids):
        lns += "# --- RATED WALL SHEAR AT STEP {0}(PWLL) ---\n".format(step)
        lns += "# PWLL,     ID,      Q(kN)\n"
        for i, wid in enumerate(res.wall_ids):
            lns += "PWLL, {0:>6}, {1:>10.4f}\n".format(wid, res.wall_shear[step, i] * 1.0e-3)
        lns += "\n"

    lns += "# --- NODAL DISPLACEMENT AT STEP {0}(PNDS): mm, rad ---\n".format(step)
    lns += "# PNDS,   NODE,           DX,           DY,           DZ,           RX,           RY,           RZ\n"
    for i, nid in enumerate(res.node_ids):
        d = res.disps[step, i]
        lns += "PNDS, {0:>6}, ".format(nid) + ", ".join(
            "{0:>12.5e}".format(v) for v in (d[0] * 1e3, d[1] * 1e3, d[2] * 1e3, d[3], d[4], d[5])) + "\n"
    lns += "\n"

    lns += "# --- ELEMENT FORCE AT STEP {0}(PEFC): kN, kNm, signs and columns as EFRC ---\n".format(step)
    lns += "# PEFC,   ELEM, Ni, Qyi, Qzi, Mxi, Myi, Mzi, Nj, Qyj, Qzj, Mxj, Myj, Mzj, Myc, Mzc\n"
    for k, eid in enumerate(res.elem_ids):
        lns += "PEFC, {0:>6}, ".format(eid) + ", ".join(
            "{0:>12.5e}".format(float(v) * 1.0e-3) for v in res.elem_forces[step, k]) + "\n"

    return lns
