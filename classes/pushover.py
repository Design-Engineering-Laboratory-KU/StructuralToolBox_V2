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

from dynamic import ElemForceRecovery, WallShearRecovery, NUM_FORCES
from nlsystem import (
    EJNT_COMPONENTS, SPRING_AXIAL, SPRING_EJNT, SPRING_KIND_NAMES, SPRING_WALL,
    SpringInfo, SpringSystem, _StepFailure,
)
from solve import Solve, sparse_lu

CONTROL_LOAD = 0
CONTROL_DISP = 1

DEFAULT_STEPS = 50
DEFAULT_LOAD_TARGET = 1.0
MAX_ITERATIONS = 40
MAX_CUTS = 12                 # a step is halved at most this many times
TOLERANCE = 1.0e-8            # residual / larger of load and restoring force
LARGE_DISP_RATIO = 0.1        # displacement / height of the model that gets a warning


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


class PushoverSolve(SpringSystem, Solve):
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

    # ------------------------------------------------------------ Newton

    def _factorize(self, Kt, border=None):
        if border is not None:
            q, t = border
            Kt = sp.bmat([[Kt, sp.csr_matrix(-q.reshape(-1, 1))],
                          [sp.csr_matrix(t.reshape(1, -1)), None]], format="csc")
        try:
            return sparse_lu(Kt.tocsc())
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
        self._reduce_springs(T, keep)
        if self.dK.nnz:
            self.K0 = sp.csr_matrix(self.K0 + keep @ (T.T @ self.dK @ T) @ keep)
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
        # Displacements far beyond what a small-displacement analysis can mean:
        # usually a target that is too large (load control past the capacity).
        coords = np.array([[n.x, n.y, n.z] for n in mdl.nds], dtype=np.float64)
        size = float(np.max(coords[:, 2]) - np.min(coords[:, 2]))
        if size <= 0.0:
            size = float(np.max(np.ptp(coords, axis=0)))
        moved = np.linalg.norm(res.disps[:, :, :3] - res.disps[:1, :, :3], axis=2).max(axis=1)
        large = np.nonzero(moved > LARGE_DISP_RATIO * size)[0]
        if size > 0.0 and len(large) > 0:
            first = int(large[0])
            res.warnings.append(
                "The displacement reaches {0:.3g} m, more than 1/{1:.0f} of the {2} of the model "
                "({3:.3g} m), from step {4} (load factor {5:.4g}): beyond the range of this "
                "small-displacement analysis. {6}".format(
                    float(moved.max()), 1.0 / LARGE_DISP_RATIO,
                    "height" if np.ptp(coords[:, 2]) > 0.0 else "size", size, first,
                    float(res.load_factor[first]),
                    "The largest load factor is beyond the capacity; lower it, or use displacement control."
                    if res.control == CONTROL_LOAD else "Check the target displacement."))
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
