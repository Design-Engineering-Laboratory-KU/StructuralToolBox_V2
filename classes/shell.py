"""Flat shell elements (membrane + plate bending) for plates, walls and slabs.

Units are SI throughout (N, m). Each node keeps the 6 degrees of freedom of the
frame model, so that a shell shares nodes with members without any coupling
element.

Element
    4-node quadrilateral and 3-node triangle, flat. A warped quadrilateral is
    projected on its mean plane and the offsets are bridged by rigid links.
    membrane   quadrilateral: bilinear + incompatible modes (QM6)
               triangle: constant strain
    bending    Mindlin-Reissner plate, MITC4 / MITC3 shear interpolation
    drilling   penalty tying the nodal rotation about the normal to the
               in-plane rotation of the membrane field

Section
    Stiffness as the matrices A (membrane), B (coupling), D (bending) and
    S (transverse shear) of a laminate. A homogeneous isotropic plate is the
    one-layer case.

The element shape (strain-displacement) and the section law are kept apart:
`PlateSection` gives A, B, D, S, and `ShellBatch` only integrates them. An
elasto-plastic section would replace the former.

Local axes
    z   normal, from the node order (right-hand rule)
    x   the global X axis projected on the element plane (global Y when the
        normal is along X), turned by the section angle THETA about z
    y   z cross x
"""

import math

import numpy as np

import common


# Penalty of the drilling rotation, as a fraction of the in-plane shear
# stiffness A66 (= G t for a homogeneous plate).
DRILL_FACTOR = 1.0

# Shear stabilization of the triangle (Lyly-Stenberg): the transverse shear
# stiffness is scaled by t^2 / (t^2 + alpha h^2), h = longest edge. Without it
# MITC3 is too stiff for thin plates on coarse meshes.
TRI_SHEAR_ALPHA = 0.1

# The reference direction switches from global X to global Y when the normal is
# within this angle of the X axis.
REF_AXIS_COS = math.cos(math.radians(1.0))

# Warping (out-of-plane offset of the corners / element size) above which a
# quadrilateral is reported.
WARP_WARN_RATIO = 0.1

MTYPE_MATE = 0      # isotropic, from a MATE record
MTYPE_PMAT = 1      # orthotropic, from a PMAT record
MTYPE_LAYERED = 2   # layers from PLAY records

SLOD_TARGET_ELEM = 0
SLOD_TARGET_PSEC = 1
SLOD_TARGET_ALL = 2

# Result components at the element centre.
FORCE_NAMES = ("NX", "NY", "NXY", "MX", "MY", "MXY", "QX", "QY")
NUM_FORCES = len(FORCE_NAMES)

_GAUSS2 = 1.0 / math.sqrt(3.0)
_QUAD_R = np.array([-1.0, 1.0, 1.0, -1.0])
_QUAD_S = np.array([-1.0, -1.0, 1.0, 1.0])


# ----------------------------------------------------------------------
# materials and sections
# ----------------------------------------------------------------------

class PlateMaterial:
    """Orthotropic plate material (PMAT). 1 = main axis, 2 = across, 3 = normal."""

    def __init__(self, _id, _name, _Ex, _Ey, _Gxy, _nuxy, _Gxz, _Gyz, _gamma=0.0):
        self.id = _id
        self.name = _name
        self.Ex = _Ex
        self.Ey = _Ey
        self.Gxy = _Gxy
        self.nuxy = _nuxy
        self.Gxz = _Gxz
        self.Gyz = _Gyz
        self.gamma = _gamma
        for label, v in (("EX", _Ex), ("EY", _Ey), ("GXY", _Gxy), ("GXZ", _Gxz), ("GYZ", _Gyz)):
            if not v > 0.0:
                raise ValueError("PMAT {0}: {1} must be positive".format(_id, label))
        if not 1.0 - _nuxy * _nuxy * _Ey / _Ex > 0.0:
            raise ValueError(
                "PMAT {0}: NUXY is too large for EX, EY (needs NUXY^2 < EX/EY)".format(_id))

    def plane_stress(self):
        nuyx = self.nuxy * self.Ey / self.Ex
        d = 1.0 - self.nuxy * nuyx
        return np.array([
            [self.Ex / d, self.nuxy * self.Ey / d, 0.0],
            [self.nuxy * self.Ey / d, self.Ey / d, 0.0],
            [0.0, 0.0, self.Gxy],
        ])

    def transverse_shear(self):
        return self.Gxz, self.Gyz


