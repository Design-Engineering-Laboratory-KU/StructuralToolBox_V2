"""Eigenvalue analysis: natural periods, frequencies and mode shapes.

Solves K phi = omega^2 M phi with the same stiffness, MPC transformation and
support constraints as the static solve. M is a lumped mass matrix on the
nodal translations, built from

- the vertical nodal loads of the chosen load cases divided by g, and
- the masses added at nodes with NMAS records.

Units are N, m and kg throughout, so omega comes out in rad/s.
"""

import datetime
import math

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import ArpackError, LinearOperator, eigsh, splu

import common
from solve import DENSE_EIGEN_MAX_DOF, LARGE_SYSTEM_NNZ, Solve

DEFAULT_NUM_MODES = 6

# Modes whose 1/omega^2 falls this far below the first mode's are numerical
# zeros of the mass matrix, not vibration modes.
MODE_REL_TOL = 1.0e-12

DIRECTION_NAMES = ("X", "Y", "Z")


class ModalResult:
    """Result of one eigenvalue analysis (all arrays are ordered by mode)."""

    def __init__(self):
        self.date_analysis = None
        self.directions = ()        # indices into DIRECTION_NAMES carrying mass
        self.mass_load_cases = {}   # {load case id: factor}
        self.num_nodal_masses = 0   # NMAS records used
        self.node_ids = []          # node ids, ordered by computational id
        self.node_mass_kg = None    # (nodes,) mass lumped at each node
        self.total_mass_kg = None   # (3,) mass on the free DOF, per direction
        self.omegas = None          # (modes,) rad/s
        self.periods = None         # (modes,) s
        self.frequencies = None     # (modes,) Hz
        self.participation = None   # (modes, 3) for shapes scaled to max = 1
        self.effective_mass_ratio = None  # (modes, 3)
        self.shapes = None          # (modes, nodes, 6), largest translation = +1
        self.warnings = []

    @property
    def num_modes(self):
        return 0 if self.omegas is None else len(self.omegas)

    def cumulative_mass_ratio(self):
        return np.cumsum(self.effective_mass_ratio, axis=0)

    def node_shape(self, mode_index, node_id):
        """(dx, dy, dz, rx, ry, rz) of a node in mode ``mode_index`` (0-based)."""
        return self.shapes[mode_index, self.node_ids.index(node_id), :]


class MassSystem:
    """The solved system of a model with mass: K (supports applied, MPC slaves
    eliminated), its LU factorization and the mass matrix as M = L L^T."""

    def __init__(self):
        self.kG = None            # csc, reduced
        self.lu = None
        self.L = None             # csc, (reduced DOF, mass columns)
        self.Ltr = None           # L^T r for unit translations in X, Y, Z
        self.T = None             # full = T @ reduced; None without MPC
        self.reduced_dofs = None  # full-system DOF of each reduced row
        self.free = None          # 1.0 on free rows, 0.0 on supported rows
        self.phi = None           # mass-normalised mode shapes (reduced)


