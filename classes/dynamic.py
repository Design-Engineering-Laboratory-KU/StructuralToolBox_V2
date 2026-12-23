"""Time-history response analysis (direct integration).

Solves, for the displacement u relative to the ground,

    M u'' + C u' + f(u) = -M r a_g(t)

with the same stiffness, MPC transformation, support constraints and lumped
mass as the eigenvalue analysis. Newmark's average acceleration method
(beta = 1/4, gamma = 1/2) is used: unconditionally stable and free of
numerical damping.

The restoring force f(u) and its tangent are obtained through
``InternalForce`` and ``TangentStiffness``. Here they are K u and K; a
nonlinear analysis overrides them and the integration below stays as it is.

Units are N, m, kg and s.
"""

import datetime
import math

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import splu

from modal import DIRECTION_NAMES, ModalResult, ModalSolve
from solve import LARGE_SYSTEM_NNZ, _FORCE_SIGN_FLAT, _FORCE_SIGN_VERT

NEWMARK_BETA = 0.25
NEWMARK_GAMMA = 0.5

DAMPING_NONE = 0
DAMPING_STIFFNESS = 1   # C = a_k K, damping ratio h1 at mode 1
DAMPING_RAYLEIGH = 2    # C = a_m M + a_k K, h1 and h2 at two modes or periods

DEFAULT_SNAPSHOT_DT = 0.02
MAX_SNAPSHOTS = 6000
POST_CHUNK = 256
# Modes reported in the result (and available as damping references).
REPORT_MODES = 6
# A node this far below a level still belongs to it (rounded elevations).
LEVEL_TOLERANCE = 1.0e-2


class DampingSpec:
    """Damping of a time-history analysis (DAMP record)."""

    def __init__(self, _type=DAMPING_NONE, _h1=0.0, _h2=None,
                 _mode1=1, _mode2=2, _t1=None, _t2=None):
        self.type = int(_type)
        self.h1 = float(_h1)
        self.h2 = self.h1 if _h2 is None else float(_h2)
        self.mode1 = int(_mode1)
        self.mode2 = int(_mode2)
        self.t1 = None if _t1 is None else float(_t1)
        self.t2 = None if _t2 is None else float(_t2)

        if self.type not in (DAMPING_NONE, DAMPING_STIFFNESS, DAMPING_RAYLEIGH):
            raise ValueError("DAMP TYPE must be 0, 1 or 2")
        if self.h1 < 0.0 or self.h2 < 0.0:
            raise ValueError("Damping ratio must be zero or positive")
        if self.mode1 < 1 or self.mode2 < 1:
            raise ValueError("DAMP mode numbers start at 1")
        for t in (self.t1, self.t2):
            if t is not None and not t > 0.0:
                raise ValueError("DAMP reference period must be positive")
        if self.type == DAMPING_RAYLEIGH and self.t1 is None and self.t2 is None \
                and self.mode1 == self.mode2:
            raise ValueError("Rayleigh damping needs two different modes")

    def max_mode(self):
        if self.type == DAMPING_NONE:
            return 0
        if self.type == DAMPING_STIFFNESS:
            return 0 if self.t1 is not None else self.mode1
        return max(0 if self.t1 is not None else self.mode1,
                   0 if self.t2 is not None else self.mode2)


class DynamicSettings:
    """Time-history settings held by the model (DYNA, DAMP, WAVE, DOUT records)."""

    def __init__(self):
        self.dt = None            # integration step [s]; None = the waves' step
        self.duration = None      # [s]; None = the longest wave
        self.snapshot_dt = None   # [s]; None = DEFAULT_SNAPSHOT_DT
        self.damping = None       # DampingSpec
        self.waves = []           # (direction 0..2, file, scale)
        self.out_nodes = []       # node ids with a recorded history
        self.out_elems = []       # element ids with a recorded history
        self.levels = []          # elevations [m] for the level response (DLVL)

    def is_empty(self):
        return (self.dt is None and self.duration is None and self.snapshot_dt is None
                and self.damping is None and not self.waves
                and not self.out_nodes and not self.out_elems and not self.levels)