def _isotropic_constants(mat, owner):
    """(plane-stress matrix, Gxz, Gyz) of a MATE material."""

    E = float(mat.E)
    G = float(mat.G)
    if not (E > 0.0 and G > 0.0):
        raise ValueError("{0}: MATE {1} needs positive E and G".format(owner, mat.id))
    nu = E / (2.0 * G) - 1.0
    if not (-1.0e-9 <= nu < 0.5):
        raise ValueError(
            "{0}: MATE {1} gives Poisson's ratio {2:.3f} (= E/2G - 1), outside 0 to 0.5. "
            "Use a PMAT record for an orthotropic plate.".format(owner, mat.id, nu))
    nu = max(nu, 0.0)
    d = 1.0 - nu * nu
    Q = np.array([[E / d, nu * E / d, 0.0], [nu * E / d, E / d, 0.0], [0.0, 0.0, G]])
    return Q, G, G


def rotate_plane_stress(Q, angle_deg):
    """Plane-stress matrix of a material turned by `angle_deg` about the normal."""

    if abs(angle_deg) < 1.0e-12:
        return np.array(Q, dtype=np.float64)
    T = stress_to_material(angle_deg)
    # sigma_mat = T sigma, and the engineering strain transforms with T^-T,
    # so sigma = T^-1 Q T^-T eps.
    Tinv = np.linalg.inv(T)
    return Tinv @ Q @ Tinv.T


def stress_to_material(angle_deg):
    """T with sigma_material = T @ sigma_section, for (sx, sy, txy)."""

    c = math.cos(math.radians(angle_deg))
    s = math.sin(math.radians(angle_deg))
    return np.array([
        [c * c, s * s, 2.0 * c * s],
        [s * s, c * c, -2.0 * c * s],
        [-c * s, c * s, c * c - s * s],
    ])


class PlateLayer:
    """One layer of a plate section; `angle` is measured from the section x axis."""

    def __init__(self, _no, _t, _mtype, _mat, _angle=0.0):
        self.no = _no
        self.t = _t
        self.mtype = _mtype
        self.mat = _mat
        self.angle = _angle
        self.zb = 0.0
        self.zt = 0.0
        self.Q = None       # plane stress, material axes
        self.Qbar = None    # plane stress, section axes
        self.Gxz = 0.0      # transverse shear, section axes
        self.Gyz = 0.0
        self.G13 = 0.0      # transverse shear, material axes
        self.G23 = 0.0


