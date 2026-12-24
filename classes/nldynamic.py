"""Nonlinear time-history response analysis.

The model of the linear analysis (dynamic.py) with the nonlinear springs of
the load increment analysis (nlsystem.py, nlspring.py):

    M u'' + C u' + F(u) = P_static - M r a_g(t)
    F(u) = K0 u + Kg u - H c(u)

The static load cases (DSTA) are put on first; the ground motion then acts on
that state. Displacements, member forces and wall shears are reported as the
change from that state, so that they read like those of the linear analysis;
the forces of the state itself are the "static" part of the result.

Each time step is solved by Newton iterations on Newmark's average
acceleration method. A step that does not converge is cut in two, with the
ground acceleration interpolated, down to MAX_CUTS halvings.

Units are N, m, kg and s.
"""

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import splu

from dynamic import (
    DynamicSolve, ElemForceRecovery, WallShearRecovery, _PostProcessor,
    NEWMARK_BETA, NEWMARK_GAMMA,
)
from nlsystem import NUM_FORCES, SPRING_WALL, SpringSystem, _StepFailure
from solve import LARGE_SYSTEM_NNZ

MAX_ITERATIONS = 30
MAX_CUTS = 8                  # a time step is halved at most this many times
TOLERANCE = 1.0e-8            # residual / largest of load, inertia and restoring force
STATIC_INCREMENTS = 20        # for static loads that a single solve cannot carry
# Spring histories of every step are kept up to this many values.
MAX_SPRING_HISTORY = 6_000_000