class DynamicResult:
    """Result of a time-history analysis."""

    def __init__(self):
        self.date_analysis = None
        self.warnings = []
        self.modal = None            # ModalResult of the same system
        self.directions = (0, 1)     # directions that carry mass
        self.dt = 0.0
        self.times = None            # (steps + 1,)
        self.wave_names = ["", "", ""]
        self.wave_scales = [0.0, 0.0, 0.0]
        self.ground_acc = None       # (steps + 1, 3) [m/s2]
        self.damping = None          # DampingSpec
        self.damping_alpha_m = 0.0   # C = alpha_m M + alpha_k K
        self.damping_alpha_k = 0.0
        self.damping_ratios = None   # of the reported modes

        self.base_shear = None       # (steps + 1, 3) [N]; minus the sum of inertia forces
        self.energy = None           # (steps + 1, 4) [J]: input, kinetic, damping, strain
        self.energy_error = 0.0      # largest imbalance / largest input energy

        self.node_ids = []
        self.max_disp = None         # (nodes, 6) largest |relative displacement|
        self.max_vel = None          # (nodes, 6) largest |relative velocity|
        self.max_acc = None          # (nodes, 3) largest |absolute acceleration|
        self.elem_ids = []
        self.elem_max = None         # (elements, 12) [N, Nm], reporting signs
        self.elem_min = None

        self.node_hist = {}          # id -> {"disp": (steps+1, 6), "vel": (.., 6), "acc": (.., 3)}
        self.elem_hist = {}          # id -> (steps + 1, 12)

        # Level response (floors): the nodes from a level up to the next one
        # belong to it. Shear is the sum of the inertia forces at and above.
        self.level_z = None          # (levels,) [m], ascending
        self.level_base_z = 0.0      # elevation the first drift is measured from
        self.level_mass = None       # (levels, 3) [kg]
        self.level_shear = None      # (steps + 1, levels, 3) [N]
        self.level_disp = None       # (steps + 1, levels, 3) [m], mass-weighted mean

        self.snapshot_times = None   # (frames,)
        self.snapshot_disps = None   # (frames, nodes, 6) float32, relative

    @property
    def num_steps(self):
        return 0 if self.times is None else len(self.times) - 1

    def level_drift(self):
        """Drift angle history of the storey below each level, (steps + 1, levels, 3)."""
        below = np.concatenate(
            [np.zeros_like(self.level_disp[:, :1, :]), self.level_disp[:, :-1, :]], axis=1)
        heights = np.diff(np.concatenate([[self.level_base_z], self.level_z]))
        return (self.level_disp - below) / heights[None, :, None]


class ElemForceRecovery:
    """Member-end forces of all frame elements from nodal displacements.

    Same end forces and sign convention as the static solve, without member
    loads (a time-history analysis applies none).
    """

    def __init__(self, _elms, _ndof):
        n = len(_elms)
        self.n = n
        self.ids = [e.id for e in _elms]
        self.dofs = np.empty((n, 2 * _ndof), dtype=np.int64)
        self.kt = np.empty((n, 12, 12), dtype=np.float64)
        vert = np.empty(n, dtype=bool)
        for k, e in enumerate(_elms):
            self.dofs[k, 0:_ndof] = _ndof * e.n0.cid + np.arange(_ndof)
            self.dofs[k, _ndof:] = _ndof * e.n1.cid + np.arange(_ndof)
            self.kt[k] = np.asarray(e.ek, dtype=np.float64) @ np.asarray(e.tm, dtype=np.float64)
            vert[k] = bool(e.isVxZ) and (e.pln.vx.v[2] > 0)
        self.signs = np.where(vert[:, None], _FORCE_SIGN_VERT, _FORCE_SIGN_FLAT)

    def forces(self, _u_full):
        """(elements, 12, k) end forces for displacements (full DOF, k)."""
        if self.n == 0:
            return np.zeros((0, 12, _u_full.shape[1]), dtype=np.float64)
        ue = _u_full[self.dofs, :]                       # (n, 12, k)
        return np.matmul(self.kt, ue) * self.signs[:, :, None]