class ModalSolve(Solve):
    """Eigenvalue analysis of a model. The result is left in ``mdl.modal``.

    mass_load_cases: {load case id: factor}; the downward nodal loads of these
        cases become mass (load / g). Empty or None uses NMAS masses only.
    vertical: also put the mass on the Z translations.
    """

    def __init__(self, _mdl, _num_modes=DEFAULT_NUM_MODES, _mass_load_cases=None,
                 _vertical=False):

        if int(_num_modes) < 1:
            raise ValueError("number of modes must be 1 or more")

        self.num_modes = int(_num_modes)
        self.mass_load_cases = dict(_mass_load_cases or {})
        self.directions = (0, 1, 2) if _vertical else (0, 1)
        self.result = None

        # Solve.__init__ ends by calling self.solve(), overridden below.
        Solve.__init__(self, _mdl)

    def solve(self):

        mdl = self.mdl
        res = ModalResult()
        res.date_analysis = str(datetime.datetime.now().strftime('%Y/%m/%d %H:%M:%S'))
        res.directions = self.directions
        res.mass_load_cases = dict(self.mass_load_cases)
        res.node_ids = [n.id for n in sorted(mdl.nds, key=lambda n: n.cid)]

        ms = self.SetupMassSystem(res)
        self.SolveModes(ms, res)

        self.result = res
        mdl.modal = res

        return

    def SetupMassSystem(self, res):
        """Reduced stiffness, its factorization and the factored mass matrix.

        The time-history solve builds on the same system, so that the periods
        it sees are those of the eigenvalue analysis.
        """

        mdl = self.mdl

        kG = self.CreateGlobalStiffMX(apply_constraints=False)
        n_full = self.num_row
        if n_full == 0:
            raise ValueError("Model has no nodes")

        node_mass = self.NodalMasses(res)
        res.node_mass_kg = node_mass
        if not float(np.sum(node_mass)) > 0.0:
            raise ValueError(
                "Model has no mass: add NMAS records or give load cases whose "
                "vertical loads define the mass"
            )

        # Lumped mass on the translations, as its square root so that
        # M = S S^T stays factored through the MPC transformation.
        dofs = []
        roots = []
        for d in self.directions:
            idx = np.nonzero(node_mass > 0.0)[0]
            dofs.append(self.ndof * idx + d)
            roots.append(np.sqrt(node_mass[idx]))
        dofs = np.concatenate(dofs)
        roots = np.concatenate(roots)
        S = sp.coo_matrix(
            (roots, (dofs, np.arange(len(dofs)))), shape=(n_full, len(dofs))
        ).tocsr()

        dummy = np.zeros((n_full, 1), dtype=np.float64)
        kG, _, T, reduced_dofs = self.ReduceSystem(kG, dummy)
        L = (T.T @ S).tocsr() if T is not None else S

        n = kG.shape[0]
        free = np.ones(n, dtype=np.float64)
        free[self.constrained_rows] = 0.0
        L = (sp.diags(free) @ L).tocsc()
        # Columns left empty carry mass that sits entirely on supported DOF.
        L = L[:, np.diff(L.indptr) > 0]
        if L.shape[1] == 0:
            raise ValueError("All mass is on supported degrees of freedom")

        kG = kG.tocsc()
        try:
            lu = splu(
                kG,
                permc_spec="MMD_AT_PLUS_A" if kG.nnz > LARGE_SYSTEM_NNZ else "COLAMD",
            )
        except RuntimeError as ex:
            raise ValueError("Model stiffness matrix is singular: {0}".format(ex))

        # Inertia forces of a unit acceleration in each direction: a mechanism
        # they can excite has no finite period.
        r = np.zeros((n, 3), dtype=np.float64)
        reduced_dofs = np.asarray(reduced_dofs, dtype=np.int64)
        for d in range(3):
            r[reduced_dofs % self.ndof == d, d] = 1.0
        Ltr = L.T @ r                      # (mass columns, 3)
        inertia = L @ Ltr[:, list(self.directions)]
        try:
            self.CheckStability(kG, inertia, lu)
        except ValueError:
            raise ValueError(
                "Model is unstable: a mechanism carries mass, so its natural "
                "period is not finite. Add supports or lateral resistance."
            ) from None

        ms = MassSystem()
        ms.kG = kG
        ms.lu = lu
        ms.L = L
        ms.Ltr = Ltr
        ms.T = T
        ms.reduced_dofs = reduced_dofs
        ms.free = free
        return ms

    def SolveModes(self, ms, res):
        """Eigenpairs of the mass system; fills the modal result."""

        mdl = self.mdl
        L = ms.L
        lu = ms.lu
        Ltr = ms.Ltr
        T = ms.T

        mu, Y = self.MassModes(L, lu)

        order = np.argsort(-mu)
        mu = mu[order]
        Y = Y[:, order]
        if not np.all(np.isfinite(mu)) or not mu[0] > 0.0:
            raise ValueError("Eigenvalue analysis failed: no positive vibration mode")
        keep = mu > MODE_REL_TOL * mu[0]
        mu = mu[keep][:self.num_modes]
        Y = Y[:, keep][:, :self.num_modes]
        if len(mu) < self.num_modes:
            res.warnings.append(
                "Only {0} mode(s) exist for the {1} mass degree(s) of freedom "
                "({2} requested).".format(len(mu), L.shape[1], self.num_modes)
            )

        # With M = L L^T and y = L^T phi, K phi = omega^2 M phi becomes
        # (L^T K^-1 L) y = mu y with mu = 1 / omega^2, and unit y gives
        # mass-normalised phi = K^-1 L y / mu.
        phi = lu.solve(np.asarray(L @ Y, dtype=np.float64)) / mu[None, :]
        beta = Y.T @ Ltr                    # (modes, 3), mass-normalised
        total = np.sum(Ltr * Ltr, axis=0)   # (3,)

        ms.phi = np.asarray(phi)   # reduced system, mass-normalised
        if T is not None:
            phi = T @ phi
        phi = np.asarray(phi)

        n_modes = len(mu)
        shapes = phi.T.reshape(n_modes, len(mdl.nds), self.ndof).copy()
        participation = np.zeros((n_modes, 3), dtype=np.float64)
        for i in range(n_modes):
            trans = shapes[i, :, 0:3]
            flat = int(np.argmax(np.abs(trans)))
            peak = float(trans.reshape(-1)[flat])
            if abs(peak) > 0.0:
                shapes[i] /= peak
                participation[i] = beta[i] * peak

        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = np.where(total > 0.0, beta ** 2 / total, 0.0)

        res.total_mass_kg = total
        res.omegas = 1.0 / np.sqrt(mu)
        res.frequencies = res.omegas / (2.0 * math.pi)
        res.periods = 1.0 / res.frequencies
        res.participation = participation
        res.effective_mass_ratio = ratio
        res.shapes = shapes

        return

    def NodalMasses(self, _res):
        """Mass lumped at each node [kg], indexed by computational node id."""

        mdl = self.mdl
        mass = np.zeros(len(mdl.nds), dtype=np.float64)

        if self.mass_load_cases:
            lcs = list(mdl.lcs or [])
            missing = [lc for lc in self.mass_load_cases if lc not in lcs]
            if missing:
                raise ValueError(
                    "Mass load case(s) not found in the model: {0}".format(sorted(missing))
                )
            lm = self.CreateLoadMx(apply_constraints=False)
            lm = lm.toarray() if hasattr(lm, "toarray") else np.asarray(lm)
            fz = np.zeros(len(mdl.nds), dtype=np.float64)
            for lc, factor in self.mass_load_cases.items():
                fz += float(factor) * lm[2::self.ndof, lcs.index(lc)]
            from_loads = -fz / common.GRAVITY
            # Compare against the size of the loads so that round-off around
            # zero is not reported as uplift.
            tol = 1.0e-9 * max(float(np.max(np.abs(from_loads))), 1.0)
            upward = from_loads < -tol
            if np.any(upward):
                ids = [n.id for n in mdl.nds if upward[n.cid]]
                _res.warnings.append(
                    "Upward load at {0} node(s) gives negative mass; taken as zero "
                    "(node {1}{2}).".format(
                        len(ids), ", ".join(str(i) for i in ids[:5]),
                        ", ..." if len(ids) > 5 else "",
                    )
                )
            mass += np.where(from_loads > tol, from_loads, 0.0)

        nmass = getattr(mdl, "nmass", None) or []
        for nm in nmass:
            mass[nm.nd.cid] += nm.mass
        _res.num_nodal_masses = len(nmass)

        return mass

    def MassModes(self, _L, _lu):
        """Largest eigenpairs of L^T K^-1 L, i.e. the longest periods."""

        m = _L.shape[1]
        k = min(self.num_modes, m)

        if m <= DENSE_EIGEN_MAX_DOF or k >= m - 1:
            A = _L.T @ _lu.solve(_L.toarray())
            A = 0.5 * (A + A.T)
            try:
                return np.linalg.eigh(A)
            except np.linalg.LinAlgError as ex:
                raise ValueError("Eigenvalue analysis failed: {0}".format(ex))

        def matvec(y):
            return _L.T @ _lu.solve(np.asarray(_L @ y, dtype=np.float64).reshape(-1))

        op = LinearOperator((m, m), matvec=matvec, dtype=np.float64)
        try:
            return eigsh(op, k=k, which="LA", tol=1.0e-10)
        except (ArpackError, RuntimeError, ValueError) as ex:
            raise ValueError("Eigenvalue analysis failed: {0}".format(ex))