class PlateSection:
    """Plate section (PSEC): thickness, material(s) and the stiffness A, B, D, S."""

    def __init__(self, _id, _name, _mtype, _mat, _t, _theta=0.0):
        self.id = _id
        self.name = _name
        self.mtype = _mtype
        self.mat = _mat
        self.t = _t if _t is not None else 0.0
        self.theta = _theta
        self.layers = []
        self.cid = None
        self.A = None
        self.B = None
        self.D = None
        self.S = None
        self.ABD = None
        self.weight = 0.0   # [N/m2]
        self.tau_x = None   # shape of the transverse shear stress, per layer
        self.tau_y = None

    @property
    def is_layered(self):
        return self.mtype == MTYPE_LAYERED

    def add_layer(self, layer):
        self.layers.append(layer)

    def finalize(self):
        """Stack the layers about the mid-thickness and integrate the stiffness."""

        owner = "PSEC {0}".format(self.id)
        if self.mtype != MTYPE_LAYERED:
            if not self.t > 0.0:
                raise ValueError("{0}: thickness must be positive".format(owner))
            if self.mat is None:
                raise ValueError("{0}: material is missing".format(owner))
            self.layers = [PlateLayer(1, self.t, self.mtype, self.mat, 0.0)]
        else:
            if not self.layers:
                raise ValueError("{0}: MTYPE 2 needs PLAY records".format(owner))
            self.layers.sort(key=lambda l: l.no)
            numbers = [l.no for l in self.layers]
            if len(set(numbers)) != len(numbers):
                raise ValueError("{0}: duplicate PLAY layer number".format(owner))
            for l in self.layers:
                if not l.t > 0.0:
                    raise ValueError("{0}: PLAY {1} thickness must be positive".format(owner, l.no))
            self.t = sum(l.t for l in self.layers)

        z = -0.5 * self.t
        A = np.zeros((3, 3))
        B = np.zeros((3, 3))
        D = np.zeros((3, 3))
        weight = 0.0
        for l in self.layers:
            l.zb = z
            l.zt = z + l.t
            z = l.zt
            if l.mtype == MTYPE_MATE:
                l.Q, l.G13, l.G23 = _isotropic_constants(l.mat, owner)
            else:
                l.Q = l.mat.plane_stress()
                l.G13, l.G23 = l.mat.transverse_shear()
            l.Qbar = rotate_plane_stress(l.Q, l.angle)
            c = math.cos(math.radians(l.angle))
            s = math.sin(math.radians(l.angle))
            l.Gxz = l.G13 * c * c + l.G23 * s * s
            l.Gyz = l.G13 * s * s + l.G23 * c * c
            A += l.Qbar * (l.zt - l.zb)
            B += l.Qbar * (l.zt ** 2 - l.zb ** 2) / 2.0
            D += l.Qbar * (l.zt ** 3 - l.zb ** 3) / 3.0
            weight += float(getattr(l.mat, "gamma", 0.0) or 0.0) * l.t
        # A symmetric lay-up has no coupling; drop the round-off.
        B[np.abs(B) < 1.0e-12 * np.max(np.abs(A)) * self.t] = 0.0
        self.A, self.B, self.D = A, B, D
        self.weight = weight

        Sx, self.tau_x = self._shear_stiffness(0, [l.Gxz for l in self.layers])
        Sy, self.tau_y = self._shear_stiffness(1, [l.Gyz for l in self.layers])
        self.S = np.array([[Sx, 0.0], [0.0, Sy]])

        ABD = np.zeros((6, 6))
        ABD[0:3, 0:3] = A
        ABD[0:3, 3:6] = B
        ABD[3:6, 0:3] = B
        ABD[3:6, 3:6] = D
        self.ABD = ABD

    def _shear_stiffness(self, k, G):
        """Transverse shear stiffness in direction k (0 = x, 1 = y) [N/m].

        The shear stress follows from equilibrium with the bending stresses of
        cylindrical bending, tau(z) = Q g(z) / D*, and the stiffness from equal
        shear strain energy: S = D*^2 / int(g^2 / G) dz. A homogeneous plate
        gives 5/6 G t. Returns (S, [(g_bottom, g_top, g_max) / D* per layer]),
        the second being the stress per unit shear force.
        """

        A = self.A[k, k]
        z0 = self.B[k, k] / A
        Dn = self.D[k, k] - self.B[k, k] ** 2 / A
        gauss = np.polynomial.legendre.leggauss(3)
        g = 0.0
        energy = 0.0
        shape = []
        for l, Gl in zip(self.layers, G):
            q = l.Qbar[k, k]

            def g_at(z, _g=g, _q=q, _zb=l.zb):
                return _g + 0.5 * _q * ((z - z0) ** 2 - (_zb - z0) ** 2)

            half = 0.5 * (l.zt - l.zb)
            mid = 0.5 * (l.zt + l.zb)
            for x, w in zip(*gauss):
                energy += w * half * g_at(mid + half * x) ** 2 / Gl
            g_top = g_at(l.zt)
            peak = max(abs(g), abs(g_top))
            if l.zb < z0 < l.zt:
                peak = max(peak, abs(g_at(z0)))
            shape.append((abs(g) / Dn, abs(g_top) / Dn, peak / Dn))
            g = g_top
        return Dn * Dn / energy, shape

    def OutputPSecInfo(self):
        from dat_format import PSEC_FMTS, record_line
        mat_id = "" if self.is_layered else self.mat.id
        t = "" if self.is_layered else self.t * 1.0e3
        values = [self.id, self.name, self.mtype, mat_id, t, self.theta]
        return record_line("PSEC", PSEC_FMTS, values) + "\n"


# ----------------------------------------------------------------------
# element and load records
# ----------------------------------------------------------------------

class ShellElem:
    """Shell element (SHEL): 3 or 4 nodes and a plate section."""

    def __init__(self, _id, _psec, _nodes):
        self.id = _id
        self.psec = _psec
        self.nodes = list(_nodes)
        self.cid = None
        self.ex = None
        self.ey = None
        self.ez = None
        self.area = None
        self.center = None
        self.forces = None      # (8, num_lcs): N [N/m], M [N], Q [N/m]
        self.strains = None     # (8, num_lcs): membrane, curvature, shear
        if len(self.nodes) not in (3, 4):
            raise ValueError("SHEL {0}: needs 3 or 4 nodes".format(_id))
        if len({id(n) for n in self.nodes}) != len(self.nodes):
            raise ValueError("SHEL {0}: a node is repeated".format(_id))

    def OutputShelInfo(self):
        from dat_format import SHEL_FMTS, record_line
        ids = [n.id for n in self.nodes] + [""] * (4 - len(self.nodes))
        return record_line("SHEL", SHEL_FMTS, [self.id, self.psec.id] + ids) + "\n"


