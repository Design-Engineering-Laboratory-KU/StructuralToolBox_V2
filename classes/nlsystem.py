"""Nonlinear springs inside a structure, shared by the load increment
analysis (pushover.py) and the nonlinear time-history analysis (nldynamic.py).

A nonlinear spring is written as its elastic stiffness minus a correction,
force = k0 x deformation - c, so the structure is the elastic one plus the
nodal forces H c of the corrections:

  F(u) = K0 u + Kg u - H c(u)

Deformations of the springs: phi = B u + Phi0 fac + A c, with fac the factors
of the load cases whose member loads act (see _Unit).
"""

import numpy as np
import scipy.sparse as sp

import elm
from nlspring import RIGID_HINGE_FACTOR, Skeleton, make_state
from wood_wall import WOOD_WALL_MODEL_EQ_BRACE, WOOD_WALL_MODEL_SHEAR_PANEL

NUM_FORCES = 14   # member forces per element: 12 end forces, My and Mz at mid-length
LOCAL_ITERATIONS = 60

SPRING_EJNT = 0
SPRING_AXIAL = 1
SPRING_WALL = 2
SPRING_KIND_NAMES = {SPRING_EJNT: "EJNT", SPRING_AXIAL: "AXIAL", SPRING_WALL: "WALL"}
EJNT_COMPONENTS = ("Ryi", "Rzi", "Ryj", "Rzj")


def has_nonlinear_springs(_mdl):
    return bool(getattr(_mdl, "nlej", None) or getattr(_mdl, "nlax", None)
                or getattr(_mdl, "nlww", None))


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

        def small(r, x):
            ref = max(float(np.max(np.abs(rhs))), float(np.max(np.abs(f))), 1.0e-300)
            # A very stiff spring (the hinge at a rigid end) that has turned
            # plastically cannot be set finer than the rounding of its
            # deformation allows: k0 x eps x |deformation| in force.
            grain = 8.0 * np.finfo(np.float64).eps * float(np.max(self.k0 * np.abs(x)))
            return float(np.max(np.abs(r))) <= 1.0e-11 * ref + grain

        for it in range(12):
            r = residual(phi)
            if small(r, phi):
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
            if small(r, phi):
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


class SpringSystem:
    """Mixin of a Solve subclass: the nonlinear springs of its model.

    The solver sets self.recovery (ElemForceRecovery) before _build_springs,
    and calls _reduce_springs with the MPC transformation afterwards.
    """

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
                    state = make_state(sk, k0, k_ref)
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
            state = make_state(skel(sid, "NLAX {0}".format(eid)), k0)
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
                    state = make_state(Skeleton(sk.id, sk.name, sk.hyst, side, values), k_b)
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
                state = make_state(sk, float(panel.k))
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

    def _reduce_springs(self, T, keep):
        """Operators on the reduced system, and the state before any load."""
        self.BT = sp.csr_matrix(self.B @ T)
        self.BTk = sp.csr_matrix(self.BT @ keep)
        self.Hred = sp.csr_matrix(keep @ (T.T @ self.H))
        self.phi = np.zeros(len(self.k0))
        self.unit_active = np.zeros(len(self.units), dtype=bool)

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