def FormatModalResults(_mdl):
    """Text of the eigenvalue analysis result (the .eig file)."""

    res = getattr(_mdl, "modal", None)
    if res is None:
        raise ValueError("Model has no eigenvalue analysis result")

    dirs = [DIRECTION_NAMES[d] for d in res.directions]
    sources = [
        "LC {0} x {1:g}".format(lc, f) for lc, f in sorted(res.mass_load_cases.items())
    ]
    if res.num_nodal_masses:
        sources.append("NMAS ({0})".format(res.num_nodal_masses))

    lns = ""
    lns += "# --- HEADER OUTPUT --- \n"
    lns += "# DATE OF ANALYSIS: " + str(res.date_analysis or "") + "\n"
    lns += "# TYPE OF ANALYSIS: EIGENVALUE (NATURAL FREQUENCY)\n"
    lns += "# MASS SOURCE: " + ", ".join(sources) + "\n"
    lns += "# MASS DIRECTIONS: " + ", ".join(dirs) + "\n"
    lns += "# TOTAL MASS ON FREE DOF (t): " + ", ".join(
        "{0}={1:.4f}".format(DIRECTION_NAMES[d], res.total_mass_kg[d] * 1e-3)
        for d in res.directions
    ) + "\n"
    for w in res.warnings:
        lns += "# WARNING: " + w + "\n"
    lns += "\n"

    lns += "### <EIGENVALUE ANALYSIS> ### \n\n"

    lns += "# --- NATURAL PERIOD (MODE) ---\n"
    lns += "#   BETA: participation factor for the mode shape scaled to max. translation = 1\n"
    lns += "#   MEFF: effective mass ratio, SUM: cumulative\n"
    head = ["#   MODE", "{0:>12}".format("PERIOD"), "{0:>12}".format("FREQ"), "{0:>12}".format("OMEGA")]
    unit = ["#       ", "{0:>12}".format("(s)"), "{0:>12}".format("(Hz)"), "{0:>12}".format("(rad/s)")]
    for prefix in ("BETA_", "MEFF_", "SUM_"):
        for dn in dirs:
            head.append("{0:>9}".format(prefix + dn))
            unit.append("{0:>9}".format(""))
    lns += ", ".join(head) + "\n"
    lns += ", ".join(unit).rstrip(", ") + "\n"
    cum = res.cumulative_mass_ratio()
    for i in range(res.num_modes):
        props = [
            "MODE,{0:>3}".format(i + 1),
            "{0:>12.5f}".format(res.periods[i]),
            "{0:>12.5f}".format(res.frequencies[i]),
            "{0:>12.5f}".format(res.omegas[i]),
        ]
        for arr in (res.participation, res.effective_mass_ratio, cum):
            for d in res.directions:
                props.append("{0:>9.4f}".format(arr[i, d]))
        lns += ", ".join(props) + "\n"
    lns += "\n"

    lns += "# --- NODAL MASS (MASS) ---\n"
    lns += "#    NODE ID,       MASS\n"
    lns += "#                    (t)\n"
    by_id = sorted(zip(res.node_ids, res.node_mass_kg))
    for nid, m in by_id:
        if m > 0.0:
            lns += "MASS, {0:>6}, {1:>10.4f}\n".format(nid, m * 1e-3)
    lns += "\n"

    lns += "# --- MODE SHAPE (MSHP) ---\n"
    lns += "#   MODE,   NODE,           DX,           DY,           DZ,           RX,           RY,           RZ\n"
    lns += "#   (max. translation of each mode = 1; rotations in rad per unit translation [m])\n"
    order = np.argsort(np.asarray(res.node_ids))
    for i in range(res.num_modes):
        for k in order:
            props = ["MSHP", "{0:>4}".format(i + 1), "{0:>6}".format(res.node_ids[k])]
            for v in res.shapes[i, k, :]:
                props.append("{0:>12.5e}".format(v))
            lns += ", ".join(props) + "\n"
        lns += "\n"

    return lns