class DynamicSolve(ModalSolve):
    """Linear time-history analysis. The result is left in ``mdl.dynamic``.

    waves: {direction (0, 1, 2): (GroundMotion, scale)}
    damping: DampingSpec or None (undamped)
    """

    def __init__(self, _mdl, _waves, _dt=None, _duration=None, _damping=None,
                 _mass_load_cases=None, _vertical=False,
                 _out_nodes=(), _out_elems=(), _snapshot_dt=None, _levels=()):

        self.waves = {int(d): w for d, w in dict(_waves or {}).items()}
        if not self.waves:
            raise ValueError("Time-history analysis needs a ground motion (WAVE)")
        for d in self.waves:
            if d not in (0, 1, 2):
                raise ValueError("Ground motion direction must be X, Y or Z")
        self.dt_in = _dt
        self.duration_in = _duration
        self.damping = _damping if _damping is not None else DampingSpec()
        self.out_nodes = list(dict.fromkeys(int(i) for i in _out_nodes))
        self.out_elems = list(dict.fromkeys(int(i) for i in _out_elems))
        self.snapshot_dt = _snapshot_dt
        self.levels = sorted(set(float(z) for z in (_levels or ())))
        self.dyn = None

        # A vertical ground motion acts on vertical mass.
        vertical = bool(_vertical) or 2 in self.waves
        num_modes = max(REPORT_MODES, self.damping.max_mode())
        # ModalSolve.__init__ ends by calling self.solve(), overridden below.
        ModalSolve.__init__(self, _mdl, num_modes, _mass_load_cases, vertical)

    # ------------------------------------------------------------ restoring force

    def TangentStiffness(self, _u):
        """Tangent stiffness at displacement u (reduced system)."""
        return self.ms.kG

    def InternalForce(self, _u):
        """Restoring force at displacement u (reduced system)."""
        return self.ms.kG @ _u

    is_linear = True

    # ------------------------------------------------------------ solve

    def solve(self):

        mdl = self.mdl
        res = DynamicResult()
        res.date_analysis = str(datetime.datetime.now().strftime('%Y/%m/%d %H:%M:%S'))
        res.directions = self.directions
        res.damping = self.damping

        modal = ModalResult()
        modal.date_analysis = res.date_analysis
        modal.directions = self.directions
        modal.mass_load_cases = dict(self.mass_load_cases)
        modal.node_ids = [n.id for n in sorted(mdl.nds, key=lambda n: n.cid)]
        ms = self.SetupMassSystem(modal)
        self.SolveModes(ms, modal)
        self.ms = ms
        res.modal = modal
        # Fewer modes than reported is not news here, unless damping needs them
        # (DampingMatrix raises then).
        res.warnings.extend(w for w in modal.warnings if not w.startswith("Only "))
        res.node_ids = list(modal.node_ids)

        for d in self.waves:
            if d not in self.directions:
                raise ValueError(
                    "Ground motion in {0} needs mass in that direction".format(DIRECTION_NAMES[d])
                )

        times, ag = self.TimeAxis(res)
        K = ms.kG
        M = (ms.L @ ms.L.T).tocsc()
        C, alpha_m, alpha_k = self.DampingMatrix(M, K, modal, res)

        # Effective load of a unit ground acceleration in each direction.
        # L^T r is the mass-weighted rigid translation, so -L (L^T r) = -M r.
        P = -(ms.L @ ms.Ltr)                              # (n, 3)

        self.Integrate(res, times, ag, M, C, P)

        mdl.dynamic = res
        self.dyn = res
        return

    def TimeAxis(self, res):
        """Integration times and the ground acceleration at them."""

        dt = self.dt_in
        if dt is None:
            dt = min(w.dt for w, _ in self.waves.values())
        dt = float(dt)
        if not dt > 0.0:
            raise ValueError("Time step must be positive")
        duration = self.duration_in
        if duration is None:
            duration = max(w.duration for w, _ in self.waves.values())
        duration = float(duration)
        if not duration > 0.0:
            raise ValueError("Duration must be positive")
        steps = int(math.ceil(duration / dt - 1.0e-9))
        if steps < 1:
            raise ValueError("Duration is shorter than one time step")

        times = np.arange(steps + 1, dtype=np.float64) * dt
        ag = np.zeros((steps + 1, 3), dtype=np.float64)
        for d, (wave, scale) in self.waves.items():
            ag[:, d] = float(scale) * wave.sample(times)
            res.wave_names[d] = wave.name
            res.wave_scales[d] = float(scale)
            if dt > wave.dt * (1.0 + 1.0e-9):
                res.warnings.append(
                    "Time step {0:g} s is longer than the {1} ground motion's "
                    "sampling interval {2:g} s; peaks between steps are missed.".format(
                        dt, DIRECTION_NAMES[d], wave.dt)
                )

        t1 = float(res.modal.periods[0])
        if dt > t1 / 20.0:
            res.warnings.append(
                "Time step {0:g} s is longer than 1/20 of the first period "
                "({1:.4f} s); the response is inaccurate.".format(dt, t1)
            )

        res.dt = dt
        res.times = times
        res.ground_acc = ag
        return times, ag

    def DampingMatrix(self, M, K, modal, res):
        """C = alpha_m M + alpha_k K and the two coefficients."""

        spec = self.damping
        omegas = np.asarray(modal.omegas, dtype=np.float64)

        def omega_of(mode, period):
            if period is not None:
                return 2.0 * math.pi / period
            if mode > len(omegas):
                raise ValueError(
                    "Damping refers to mode {0}, but the model has only {1} mode(s)".format(
                        mode, len(omegas))
                )
            return float(omegas[mode - 1])

        alpha_m = 0.0
        alpha_k = 0.0
        if spec.type == DAMPING_STIFFNESS:
            alpha_k = 2.0 * spec.h1 / omega_of(spec.mode1, spec.t1)
        elif spec.type == DAMPING_RAYLEIGH:
            w1 = omega_of(spec.mode1, spec.t1)
            w2 = omega_of(spec.mode2, spec.t2)
            if abs(w1 - w2) <= 1.0e-6 * max(w1, w2):
                raise ValueError(
                    "Rayleigh damping needs two different frequencies "
                    "(the two reference modes have the same period)"
                )
            # h = alpha_m / (2 w) + alpha_k w / 2 at both frequencies
            det = w2 * w2 - w1 * w1
            alpha_m = 2.0 * w1 * w2 * (spec.h1 * w2 - spec.h2 * w1) / det
            alpha_k = 2.0 * (spec.h2 * w2 - spec.h1 * w1) / det
            if alpha_m < 0.0 or alpha_k < 0.0:
                res.warnings.append(
                    "Rayleigh damping coefficients are negative for these ratios "
                    "and frequencies; some modes get negative damping."
                )
        elif spec.type == DAMPING_NONE:
            res.warnings.append("No damping given (DAMP record or --damping): undamped analysis.")

        res.damping_alpha_m = alpha_m
        res.damping_alpha_k = alpha_k
        res.damping_ratios = alpha_m / (2.0 * omegas) + alpha_k * omegas / 2.0
        C = (alpha_m * M + alpha_k * K).tocsc()
        return C, alpha_m, alpha_k

    # ------------------------------------------------------------ integration

    def Integrate(self, res, times, ag, M, C, P):
        """Newmark integration with Newton iteration on each step.

        The linear case converges in the first iteration and keeps one
        factorization for the whole run.
        """

        mdl = self.mdl
        ms = self.ms
        n = M.shape[0]
        steps = len(times) - 1
        dt = res.dt
        beta = NEWMARK_BETA
        gamma = NEWMARK_GAMMA
        a0 = 1.0 / (beta * dt * dt)
        a1 = gamma / (beta * dt)

        post = _PostProcessor(self, res, times, ag)

        def factorize(Kt):
            Keff = (a0 * M + a1 * C + Kt).tocsc()
            try:
                return splu(
                    Keff,
                    permc_spec="MMD_AT_PLUS_A" if Keff.nnz > LARGE_SYSTEM_NNZ else "COLAMD",
                )
            except RuntimeError as ex:
                raise ValueError("Dynamic stiffness matrix is singular: {0}".format(ex))

        u = np.zeros(n, dtype=np.float64)
        v = np.zeros(n, dtype=np.float64)
        a = np.zeros(n, dtype=np.float64)
        f = self.InternalForce(u)
        p = P @ ag[0]
        lu = factorize(self.TangentStiffness(u))

        # A record that does not start at zero would leave the first state out
        # of equilibrium (a = 0 but p != 0). One step from rest, with the load
        # rising from zero, brings the structure into the record instead.
        e_in = 0.0
        e_damp = 0.0
        e_strain = 0.0
        if np.any(p != 0.0):
            u, v, a, f, lu = self._Step(
                u, v, a, np.zeros(n), p, f, M, C, lu, factorize, a0, a1, dt)
            # Work done over that step, from rest and zero force.
            e_in = 0.5 * float(p @ u)
            e_damp = 0.5 * float((C @ v) @ u)
            e_strain = 0.5 * float(f @ u)

        energy = np.zeros((steps + 1, 4), dtype=np.float64)
        fd = C @ v
        energy[0] = (e_in, 0.5 * float(v @ (M @ v)), e_damp, e_strain)
        post.add(0, u, v, a)

        for k in range(1, steps + 1):
            p_new = P @ ag[k]
            u_new, v_new, a_new, f_new, lu = self._Step(
                u, v, a, p, p_new, f, M, C, lu, factorize, a0, a1, dt)

            du = u_new - u
            fd_new = C @ v_new
            e_in += 0.5 * float((p + p_new) @ du)
            e_damp += 0.5 * float((fd + fd_new) @ du)
            e_strain += 0.5 * float((f + f_new) @ du)
            energy[k] = (e_in, 0.5 * float(v_new @ (M @ v_new)), e_damp, e_strain)

            u, v, a, f, p, fd = u_new, v_new, a_new, f_new, p_new, fd_new
            if not np.all(np.isfinite(u)):
                raise ValueError(
                    "Time-history analysis diverged at t = {0:.4f} s".format(times[k])
                )
            post.add(k, u, v, a)

        post.finish()
        res.energy = energy
        scale = float(np.max(np.abs(energy[:, 0])))
        imbalance = energy[:, 0] - energy[:, 1] - energy[:, 2] - energy[:, 3]
        res.energy_error = float(np.max(np.abs(imbalance))) / scale if scale > 0.0 else 0.0

    def _Step(self, u, v, a, p, p_new, f, M, C, lu, factorize, a0, a1, dt):
        """One Newmark step; returns the new state and the factorization in use."""

        beta = NEWMARK_BETA
        gamma = NEWMARK_GAMMA
        u_new = u.copy()
        f_new = f
        for it in range(self.max_iterations):
            a_new = a0 * (u_new - u) - v / (beta * dt) - (0.5 / beta - 1.0) * a
            v_new = v + dt * ((1.0 - gamma) * a + gamma * a_new)
            R = p_new - M @ a_new - C @ v_new - f_new
            if it > 0 and self.Converged(R, p_new, f_new):
                break
            if not self.is_linear and it > 0:
                lu = factorize(self.TangentStiffness(u_new))
            u_new = u_new + lu.solve(R)
            f_new = self.InternalForce(u_new)
            if self.is_linear:
                a_new = a0 * (u_new - u) - v / (beta * dt) - (0.5 / beta - 1.0) * a
                v_new = v + dt * ((1.0 - gamma) * a + gamma * a_new)
                break
        else:
            raise ValueError("Time-history analysis did not converge")
        return u_new, v_new, a_new, f_new, lu

    max_iterations = 30

    def Converged(self, R, p, f):
        ref = max(float(np.linalg.norm(p)), float(np.linalg.norm(f)), 1.0)
        return float(np.linalg.norm(R)) <= 1.0e-8 * ref