class SLd:
    """Surface load on shell elements (SLOD) [N/m2].

    direction  0      along the local z axis (normal)
               1,2,3  global X, Y, Z per unit area of the surface
               4,5,6  global X, Y, Z per unit area projected on the plane
                      normal to the load (snow on a slope, for example)
    """

    def __init__(self, _lc, _target, _tid, _dir, _p, _combi=False):
        self.lc = _lc
        self.target = _target
        self.tid = _tid
        self.dir = _dir
        self.p = _p
        self.combi = _combi
        self.clc = None
        if _target not in (SLOD_TARGET_ELEM, SLOD_TARGET_PSEC, SLOD_TARGET_ALL):
            raise ValueError("SLOD TRGT must be 0 (element), 1 (plate section) or 2 (all shells)")
        if _dir not in range(7):
            raise ValueError("SLOD DIR must be 0 to 6")

    def applies_to(self, shell):
        if self.target == SLOD_TARGET_ALL:
            return True
        if self.target == SLOD_TARGET_PSEC:
            return shell.psec.id == self.tid
        return shell.id == self.tid

    def pressure_vector(self, ez):
        """Global load per unit surface area for elements with normals ez (n, 3)."""

        n = ez.shape[0]
        if self.dir == 0:
            return self.p * ez
        axis = (self.dir - 1) % 3
        q = np.zeros((n, 3))
        q[:, axis] = self.p
        if self.dir >= 4:
            q *= np.abs(ez[:, axis])[:, None]
        return q

    def OutputSLdInfo(self):
        from dat_format import SLOD_FMTS, record_line
        tid = "" if self.target == SLOD_TARGET_ALL else self.tid
        values = [self.lc, self.target, tid, self.dir, self.p * 1.0e-3]
        return record_line("SLOD", SLOD_FMTS, values) + "\n"


# ----------------------------------------------------------------------
# batched element matrices
# ----------------------------------------------------------------------

def _frames(P, theta_deg):
    """Local axes of flat elements. P (n, nn, 3) -> centre (n, 3), R (n, 3, 3).

    The rows of R are the local x, y, z axes in global components.
    """

    nn = P.shape[1]
    c = P.mean(axis=1)
    if nn == 4:
        ez = np.cross(P[:, 2] - P[:, 0], P[:, 3] - P[:, 1])
    else:
        ez = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    norm = np.linalg.norm(ez, axis=1)
    if np.any(norm < common.PRES_ZERO):
        raise ValueError("zero area")
    ez = ez / norm[:, None]

    ref = np.zeros_like(ez)
    along_x = np.abs(ez[:, 0]) > REF_AXIS_COS
    ref[~along_x, 0] = 1.0
    ref[along_x, 1] = 1.0
    ex = ref - np.einsum("ni,ni->n", ref, ez)[:, None] * ez
    ex /= np.linalg.norm(ex, axis=1)[:, None]
    ey = np.cross(ez, ex)

    th = np.radians(theta_deg)
    cth = np.cos(th)[:, None]
    sth = np.sin(th)[:, None]
    ex, ey = cth * ex + sth * ey, -sth * ex + cth * ey

    R = np.stack([ex, ey, ez], axis=1)
    return c, R


def _node_transform(R, zl):
    """T (n, 6nn, 6nn): global nodal DOF -> local DOF of the projected nodes.

    zl (n, nn) is the height of each node above the mean plane. The projected
    point is tied to the node by a rigid link: u' = u + theta x (p' - p).
    """

    n, nn = zl.shape
    T = np.zeros((n, 6 * nn, 6 * nn))
    for i in range(nn):
        E = np.zeros((n, 6, 6))
        E[:, range(6), range(6)] = 1.0
        E[:, 0, 4] = -zl[:, i]
        E[:, 1, 3] = zl[:, i]
        RR = np.zeros((n, 6, 6))
        RR[:, 0:3, 0:3] = R
        RR[:, 3:6, 3:6] = R
        T[:, 6 * i:6 * i + 6, 6 * i:6 * i + 6] = E @ RR
    return T