class NonlinearDynamicSolve(SpringSystem, DynamicSolve):
    """Time-history analysis with nonlinear springs (SKEL, NLEJ, NLAX, NLWW).

    pdelta: include the P-Delta effect of the axial forces under the static
        load cases.
    tangent_damping: the stiffness-proportional part of the damping follows
        the tangent stiffness (taken at the start of each step) instead of
        the initial stiffness.
    Other arguments as DynamicSolve; the static load cases are put on the
    structure before the ground motion.
    """

    is_linear = False

    def __init__(self, _mdl, _waves, _dt=None, _duration=None, _damping=None,
                 _mass_load_cases=None, _vertical=False,
                 _out_nodes=(), _out_elems=(), _snapshot_dt=None, _levels=(),
                 _out_walls=(), _static_load_cases=None, _snapshot_forces=False,
                 _pdelta=False, _tangent_damping=False):
        self.pdelta = bool(_pdelta)
        self.tangent_damping = bool(_tangent_damping)
        DynamicSolve.__init__(
            self, _mdl, _waves, _dt, _duration, _damping, _mass_load_cases, _vertical,
            _out_nodes, _out_elems, _snapshot_dt, _levels,
            _out_walls, _static_load_cases, _snapshot_forces)

    # ------------------------------------------------------------ pieces

    def _tangent(self, kt):
        """Tangent stiffness of the structure for spring tangents kt."""
        Kt = self.Kbase
        if len(kt) and np.any(kt != self.k0):
            Kt = Kt - self.Hred @ self._tangent_blocks(kt) @ self.BTk
        return Kt

    def _static_newton(self, u, fac, load):
        """Equilibrium F(u) = load with the springs as committed."""
        u = u.copy()
        lu = None
        lu_key = None
        for it in range(MAX_ITERATIONS + 10):
            phi, force, c, kt = self._eval_springs(u, fac)
            F = self.Kbase @ u - (self.Hred @ c if len(c) else 0.0)
            R = load - F
            ref = max(float(np.linalg.norm(load)), float(np.linalg.norm(F)), 1.0)
            if it > 0 and float(np.linalg.norm(R)) <= TOLERANCE * ref:
                return u, phi, force, c, kt
            key = kt.tobytes()
            if lu is None or key != lu_key:
                try:
                    lu = splu(sp.csc_matrix(self._tangent(kt)))
                except RuntimeError:
                    raise _StepFailure("the stiffness matrix is singular")
                lu_key = key
            du = lu.solve(R)
            if not np.all(np.isfinite(du)):
                raise _StepFailure("the stiffness matrix is singular")
            u = u + du
        raise _StepFailure("no convergence")

    def _initial_state(self, res, load):
        """The structure under the static load cases; commits the springs."""
        n = self.Kbase.shape[0]
        u = np.zeros(n)
        if not np.any(load) and not np.any(self.Phi0 @ self.ini):
            z = np.zeros(len(self.k0))
            return u, z, z.copy(), z.copy(), self.k0.copy()
        try:
            out = self._static_newton(u, self.ini, load)
            self._commit(out[1], 0, res)
            return out
        except _StepFailure:
            pass
        # In increments, so that springs that yield under the static loads
        # are followed in order.
        try:
            for i in range(1, STATIC_INCREMENTS + 1):
                r = i / float(STATIC_INCREMENTS)
                out = self._static_newton(u, self.ini * r, load * r)
                u = out[0]
                self._commit(out[1], 0, res)
        except _StepFailure as ex:
            raise ValueError("The static loads could not be carried: {0}".format(ex))
        return out

    def _member_forces(self, u_full, c, fac):
        f14 = self.recovery.forces(u_full.reshape(-1, 1))[:, :, 0]
        if self.load_term is not None:
            f14 = f14 - self.load_term @ fac
        if len(c):
            f14 = f14 + (self.Fc @ c).reshape(-1, NUM_FORCES)
        return f14

    # ------------------------------------------------------------ integration

    def Integrate(self, res, times, ag, M, C, P):

        mdl = self.mdl
        ms = self.ms
        ndof = self.ndof
        n = M.shape[0]
        n_full = self.num_row
        steps = len(times) - 1
        dt = res.dt
        beta = NEWMARK_BETA
        gamma = NEWMARK_GAMMA

        T = ms.T if ms.T is not None else sp.identity(n_full, format="csr")
        T = sp.csr_matrix(T)
        keep = sp.diags(ms.free, format="csr")

        # ---- static loads
        lcs = list(mdl.lcs or [])
        if self.static_load_cases:
            for lc in self.static_load_cases:
                if lc not in lcs:
                    raise ValueError("Static load case {0} is not in the model".format(lc))
            if any(e.forces is None for e in mdl.elms):
                raise ValueError("Static results are missing: solve the model first")
        if lcs:
            lm_full = np.array(self.CreateLoadMx(apply_constraints=False), dtype=np.float64)
        else:
            lm_full = np.zeros((n_full, 0))
        nlc = lm_full.shape[1]
        self.num_lcs = nlc
        self.ini = np.zeros(nlc)
        for lc, factor in self.static_load_cases.items():
            self.ini[lcs.index(lc)] = factor
        P_static = (keep @ (T.T @ lm_full)) @ self.ini if nlc else np.zeros(n)

        # ---- springs
        self.recovery = ElemForceRecovery(mdl.elms, ndof)
        elem_index = {eid: k for k, eid in enumerate(self.recovery.ids)}
        walls = WallShearRecovery(mdl, self.recovery.ids, ndof)
        wall_index = {wid: i for i, wid in enumerate(walls.ids)}

        # The load term of each element's forces, from the static solve.
        self.load_term = None
        if np.any(self.ini) and mdl.elms:
            nodes = sorted(mdl.nds, key=lambda nd: nd.cid)
            u_static = np.zeros((n_full, nlc))
            for nd in nodes:
                u_static[ndof * nd.cid:ndof * nd.cid + ndof, :] = \
                    np.asarray(nd.disps, dtype=np.float64)[:, :nlc]
            static_forces = np.stack(
                [np.asarray(e.forces, dtype=np.float64)[:, :nlc] for e in mdl.elms])
            self.load_term = self.recovery.forces(u_static) - static_forces

        res.nonlinear = True
        res.pdelta = self.pdelta
        res.tangent_damping = self.tangent_damping
        self._build_springs(res, elem_index, wall_index)
        self._reduce_springs(T, keep)
        n_spr = len(res.springs)
        K0 = sp.csr_matrix(ms.kG)
        if self.dK.nnz:
            K0 = sp.csr_matrix(K0 + keep @ (T.T @ self.dK @ T) @ keep)
        self.Kbase = K0

        u, phi, force, c, kt = self._initial_state(res, P_static)
        if self.pdelta:
            f14 = self._member_forces(T @ u, c, self.ini)
            Kg_full = self._geometric_stiffness(0.5 * (f14[:, 0] + f14[:, 6]))
            self.Kbase = sp.csr_matrix(K0 + keep @ (T.T @ Kg_full @ T) @ keep)
            try:
                u, phi, force, c, kt = self._static_newton(u, self.ini, P_static)
            except _StepFailure as ex:
                raise ValueError(
                    "The static loads could not be carried with the P-Delta effect: {0}".format(ex))
            self._commit(phi, 0, res)
        u_s = u.copy()
        c_s = c.copy()
        f14_s = self._member_forces(T @ u_s, c_s, self.ini)

        wall_rows = np.array(
            [s.wall_index if (s.kind == SPRING_WALL and s.wall_index is not None) else -1
             for s in res.springs], dtype=np.int64)
        self.initial_forces = f14_s if self.static_load_cases else None
        self.initial_wall_shear = None
        if self.static_load_cases and walls.n:
            q = walls.shear((T @ u_s).reshape(-1, 1), f14_s[:, :, None])[:, 0]
            for i in np.nonzero(wall_rows >= 0)[0]:
                q[wall_rows[i]] -= c_s[i]
            self.initial_wall_shear = q
        self.spring_post = (self.Fc, wall_rows, n_spr)

        # ---- damping
        alpha_m = res.damping_alpha_m
        alpha_k = res.damping_alpha_k
        tangent_damping = self.tangent_damping and alpha_k != 0.0

        def damping(kt_now):
            if tangent_damping:
                kd = np.clip(kt_now, 0.0, self.k0)      # no negative damping from softening
                Kd = K0
                if len(kd) and np.any(kd != self.k0):
                    Kd = K0 - self.Hred @ self._tangent_blocks(kd) @ self.BTk
                return (alpha_m * M + alpha_k * Kd).tocsc()
            return (alpha_m * M + alpha_k * K0).tocsc()

        state = {"C": damping(kt), "C_key": kt.tobytes(), "C_id": 0}

        post = _PostProcessor(self, res, times, ag)

        # ---- recording of the springs
        res.spring_k0 = self.k0.copy()
        res.spring_dy = np.array([s.state.yield_deformation() for s in res.springs])
        res.spring_static_def = phi.copy()
        res.spring_static_force = force.copy()
        res.spring_max_def = phi.copy()
        res.spring_min_def = phi.copy()
        res.spring_max_force = force.copy()
        res.spring_min_force = force.copy()
        res.spring_cum = np.zeros(n_spr)
        keep_hist = n_spr > 0 and n_spr * (steps + 1) <= MAX_SPRING_HISTORY
        asked = [i for i, s in enumerate(res.springs)
                 if (s.kind != SPRING_WALL and s.owner_id in self.out_elems)
                 or (s.kind == SPRING_WALL and s.owner_id in self.out_walls)
                 or (s.wall_id is not None and s.wall_id in self.out_walls)]
        res.spring_out = asked
        cols = list(range(n_spr)) if keep_hist else asked
        res.spring_hist_index = np.asarray(cols, dtype=np.int64)
        res.spring_hist_def = np.zeros((steps + 1, len(cols)), dtype=np.float32)
        res.spring_hist_force = np.zeros((steps + 1, len(cols)), dtype=np.float32)
        plastic = {"p": phi - force / self.k0 if n_spr else np.zeros(0)}

        def note_springs(phi_now, force_now):
            if not n_spr:
                return
            np.maximum(res.spring_max_def, phi_now, out=res.spring_max_def)
            np.minimum(res.spring_min_def, phi_now, out=res.spring_min_def)
            np.maximum(res.spring_max_force, force_now, out=res.spring_max_force)
            np.minimum(res.spring_min_force, force_now, out=res.spring_min_force)
            p_now = phi_now - force_now / self.k0
            res.spring_cum += np.abs(p_now - plastic["p"])
            plastic["p"] = p_now

        # ---- one Newmark step of length h from a committed state
        factors = {}

        def factorize(h, kt_now):
            key = (h, state["C_id"], kt_now.tobytes())
            lu = factors.get(key)
            if lu is None:
                if len(factors) >= 12:
                    factors.clear()
                Keff = ((1.0 / (beta * h * h)) * M + (gamma / (beta * h)) * state["C"]
                        + self._tangent(kt_now)).tocsc()
                try:
                    lu = splu(Keff, permc_spec="MMD_AT_PLUS_A"
                              if Keff.nnz > LARGE_SYSTEM_NNZ else "COLAMD")
                except RuntimeError:
                    raise _StepFailure("the dynamic stiffness matrix is singular")
                factors[key] = lu
            return lu

        def restoring(u_now):
            phi_now, force_now, c_now, kt_now = self._eval_springs(u_now, self.ini)
            f_now = self.Kbase @ u_now - (self.Hred @ c_now if n_spr else 0.0) - P_static
            return f_now, phi_now, force_now, c_now, kt_now

        def step(u0, v0, a0_, p1, h):
            Cm = state["C"]
            b0 = 1.0 / (beta * h * h)
            u1 = u0.copy()
            for it in range(MAX_ITERATIONS):
                a1 = b0 * (u1 - u0) - v0 / (beta * h) - (0.5 / beta - 1.0) * a0_
                v1 = v0 + h * ((1.0 - gamma) * a0_ + gamma * a1)
                f1, phi1, force1, c1, kt1 = restoring(u1)
                inertia = M @ a1
                R = p1 - inertia - Cm @ v1 - f1
                ref = max(float(np.linalg.norm(p1)), float(np.linalg.norm(inertia)),
                          float(np.linalg.norm(f1 + P_static)), 1.0)
                if it > 0 and float(np.linalg.norm(R)) <= TOLERANCE * ref:
                    return u1, v1, a1, f1, phi1, force1, c1, kt1
                du = factorize(h, kt1).solve(R)
                if not np.all(np.isfinite(du)):
                    raise _StepFailure("the dynamic stiffness matrix is singular")
                u1 = u1 + du
            raise _StepFailure("no convergence in {0} iterations".format(MAX_ITERATIONS))

        energy_now = {"in": 0.0, "damp": 0.0, "strain": 0.0}
        cur = {"u": u, "v": np.zeros(n), "a": np.zeros(n), "f": np.zeros(n),
               "phi": phi, "force": force, "c": c, "kt": kt}
        cuts_used = {"steps": 0, "deepest": 0}

        def march(p0, p1, h, k, depth):
            """Advance by h, cutting the step in two when it does not converge."""
            try:
                u1, v1, a1, f1, phi1, force1, c1, kt1 = step(
                    cur["u"], cur["v"], cur["a"], p1, h)
            except _StepFailure as ex:
                if depth >= MAX_CUTS:
                    raise ValueError(
                        "Time-history analysis did not converge at t = {0:.4f} s ({1})".format(
                            times[k], ex))
                pm = 0.5 * (p0 + p1)
                cuts_used["deepest"] = max(cuts_used["deepest"], depth + 1)
                march(p0, pm, 0.5 * h, k, depth + 1)
                march(pm, p1, 0.5 * h, k, depth + 1)
                return
            du = u1 - cur["u"]
            fd0 = state["C"] @ cur["v"]
            fd1 = state["C"] @ v1
            energy_now["in"] += 0.5 * float((p0 + p1) @ du)
            energy_now["damp"] += 0.5 * float((fd0 + fd1) @ du)
            energy_now["strain"] += 0.5 * float((cur["f"] + f1) @ du)
            self._commit(phi1, k, res)
            note_springs(phi1, force1)
            cur.update(u=u1, v=v1, a=a1, f=f1, phi=phi1, force=force1, c=c1, kt=kt1)
            if tangent_damping and kt1.tobytes() != state["C_key"]:
                state["C"] = damping(kt1)
                state["C_key"] = kt1.tobytes()
                state["C_id"] += 1

        def record(k):
            energy[k] = (energy_now["in"], 0.5 * float(cur["v"] @ (M @ cur["v"])),
                         energy_now["damp"], energy_now["strain"])
            post.add(k, cur["u"] - u_s, cur["v"], cur["a"], cur["c"] - c_s)
            if len(cols):
                res.spring_hist_def[k] = cur["phi"][cols]
                res.spring_hist_force[k] = cur["force"][cols]

        energy = np.zeros((steps + 1, 4), dtype=np.float64)
        p = P @ ag[0]
        if np.any(p != 0.0):
            # A record that does not start at zero: one step from rest with the
            # load rising from zero brings the structure into the record.
            march(np.zeros(n), p, dt, 0, 0)
        record(0)

        for k in range(1, steps + 1):
            p_new = P @ ag[k]
            before = cuts_used["deepest"]
            cuts_used["deepest"] = 0
            march(p, p_new, dt, k, 0)
            if cuts_used["deepest"] > 0:
                cuts_used["steps"] += 1
            cuts_used["deepest"] = max(before, cuts_used["deepest"])
            p = p_new
            if not np.all(np.isfinite(cur["u"])):
                raise ValueError(
                    "Time-history analysis diverged at t = {0:.4f} s".format(times[k]))
            record(k)

        post.finish()
        res.energy = energy
        scale = float(np.max(np.abs(energy[:, 0])))
        imbalance = energy[:, 0] - energy[:, 1] - energy[:, 2] - energy[:, 3]
        res.energy_error = float(np.max(np.abs(imbalance))) / scale if scale > 0.0 else 0.0

        res.spring_final_def = cur["phi"].copy()
        res.spring_final_force = cur["force"].copy()
        res.spring_segment = np.array([s.state.segment() for s in res.springs], dtype=np.int64)
        res.spring_ductility = np.array([s.state.ductility() for s in res.springs])
        res.cut_steps = cuts_used["steps"]
        res.residual_disp = (T @ (cur["u"] - u_s)).reshape(-1, ndof)
        if n_spr == 0:
            res.warnings.append(
                "The model has no nonlinear springs (NLEJ, NLAX, NLWW): the response stays elastic")
        if cuts_used["steps"]:
            res.warnings.append(
                "{0} time step(s) were cut (down to 1/{1} of the step) to converge".format(
                    cuts_used["steps"], 2 ** cuts_used["deepest"]))