class _PostProcessor:
    """Collects peaks, histories and snapshots while the integration runs."""

    def __init__(self, solver, res, times, ag):
        mdl = solver.mdl
        ms = solver.ms
        self.res = res
        self.ag = ag
        self.ndof = solver.ndof
        self.T = ms.T
        self.n_red = ms.kG.shape[0]
        self.reduced_dofs = np.asarray(ms.reduced_dofs, dtype=np.int64)
        self.n_full = solver.num_row
        nn = len(mdl.nds)
        steps = len(times) - 1

        self.buf_k = []
        self.buf = [np.zeros((self.n_red, POST_CHUNK)) for _ in range(3)]

        res.max_disp = np.zeros((nn, 6))
        res.max_vel = np.zeros((nn, 6))
        res.max_acc = np.zeros((nn, 3))

        # Mass that the ground acceleration acts on: free translations only
        # (mass on a supported DOF moves with the ground).
        mass = np.zeros((nn, 3))
        fixed = np.zeros((nn, 3), dtype=bool)
        for c in mdl.cons:
            for d in range(3):
                if c.csts[d]:
                    fixed[c.nd.cid, d] = True
        for d in solver.directions:
            mass[:, d] = np.where(fixed[:, d], 0.0, modal_mass(res))
        self.mass = mass
        res.base_shear = np.zeros((steps + 1, 3))

        self.recovery = ElemForceRecovery(mdl.elms, solver.ndof)
        res.elem_ids = list(self.recovery.ids)
        ne = self.recovery.n
        res.elem_max = np.full((ne, 12), -np.inf)
        res.elem_min = np.full((ne, 12), np.inf)

        node_cid = {n.id: n.cid for n in mdl.nds}
        missing = [i for i in solver.out_nodes if i not in node_cid]
        if missing:
            raise ValueError("Output node(s) not found: {0}".format(missing))
        out_nodes = list(solver.out_nodes)
        if not out_nodes and not solver.out_elems:
            # Nothing asked for: record the top of the structure.
            top = max(mdl.nds, key=lambda n: (n.z, -n.id))
            out_nodes = [top.id]
        self.hist_nodes = [(i, node_cid[i]) for i in out_nodes]
        for i, _ in self.hist_nodes:
            res.node_hist[i] = {
                "disp": np.zeros((steps + 1, 6)),
                "vel": np.zeros((steps + 1, 6)),
                "acc": np.zeros((steps + 1, 3)),
            }
        elem_index = {eid: k for k, eid in enumerate(self.recovery.ids)}
        missing = [i for i in solver.out_elems if i not in elem_index]
        if missing:
            raise ValueError("Output element(s) not found: {0}".format(missing))
        self.hist_elems = [(i, elem_index[i]) for i in solver.out_elems]
        for i, _ in self.hist_elems:
            res.elem_hist[i] = np.zeros((steps + 1, 12))

        self.level_of = None
        if solver.levels:
            self._setup_levels(solver, res, steps)

        snap_dt = solver.snapshot_dt
        if snap_dt is None:
            snap_dt = DEFAULT_SNAPSHOT_DT
        every = max(1, int(round(float(snap_dt) / res.dt)))
        if steps // every + 1 > MAX_SNAPSHOTS:
            every = int(math.ceil(steps / float(MAX_SNAPSHOTS - 1)))
        self.snap_every = every
        frames = steps // every + 1
        res.snapshot_times = times[::every][:frames].copy()
        res.snapshot_disps = np.zeros((frames, nn, 6), dtype=np.float32)

    def _setup_levels(self, solver, res, steps):
        mdl = solver.mdl
        z = np.asarray(solver.levels, dtype=np.float64)
        node_z = np.zeros(len(mdl.nds))
        for n in mdl.nds:
            node_z[n.cid] = n.z
        # The highest level at or below each node; -1 below the first level.
        level_of = np.searchsorted(z - LEVEL_TOLERANCE, node_z, side="right") - 1
        supported = [c.nd.z for c in mdl.cons if any(c.csts[0:3])]
        base = float(min(supported)) if supported else float(np.min(node_z))
        if not z[0] > base + LEVEL_TOLERANCE:
            raise ValueError(
                "The lowest level ({0:g} m) must be above the supports ({1:g} m)".format(z[0], base)
            )
        nl = len(z)
        mass = np.zeros((nl, 3))
        count = np.zeros(nl)
        for i in range(nl):
            sel = level_of == i
            mass[i] = np.sum(self.mass[sel], axis=0)
            count[i] = np.count_nonzero(sel)
        empty = [float(z[i]) for i in range(nl) if count[i] == 0]
        if empty:
            raise ValueError("No node belongs to level(s) at z = {0}".format(empty))
        self.level_of = level_of
        self.level_count = count
        res.level_z = z
        res.level_base_z = base
        res.level_mass = mass
        res.level_shear = np.zeros((steps + 1, nl, 3))
        res.level_disp = np.zeros((steps + 1, nl, 3))

    def _flush_levels(self, ks, Un, Aabs):
        res = self.res
        nl = len(res.level_z)
        force = np.zeros((len(ks), nl, 3))
        for i in range(nl):
            sel = self.level_of == i
            m = self.mass[sel]                               # (nodes, 3)
            force[:, i, :] = -np.einsum("nd,ndm->md", m, Aabs[sel])
            total = res.level_mass[i]
            for d in range(3):
                if total[d] > 0.0:
                    res.level_disp[ks, i, d] = (m[:, d] @ Un[sel, d, :]) / total[d]
                else:
                    res.level_disp[ks, i, d] = np.mean(Un[sel, d, :], axis=0)
        # Storey shear below a level: everything at and above it.
        res.level_shear[ks] = np.cumsum(force[:, ::-1, :], axis=1)[:, ::-1, :]

    def add(self, k, u, v, a):
        j = len(self.buf_k)
        self.buf[0][:, j] = u
        self.buf[1][:, j] = v
        self.buf[2][:, j] = a
        self.buf_k.append(k)
        if len(self.buf_k) == POST_CHUNK:
            self.flush()

    def finish(self):
        self.flush()
        res = self.res
        if res.elem_max.size:
            res.elem_max[~np.isfinite(res.elem_max)] = 0.0
            res.elem_min[~np.isfinite(res.elem_min)] = 0.0

    def _full(self, x):
        if self.T is not None:
            return np.asarray(self.T @ x)
        return x

    def flush(self):
        m = len(self.buf_k)
        if m == 0:
            return
        res = self.res
        ks = np.asarray(self.buf_k, dtype=np.int64)
        nn = res.max_disp.shape[0]
        U = self._full(self.buf[0][:, :m])
        V = self._full(self.buf[1][:, :m])
        A = self._full(self.buf[2][:, :m])

        Un = U.reshape(nn, self.ndof, m)
        Vn = V.reshape(nn, self.ndof, m)
        # Absolute acceleration = relative + ground, on the translations.
        Aabs = A.reshape(nn, self.ndof, m)[:, 0:3, :] + self.ag[ks].T[None, :, :]

        np.maximum(res.max_disp, np.max(np.abs(Un), axis=2), out=res.max_disp)
        np.maximum(res.max_vel, np.max(np.abs(Vn), axis=2), out=res.max_vel)
        np.maximum(res.max_acc, np.max(np.abs(Aabs), axis=2), out=res.max_acc)

        res.base_shear[ks] = -np.einsum("nd,ndm->md", self.mass, Aabs)
        if self.level_of is not None:
            self._flush_levels(ks, Un, Aabs)

        F = self.recovery.forces(U)
        if F.shape[0]:
            np.maximum(res.elem_max, np.max(F, axis=2), out=res.elem_max)
            np.minimum(res.elem_min, np.min(F, axis=2), out=res.elem_min)

        for nid, cid in self.hist_nodes:
            h = res.node_hist[nid]
            h["disp"][ks] = Un[cid].T
            h["vel"][ks] = Vn[cid].T
            h["acc"][ks] = Aabs[cid].T
        for eid, idx in self.hist_elems:
            res.elem_hist[eid][ks] = F[idx].T

        sel = np.nonzero(ks % self.snap_every == 0)[0]
        if len(sel):
            frames = ks[sel] // self.snap_every
            ok = frames < res.snapshot_disps.shape[0]
            res.snapshot_disps[frames[ok]] = np.transpose(Un[:, :, sel[ok]], (2, 0, 1))

        self.buf_k = []