def _strain_rows(N, dN, nn):
    """Membrane, curvature and drilling rows from shape values and gradients.

    N (nn,) or (n, nn); dN (n, 2, nn) with rows d/dx, d/dy.
    Local DOF per node: u, v, w, thx, thy, thz, with bx = thy, by = -thx.
    """

    n = dN.shape[0]
    Bm = np.zeros((n, 3, 6 * nn))
    Bb = np.zeros((n, 3, 6 * nn))
    bd = np.zeros((n, 6 * nn))
    Nn = np.broadcast_to(N, (n, nn))
    for i in range(nn):
        dx = dN[:, 0, i]
        dy = dN[:, 1, i]
        k = 6 * i
        Bm[:, 0, k] = dx
        Bm[:, 1, k + 1] = dy
        Bm[:, 2, k] = dy
        Bm[:, 2, k + 1] = dx
        Bb[:, 0, k + 4] = dx
        Bb[:, 1, k + 3] = -dy
        Bb[:, 2, k + 4] = dy
        Bb[:, 2, k + 3] = -dx
        bd[:, k + 5] = Nn[:, i]
        bd[:, k + 1] = -0.5 * dx
        bd[:, k] = 0.5 * dy
    return Bm, Bb, bd


def _quad_shape(r, s):
    N = 0.25 * (1.0 + r * _QUAD_R) * (1.0 + s * _QUAD_S)
    dNr = 0.25 * _QUAD_R * (1.0 + s * _QUAD_S)
    dNs = 0.25 * _QUAD_S * (1.0 + r * _QUAD_R)
    return N, np.stack([dNr, dNs])


def _quad_jacobian(xl, r, s):
    """J (n, 2, 2) = [[x,r  y,r], [x,s  y,s]], its inverse and determinant."""

    N, dNrs = _quad_shape(r, s)
    J = np.einsum("an,knc->kac", dNrs, xl)
    det = J[:, 0, 0] * J[:, 1, 1] - J[:, 0, 1] * J[:, 1, 0]
    Jinv = np.empty_like(J)
    Jinv[:, 0, 0] = J[:, 1, 1] / det
    Jinv[:, 0, 1] = -J[:, 0, 1] / det
    Jinv[:, 1, 0] = -J[:, 1, 0] / det
    Jinv[:, 1, 1] = J[:, 0, 0] / det
    return N, dNrs, J, Jinv, det


def _quad_cov_shear(xl, r, s, comp):
    """Row of the covariant shear strain e_r (comp 0) or e_s (comp 1) at (r, s)."""

    N, dNrs, J, _, _ = _quad_jacobian(xl, r, s)
    n = xl.shape[0]
    row = np.zeros((n, 24))
    for i in range(4):
        k = 6 * i
        row[:, k + 2] = dNrs[comp, i]
        row[:, k + 4] = N[i] * J[:, comp, 0]
        row[:, k + 3] = -N[i] * J[:, comp, 1]
    return row


def _quad_shear_rows(xl, r, s, tying, Jinv):
    """MITC4 shear strain rows (n, 2, 24) at (r, s)."""

    eA, eC, eB, eD = tying
    er = 0.5 * (1.0 + s) * eA + 0.5 * (1.0 - s) * eC
    es = 0.5 * (1.0 + r) * eD + 0.5 * (1.0 - r) * eB
    cov = np.stack([er, es], axis=1)
    return np.einsum("kab,kbj->kaj", Jinv, cov)


def _quad_incompatible(Jinv0, det0, det, r, s):
    """Rows of the 4 incompatible parameters at (r, s).

    Returns (G, c): the membrane strains (n, 6, 4) and the drilling term
    (n, 4), i.e. minus the in-plane rotation of the incompatible field, so
    that the penalty sees the rotation of the whole membrane field.
    """

    d5 = Jinv0[:, :, 0] * (-2.0 * r)    # (n, 2): d/dx, d/dy of 1 - r^2
    d6 = Jinv0[:, :, 1] * (-2.0 * s)
    scale = det0 / det
    n = det.shape[0]
    G = np.zeros((n, 6, 4))
    G[:, 0, 0] = d5[:, 0]
    G[:, 0, 1] = d6[:, 0]
    G[:, 1, 2] = d5[:, 1]
    G[:, 1, 3] = d6[:, 1]
    G[:, 2, 0] = d5[:, 1]
    G[:, 2, 1] = d6[:, 1]
    G[:, 2, 2] = d5[:, 0]
    G[:, 2, 3] = d6[:, 0]
    c = 0.5 * np.stack([d5[:, 1], d6[:, 1], -d5[:, 0], -d6[:, 0]], axis=1)
    return G * scale[:, None, None], c * scale[:, None]