def modal_mass(res):
    """Nodal mass [kg] by computational node id, from the result's modal part."""
    return np.asarray(res.modal.node_mass_kg, dtype=np.float64)


def FormatDynamicResults(_mdl, _histories=True):
    """Text of the time-history result (the .dyn file)."""

    res = getattr(_mdl, "dynamic", None)
    if res is None:
        raise ValueError("Model has no time-history analysis result")

    modal = res.modal
    dirs = [DIRECTION_NAMES[d] for d in res.directions]
    sources = [
        "LC {0} x {1:g}".format(lc, f) for lc, f in sorted(modal.mass_load_cases.items())
    ]
    if modal.num_nodal_masses:
        sources.append("NMAS ({0})".format(modal.num_nodal_masses))
    spec = res.damping
    if spec.type == DAMPING_STIFFNESS:
        damping = "STIFFNESS PROPORTIONAL, h = {0:g}".format(spec.h1)
    elif spec.type == DAMPING_RAYLEIGH:
        damping = "RAYLEIGH, h1 = {0:g}, h2 = {1:g}".format(spec.h1, spec.h2)
    else:
        damping = "NONE"

    lns = ""
    lns += "# --- HEADER OUTPUT --- \n"
    lns += "# DATE OF ANALYSIS: " + str(res.date_analysis or "") + "\n"
    lns += "# TYPE OF ANALYSIS: TIME HISTORY (LINEAR, NEWMARK BETA = 1/4)\n"
    lns += "# MASS SOURCE: " + ", ".join(sources) + "\n"
    lns += "# MASS DIRECTIONS: " + ", ".join(dirs) + "\n"
    lns += "# TOTAL MASS ON FREE DOF (t): " + ", ".join(
        "{0}={1:.4f}".format(DIRECTION_NAMES[d], modal.total_mass_kg[d] * 1e-3)
        for d in res.directions
    ) + "\n"
    lns += "# TIME STEP (s): {0:g}, STEPS: {1}, DURATION (s): {2:g}\n".format(
        res.dt, res.num_steps, res.times[-1])
    for d in range(3):
        if res.wave_names[d] or res.wave_scales[d]:
            lns += "# GROUND MOTION {0}: {1}, SCALE {2:g}, PEAK {3:.4f} m/s2\n".format(
                DIRECTION_NAMES[d], res.wave_names[d], res.wave_scales[d],
                float(np.max(np.abs(res.ground_acc[:, d]))))
    lns += "# DAMPING: {0} (C = {1:.6g} M + {2:.6g} K)\n".format(
        damping, res.damping_alpha_m, res.damping_alpha_k)
    lns += "# ENERGY BALANCE ERROR: {0:.3e}\n".format(res.energy_error)
    for w in res.warnings:
        lns += "# WARNING: " + w + "\n"
    lns += "\n"

    lns += "### <TIME HISTORY ANALYSIS> ### \n\n"

    lns += "# --- NATURAL PERIOD AND DAMPING RATIO (MODE) ---\n"
    lns += "#   MODE,       PERIOD,         FREQ,            H\n"
    lns += "#                  (s),         (Hz)\n"
    for i in range(modal.num_modes):
        lns += "MODE,{0:>3}, {1:>12.5f}, {2:>12.5f}, {3:>12.5f}\n".format(
            i + 1, modal.periods[i], modal.frequencies[i], res.damping_ratios[i])
    lns += "\n"

    lns += "# --- MAXIMUM BASE SHEAR (BSMX) ---\n"
    lns += "#   Base shear = -(sum of mass x absolute acceleration) on the free DOF\n"
    lns += "#   CB: base shear / (total mass x g)\n"
    lns += "#    DIR,            V,         TIME,           CB\n"
    lns += "#                 (kN),          (s)\n"
    g = 9.80665
    for d in res.directions:
        k = int(np.argmax(np.abs(res.base_shear[:, d])))
        vmax = float(res.base_shear[k, d])
        weight = float(modal.total_mass_kg[d]) * g
        lns += "BSMX, {0:>3}, {1:>12.4f}, {2:>12.4f}, {3:>12.5f}\n".format(
            DIRECTION_NAMES[d], vmax * 1e-3, res.times[k],
            abs(vmax) / weight if weight > 0.0 else 0.0)
    lns += "\n"

    if res.level_z is not None:
        drift = np.max(np.abs(res.level_drift()), axis=0)
        shear = np.max(np.abs(res.level_shear), axis=0)
        disp = np.max(np.abs(res.level_disp), axis=0)
        lns += "# --- MAXIMUM LEVEL RESPONSE (LVMX) ---\n"
        lns += "#   A level takes the nodes from its elevation up to the next level\n"
        lns += "#   Q: shear of the storey below the level (sum of inertia forces at and above)\n"
        lns += "#   D: mass-weighted mean displacement.  R: drift angle of the storey below,\n"
        lns += "#   (D - D of the level below) / storey height; first storey from z = {0:g} m\n".format(res.level_base_z)
        lns += "#  LEVEL,          Z,       MASS,           QX,           QY,           DX,           DY,           RX,           RY,    1/RX,    1/RY\n"
        lns += "#                (m),        (t),         (kN),         (kN),          (m),          (m),        (rad),        (rad)\n"
        for i in range(len(res.level_z)):
            props = ["LVMX", "{0:>5}".format(i + 1), "{0:>10.4f}".format(res.level_z[i]),
                     "{0:>10.4f}".format(float(np.max(res.level_mass[i])) * 1e-3)]
            props.extend("{0:>12.4f}".format(v * 1e-3) for v in shear[i, 0:2])
            props.extend("{0:>12.5e}".format(v) for v in disp[i, 0:2])
            props.extend("{0:>12.5e}".format(v) for v in drift[i, 0:2])
            props.extend("{0:>7.0f}".format(1.0 / v) if v > 1.0e-12 else "{0:>7}".format("-")
                         for v in drift[i, 0:2])
            lns += ", ".join(props) + "\n"
        lns += "\n"

    order = np.argsort(np.asarray(res.node_ids))
    lns += "# --- MAXIMUM NODAL RESPONSE (NMAX) ---\n"
    lns += "#   Largest absolute values. D, V: relative to the ground. A: absolute acceleration\n"
    lns += "#   NODE,           DX,           DY,           DZ,           VX,           VY,           VZ,           AX,           AY,           AZ\n"
    lns += "#                  (m),          (m),          (m),        (m/s),        (m/s),        (m/s),       (m/s2),       (m/s2),       (m/s2)\n"
    for k in order:
        props = ["NMAX", "{0:>6}".format(res.node_ids[k])]
        for arr in (res.max_disp[k, 0:3], res.max_vel[k, 0:3], res.max_acc[k, 0:3]):
            props.extend("{0:>12.5e}".format(v) for v in arr)
        lns += ", ".join(props) + "\n"
    lns += "\n"

    lns += "# --- ELEMENT FORCE ENVELOPE (EMAX, EMIN) ---\n"
    lns += "#   Member-end forces, same signs as the static result (EFRC)\n"
    lns += "#   ELEM,         Ni,        Qyi,        Qzi,        Mxi,        Myi,        Mzi,         Nj,        Qyj,        Qzj,        Mxj,        Myj,        Mzj\n"
    lns += "#               (kN),       (kN),       (kN),      (kNm),      (kNm),      (kNm),       (kN),       (kN),       (kN),      (kNm),      (kNm),      (kNm)\n"
    for k in np.argsort(np.asarray(res.elem_ids)):
        for tag, arr in (("EMAX", res.elem_max), ("EMIN", res.elem_min)):
            props = [tag, "{0:>6}".format(res.elem_ids[k])]
            props.extend("{0:>10.4f}".format(v * 1e-3) for v in arr[k])
            lns += ", ".join(props) + "\n"
    lns += "\n"

    if not _histories:
        return lns

    lns += "# --- GROUND ACCELERATION AND BASE SHEAR HISTORY (THBS) ---\n"
    lns += "#         TIME,          AGX,          AGY,          AGZ,           VX,           VY,           VZ\n"
    lns += "#          (s),       (m/s2),       (m/s2),       (m/s2),         (kN),         (kN),         (kN)\n"
    for k in range(len(res.times)):
        props = ["THBS", "{0:>10.4f}".format(res.times[k])]
        props.extend("{0:>12.5e}".format(v) for v in res.ground_acc[k])
        props.extend("{0:>12.5e}".format(v * 1e-3) for v in res.base_shear[k])
        lns += ", ".join(props) + "\n"
    lns += "\n"

    if res.node_hist:
        lns += "# --- NODE HISTORY (THND) ---\n"
        lns += "#   D, V: relative to the ground. A: absolute acceleration\n"
        lns += "#   NODE,       TIME,           DX,           DY,           DZ,           VX,           VY,           VZ,           AX,           AY,           AZ\n"
        lns += "#                (s),          (m),          (m),          (m),        (m/s),        (m/s),        (m/s),       (m/s2),       (m/s2),       (m/s2)\n"
        for nid in sorted(res.node_hist):
            h = res.node_hist[nid]
            for k in range(len(res.times)):
                props = ["THND", "{0:>6}".format(nid), "{0:>10.4f}".format(res.times[k])]
                for arr in (h["disp"][k, 0:3], h["vel"][k, 0:3], h["acc"][k]):
                    props.extend("{0:>12.5e}".format(v) for v in arr)
                lns += ", ".join(props) + "\n"
            lns += "\n"

    if res.elem_hist:
        lns += "# --- ELEMENT FORCE HISTORY (THEL) ---\n"
        lns += "#   ELEM,       TIME,         Ni,        Qyi,        Qzi,        Mxi,        Myi,        Mzi,         Nj,        Qyj,        Qzj,        Mxj,        Myj,        Mzj\n"
        lns += "#                (s),       (kN),       (kN),       (kN),      (kNm),      (kNm),      (kNm),       (kN),       (kN),       (kN),      (kNm),      (kNm),      (kNm)\n"
        for eid in sorted(res.elem_hist):
            h = res.elem_hist[eid]
            for k in range(len(res.times)):
                props = ["THEL", "{0:>6}".format(eid), "{0:>10.4f}".format(res.times[k])]
                props.extend("{0:>10.4f}".format(v * 1e-3) for v in h[k])
                lns += ", ".join(props) + "\n"
            lns += "\n"

    lns += "# --- ENERGY HISTORY (THEN) ---\n"
    lns += "#         TIME,        INPUT,      KINETIC,      DAMPING,       STRAIN\n"
    lns += "#          (s),         (kJ),         (kJ),         (kJ),         (kJ)\n"
    for k in range(len(res.times)):
        props = ["THEN", "{0:>10.4f}".format(res.times[k])]
        props.extend("{0:>12.5e}".format(v * 1e-3) for v in res.energy[k])
        lns += ", ".join(props) + "\n"
    lns += "\n"

    return lns