class ShellBatch:
    """All quadrilaterals, or all triangles, of a model, processed as arrays."""

    def __init__(self, shells):
        self.shells = list(shells)
        self.nn = len(self.shells[0].nodes)
        n = len(self.shells)
        P = np.array([[[nd.x, nd.y, nd.z] for nd in e.nodes] for e in self.shells], dtype=np.float64)
        theta = np.array([e.psec.theta for e in self.shells], dtype=np.float64)
        try:
            c, R = _frames(P, theta)
        except ValueError:
            # Name the element: redo one at a time.
            for e, p, th in zip(self.shells, P, theta):
                try:
                    _frames(p[None], np.array([th]))
                except ValueError:
                    raise ValueError("SHEL {0} has zero area".format(e.id)) from None
            raise
        local = np.einsum("nij,nkj->nki", R, P - c[:, None, :])
        self.P = P
        self.R = R
        self.center = c
        self.xl = np.ascontiguousarray(local[:, :, 0:2])
        self.zl = np.ascontiguousarray(local[:, :, 2])
        self.T = _node_transform(R, self.zl)
        self.ABD = np.stack([e.psec.ABD for e in self.shells])
        self.S = np.stack([e.psec.S for e in self.shells])
        self.kd = DRILL_FACTOR * self.ABD[:, 2, 2]
        self.n = n
        if self.nn == 3 and TRI_SHEAR_ALPHA > 0.0:
            edges = np.linalg.norm(P - np.roll(P, -1, axis=1), axis=2)
            t2 = np.array([e.psec.t for e in self.shells]) ** 2
            self.S = self.S * (t2 / (t2 + TRI_SHEAR_ALPHA * edges.max(axis=1) ** 2))[:, None, None]
        self._check_shape()
        self.area = self.node_weights().sum(axis=1)
        for k, e in enumerate(self.shells):
            e.ex, e.ey, e.ez = R[k, 0], R[k, 1], R[k, 2]
            e.center = c[k]
            e.area = float(self.area[k])

    # -- geometry ------------------------------------------------------

    def _check_shape(self):
        if self.nn == 3:
            det = self._tri_geometry()[1]
            bad = np.nonzero(det <= common.PRES_ZERO)[0]
        else:
            dets = np.stack([_quad_jacobian(self.xl, r, s)[4]
                             for r, s in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
            bad = np.nonzero(np.any(dets <= common.PRES_ZERO, axis=0))[0]
        if bad.size:
            raise ValueError(
                "SHEL {0}: nodes are not in order around the element, or it is not convex"
                .format(self.shells[int(bad[0])].id))

    def warped(self):
        """IDs of quadrilaterals whose corners are far from one plane."""

        if self.nn != 4:
            return []
        size = np.sqrt(np.maximum(self.area, common.PRES_ZERO))
        ratio = np.max(np.abs(self.zl), axis=1) / size
        return [self.shells[int(k)].id for k in np.nonzero(ratio > WARP_WARN_RATIO)[0]]

    def dofs(self, ndof=6):
        cid = np.array([[nd.cid for nd in e.nodes] for e in self.shells], dtype=np.int64)
        return (ndof * cid[:, :, None] + np.arange(6)[None, None, :]).reshape(self.n, 6 * self.nn)

    def _tri_geometry(self):
        """Gradients (n, 2, 3), 2 x area, and J (n, 2, 2) of the triangles."""

        x = self.xl[:, :, 0]
        y = self.xl[:, :, 1]
        J = np.empty((self.n, 2, 2))
        J[:, 0, 0] = x[:, 1] - x[:, 0]
        J[:, 0, 1] = y[:, 1] - y[:, 0]
        J[:, 1, 0] = x[:, 2] - x[:, 0]
        J[:, 1, 1] = y[:, 2] - y[:, 0]
        det = J[:, 0, 0] * J[:, 1, 1] - J[:, 0, 1] * J[:, 1, 0]
        with np.errstate(divide="ignore", invalid="ignore"):
            dN = np.empty((self.n, 2, 3))
            dN[:, 0, 0] = (y[:, 1] - y[:, 2]) / det
            dN[:, 0, 1] = (y[:, 2] - y[:, 0]) / det
            dN[:, 0, 2] = (y[:, 0] - y[:, 1]) / det
            dN[:, 1, 0] = (x[:, 2] - x[:, 1]) / det
            dN[:, 1, 1] = (x[:, 0] - x[:, 2]) / det
            dN[:, 1, 2] = (x[:, 1] - x[:, 0]) / det
        return dN, det, J

    def node_weights(self):
        """Integral of each shape function over the element (n, nn) [m2]."""

        if self.nn == 3:
            det = self._tri_geometry()[1]
            return np.repeat((det / 6.0)[:, None], 3, axis=1)
        w = np.zeros((self.n, 4))
        for r in (-_GAUSS2, _GAUSS2):
            for s in (-_GAUSS2, _GAUSS2):
                N, _, _, _, det = _quad_jacobian(self.xl, r, s)
                w += det[:, None] * N[None, :]
        return w

    # -- strain-displacement rows -------------------------------------

    def _quad_tying(self):
        xl = self.xl
        return (_quad_cov_shear(xl, 0.0, 1.0, 0), _quad_cov_shear(xl, 0.0, -1.0, 0),
                _quad_cov_shear(xl, -1.0, 0.0, 1), _quad_cov_shear(xl, 1.0, 0.0, 1))

    def _quad_point(self, r, s, tying):
        N, dNrs, _, Jinv, det = _quad_jacobian(self.xl, r, s)
        dN = np.einsum("kab,bn->kan", Jinv, dNrs)
        Bm, Bb, bd = _strain_rows(N, dN, 4)
        Bs = _quad_shear_rows(self.xl, r, s, tying, Jinv)
        return np.concatenate([Bm, Bb], axis=1), Bs, bd, det

    def _tri_tying(self):
        """Covariant shear rows of MITC3 at the three edge mid-points."""

        _, _, J = self._tri_geometry()

        def cov(r, s, comp):
            N = (1.0 - r - s, r, s)
            dw = ((-1.0, 1.0, 0.0), (-1.0, 0.0, 1.0))[comp]
            row = np.zeros((self.n, 18))
            for i in range(3):
                k = 6 * i
                row[:, k + 2] = dw[i]
                row[:, k + 4] = N[i] * J[:, comp, 0]
                row[:, k + 3] = -N[i] * J[:, comp, 1]
            return row

        er1 = cov(0.5, 0.0, 0)
        es2 = cov(0.0, 0.5, 1)
        er3 = cov(0.5, 0.5, 0)
        es3 = cov(0.5, 0.5, 1)
        return er1, es2, es2 - er1 - es3 + er3

    def _tri_point(self, r, s, geometry, tying):
        dN, det, J = geometry
        er1, es2, c = tying
        N = np.array([1.0 - r - s, r, s])
        Bm, Bb, bd = _strain_rows(N, dN, 3)
        cov = np.stack([er1 + c * s, es2 - c * r], axis=1)
        Jinv = np.linalg.inv(J)
        Bs = np.einsum("kab,kbj->kaj", Jinv, cov)
        return np.concatenate([Bm, Bb], axis=1), Bs, bd

    # -- stiffness -----------------------------------------------------

    def stiffness(self):
        """Global element stiffness matrices (n, 6nn, 6nn)."""

        m = 6 * self.nn
        K = np.zeros((self.n, m, m))
        if self.nn == 3:
            geometry = self._tri_geometry()
            tying = self._tri_tying()
            w = geometry[1] / 6.0
            for r, s in ((0.5, 0.0), (0.0, 0.5), (0.5, 0.5)):
                Bg, Bs, bd = self._tri_point(r, s, geometry, tying)
                self._add_point(K, Bg, Bs, bd, w)
        else:
            tying = self._quad_tying()
            _, _, _, Jinv0, det0 = _quad_jacobian(self.xl, 0.0, 0.0)
            Kua = np.zeros((self.n, m, 4))
            Kaa = np.zeros((self.n, 4, 4))
            for r in (-_GAUSS2, _GAUSS2):
                for s in (-_GAUSS2, _GAUSS2):
                    Bg, Bs, bd, det = self._quad_point(r, s, tying)
                    self._add_point(K, Bg, Bs, bd, det)
                    G, c = _quad_incompatible(Jinv0, det0, det, r, s)
                    CG = np.einsum("kij,kja->kia", self.ABD, G) * det[:, None, None]
                    Kua += np.einsum("kij,kia->kja", Bg, CG)
                    Kaa += np.einsum("kia,kib->kab", G, CG)
                    wd = (det * self.kd)[:, None, None]
                    Kua += np.einsum("km,ka->kma", bd, c) * wd
                    Kaa += np.einsum("ka,kb->kab", c, c) * wd
            K -= Kua @ np.linalg.solve(Kaa, np.transpose(Kua, (0, 2, 1)))
        K = np.transpose(self.T, (0, 2, 1)) @ K @ self.T
        return 0.5 * (K + np.transpose(K, (0, 2, 1)))

    def _add_point(self, K, Bg, Bs, bd, w):
        CB = np.einsum("kij,kjm->kim", self.ABD, Bg)
        K += np.einsum("kim,kin->kmn", Bg, CB) * w[:, None, None]
        SB = np.einsum("kij,kjm->kim", self.S, Bs)
        K += np.einsum("kim,kin->kmn", Bs, SB) * w[:, None, None]
        K += np.einsum("km,kn->kmn", bd, bd) * (w * self.kd)[:, None, None]

    # -- loads ---------------------------------------------------------

    def nodal_loads(self, q):
        """Nodal forces (n, nn, 3) of a load q (n, 3) per unit area [N/m2]."""

        return self.node_weights()[:, :, None] * q[:, None, :]

    # -- results -------------------------------------------------------

    def center_rows(self):
        """Rows giving the 8 generalized strains at the centre from global DOF."""

        if self.nn == 3:
            Bg, Bs, _ = self._tri_point(1.0 / 3.0, 1.0 / 3.0, self._tri_geometry(), self._tri_tying())
        else:
            Bg, Bs, _, _ = self._quad_point(0.0, 0.0, self._quad_tying())
        return np.concatenate([Bg, Bs], axis=1) @ self.T

    def results(self, U, ndof=6):
        """Strains and stress resultants at the centre for displacements U.

        U (num_dof, num_cases). Returns (strains, forces), both (n, 8, cases):
        membrane strains, curvatures, shear strains / N, M, Q.
        """

        ue = U[self.dofs(ndof)]                      # (n, 6nn, cases)
        strains = np.einsum("kim,kmc->kic", self.center_rows(), ue)
        forces = np.empty_like(strains)
        forces[:, 0:6] = np.einsum("kij,kjc->kic", self.ABD, strains[:, 0:6])
        forces[:, 6:8] = np.einsum("kij,kjc->kic", self.S, strains[:, 6:8])
        return strains, forces


def build_batches(shells):
    """Batches of the triangles and of the quadrilaterals (either may be absent)."""

    batches = []
    for nn in (3, 4):
        group = [e for e in shells if len(e.nodes) == nn]
        if group:
            batches.append(ShellBatch(group))
    return batches


# ----------------------------------------------------------------------
# stresses from the stress resultants
# ----------------------------------------------------------------------

def principal_and_mises(s):
    """(s1, s2, von Mises) of plane stresses s (..., 3) = (sx, sy, txy)."""

    sx, sy, txy = s[..., 0], s[..., 1], s[..., 2]
    mean = 0.5 * (sx + sy)
    rad = np.sqrt((0.5 * (sx - sy)) ** 2 + txy ** 2)
    mises = np.sqrt(np.maximum(sx * sx - sx * sy + sy * sy + 3.0 * txy * txy, 0.0))
    return mean + rad, mean - rad, mises


def face_stresses(psec, strains):
    """Stresses at the bottom and top faces, section axes.

    strains (8, cases). Returns (bottom, top), each (3, cases) [N/m2].
    """

    out = []
    for l, z in ((psec.layers[0], psec.layers[0].zb), (psec.layers[-1], psec.layers[-1].zt)):
        out.append(l.Qbar @ (strains[0:3] + z * strains[3:6]))
    return out[0], out[1]


def layer_stresses(psec, strains, forces):
    """Stresses of every layer in its material axes.

    Returns a list, bottom layer first, of dicts with
      bottom, top  (3, cases): s1 (along the main axis), s2, t12 [N/m2]
      t13, t23     (cases,): largest transverse shear in the layer [N/m2];
                   t23 is the rolling shear of a timber layer
    """

    out = []
    for k, l in enumerate(psec.layers):
        T = stress_to_material(l.angle)
        faces = []
        for z in (l.zb, l.zt):
            faces.append(T @ (l.Qbar @ (strains[0:3] + z * strains[3:6])))
        txz = psec.tau_x[k][2] * forces[6]
        tyz = psec.tau_y[k][2] * forces[7]
        c = math.cos(math.radians(l.angle))
        s = math.sin(math.radians(l.angle))
        out.append({
            "no": l.no,
            "bottom": faces[0],
            "top": faces[1],
            "t13": np.abs(txz * c) + np.abs(tyz * s),
            "t23": np.abs(txz * s) + np.abs(tyz * c),
        })
    return out


def max_transverse_shear(psec, forces):
    """Largest transverse shear stresses (txz, tyz) over the thickness, (2, cases)."""

    px = max(shape[2] for shape in psec.tau_x)
    py = max(shape[2] for shape in psec.tau_y)
    return np.stack([px * forces[6], py * forces[7]])
