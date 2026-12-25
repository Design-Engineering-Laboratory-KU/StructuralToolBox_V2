"""Shell elements: section stiffness, element matrices, records and results."""

import math
import os
import sys
import unittest

import numpy as np

_STB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _STB_ROOT not in sys.path:
    sys.path.insert(0, _STB_ROOT)

from stb_engine import format_results, modal_model, parse_input, solve_model
from stb_engine.errors import StbParseError
from classes.io import RegisterInputData
from classes import shell as sh
from classes.mat import Mat
from classes.nd import Nd

DATA = os.path.join(_STB_ROOT, "data")


# ----------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------

def _section(E=2.05e11, nu=0.3, t=0.01, theta=0.0):
    mat = Mat(1, "M", E, E / (2.0 * (1.0 + nu)), 77000.0, 0.0, 0.0)
    psec = sh.PlateSection(1, "P", sh.MTYPE_MATE, mat, t, theta)
    psec.finalize()
    return psec


def _clt(angles=(0, 90, 0, 90, 0), t=0.03):
    pm = sh.PlateMaterial(1, "L", 6000e6, 200e6, 400e6, 0.0, 400e6, 40e6, 4000.0)
    psec = sh.PlateSection(1, "CLT", sh.MTYPE_LAYERED, None, None)
    for k, angle in enumerate(angles):
        psec.add_layer(sh.PlateLayer(k + 1, t, sh.MTYPE_PMAT, pm, angle))
    psec.finalize()
    return psec


def _mesh(points, conn, psec):
    nodes = [Nd(i, *map(float, p)) for i, p in enumerate(points)]
    for i, n in enumerate(nodes):
        n.cid = i
    elems = [sh.ShellElem(k, psec, [nodes[i] for i in e]) for k, e in enumerate(conn)]
    return nodes, elems


def _assemble(nodes, elems):
    n = 6 * len(nodes)
    K = np.zeros((n, n))
    batches = sh.build_batches(elems)
    for b in batches:
        dofs = b.dofs()
        k = b.stiffness()
        for e in range(b.n):
            K[np.ix_(dofs[e], dofs[e])] += k[e]
    return K, batches


def _dat(E, nu, t, nodes, elems, cons, plods=(), slods=(), glod=None, gamma=0.0, theta=0.0):
    """Input lines of a shell model given in SI units (N, m)."""

    L = ["MATE, 1, M, %r, %r, %r, 0, 0" % (E / 1e6, E / (2 * (1 + nu)) / 1e6, gamma / 1e3),
         "PSEC, 1, P, 0, 1, %r, %r" % (t * 1e3, theta)]
    L += ["NODE, %d, %r, %r, %r" % (i, *map(float, p)) for i, p in enumerate(nodes)]
    L += ["SHEL, %d, 1, %s" % (k, ", ".join(str(i) for i in e)) for k, e in enumerate(elems)]
    L += ["CONS, %d, %s" % (i, ", ".join(str(int(c)) for c in cs)) for i, cs in sorted(cons.items())]
    L += ["PLOD, %d, 1, %s" % (i, ", ".join(repr(float(v) / 1e3) for v in f)) for i, f in plods]
    L += ["SLOD, 1, 2, , %d, %r" % (d, p / 1e3) for d, p in slods]
    if glod:
        L += ["GLOD, 1, %r, %r, %r" % glod]
    return [l + "\n" for l in L]


def _solve(lines):
    mdl = parse_input(lines)
    solve_model(mdl)
    return mdl


def _grid(nx, ny, f, tri=False):
    nodes = [f(i / nx, j / ny) for j in range(ny + 1) for i in range(nx + 1)]

    def idx(i, j):
        return j * (nx + 1) + i

    elems = []
    for j in range(ny):
        for i in range(nx):
            q = [idx(i, j), idx(i + 1, j), idx(i + 1, j + 1), idx(i, j + 1)]
            elems += [[q[0], q[1], q[2]], [q[0], q[2], q[3]]] if tri else [q]
    return nodes, elems, idx


def _navier(a, t, E, nu, q, terms=99):
    """Centre deflection and moment of a simply supported square Mindlin plate."""

    D = E * t ** 3 / 12 / (1 - nu ** 2)
    S = 5 / 6 * E / (2 * (1 + nu)) * t
    w = 0.0
    m = 0.0
    for i in range(1, terms, 2):
        for j in range(1, terms, 2):
            k2 = (i * math.pi / a) ** 2 + (j * math.pi / a) ** 2
            qij = 16 * q / (math.pi ** 2 * i * j)
            sgn = math.sin(i * math.pi / 2) * math.sin(j * math.pi / 2)
            wb = qij / (D * k2 ** 2)
            w += wb * (1 + D * k2 / S) * sgn
            m += D * wb * ((i * math.pi / a) ** 2 + nu * (j * math.pi / a) ** 2) * sgn
    return w, m


def _plate(n, a, t, tri=False):
    E, nu, q = 2.0e11, 0.3, 1.0e4
    nodes, elems, idx = _grid(n, n, lambda u, v: (a * u, a * v, 0.0), tri)
    cons = {}
    for j in range(n + 1):
        for i in range(n + 1):
            if i in (0, n) or j in (0, n):
                c = [1, 1, 1, 0, 0, 0]
                if i in (0, n):
                    c[3] = 1
                if j in (0, n):
                    c[4] = 1
                cons[idx(i, j)] = c
    mdl = _solve(_dat(E, nu, t, nodes, elems, cons, slods=[(3, -q)]))
    centre = idx(n // 2, n // 2)
    w = -mdl.nds[centre].disps[2, 0]
    m = -np.mean([s.forces[3, 0] for s in mdl.shells if any(nd.id == centre for nd in s.nodes)])
    w_ref, m_ref = _navier(a, t, E, nu, q)
    reaction = sum(c.nd.reacts[0, 2] for c in mdl.cons)
    return w / w_ref, m / m_ref, reaction / (q * a * a)


# MacNeal-Harder patch
_PATCH_NODES = [[0, 0, 0], [0.24, 0, 0], [0.24, 0.12, 0], [0, 0.12, 0],
                [0.04, 0.02, 0], [0.18, 0.03, 0], [0.16, 0.08, 0], [0.08, 0.08, 0]]
_PATCH_QUADS = [[0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7], [4, 5, 6, 7]]
_PATCH_TRIS = [t for q in _PATCH_QUADS for t in ([q[0], q[1], q[2]], [q[0], q[2], q[3]])]


# ----------------------------------------------------------------------
# section
# ----------------------------------------------------------------------

class TestPlateSection(unittest.TestCase):

    def test_isotropic(self):
        E, nu, t = 2.05e11, 0.3, 0.012
        psec = _section(E, nu, t)
        G = E / (2 * (1 + nu))
        self.assertAlmostEqual(psec.A[0, 0] / (E * t / (1 - nu ** 2)), 1.0, places=12)
        self.assertAlmostEqual(psec.A[0, 1] / (nu * E * t / (1 - nu ** 2)), 1.0, places=12)
        self.assertAlmostEqual(psec.A[2, 2] / (G * t), 1.0, places=12)
        self.assertAlmostEqual(psec.D[0, 0] / (E * t ** 3 / 12 / (1 - nu ** 2)), 1.0, places=12)
        self.assertAlmostEqual(psec.S[0, 0] / (5.0 / 6.0 * G * t), 1.0, places=10)
        self.assertAlmostEqual(psec.S[1, 1] / (5.0 / 6.0 * G * t), 1.0, places=10)
        self.assertEqual(np.abs(psec.B).max(), 0.0)
        self.assertAlmostEqual(psec.weight, 77000.0 * t)
        # parabolic shear stress: 1.5 Q / t at the middle
        self.assertAlmostEqual(psec.tau_x[0][2] * t, 1.5, places=10)

    def test_timber_as_isotropic_is_rejected(self):
        mat = Mat(1, "WOOD", 7.0e9, 0.45e9, 5000.0, 0.0, 0.0)
        psec = sh.PlateSection(1, "P", sh.MTYPE_MATE, mat, 0.1)
        with self.assertRaisesRegex(ValueError, "Poisson"):
            psec.finalize()

    def test_clt_against_fine_slices(self):
        psec = _clt()
        Ex, Ey, Gxz, Gyz = 6000e6, 200e6, 400e6, 40e6
        zs = np.linspace(-0.075, 0.075, 30001)
        zm = 0.5 * (zs[1:] + zs[:-1])
        dz = zs[1] - zs[0]
        layer = np.minimum(((zm + 0.075) / 0.03).astype(int), 4)
        for d, (Ea, Eb, Ga, Gb) in enumerate(((Ex, Ey, Gxz, Gyz), (Ey, Ex, Gyz, Gxz))):
            E = np.where(layer % 2 == 0, Ea, Eb)
            G = np.where(layer % 2 == 0, Ga, Gb)
            D = np.sum(E * zm ** 2) * dz
            g = np.cumsum(E * zm) * dz
            S = D ** 2 / (np.sum(g ** 2 / G) * dz)
            self.assertAlmostEqual(psec.D[d, d] / D, 1.0, places=6)
            self.assertAlmostEqual(psec.S[d, d] / S, 1.0, places=4)
            self.assertAlmostEqual(psec.A[d, d] / (np.sum(E) * dz), 1.0, places=6)
        self.assertEqual(np.abs(psec.B).max(), 0.0)
        self.assertAlmostEqual(psec.t, 0.15)
        self.assertAlmostEqual(psec.weight, 600.0)

    def test_unsymmetric_layup_couples(self):
        psec = _clt(angles=(0, 90))
        self.assertGreater(abs(psec.B[0, 0]), 0.0)
        # bending about the neutral axis is softer than about the mid-plane
        self.assertLess(psec.D[0, 0] - psec.B[0, 0] ** 2 / psec.A[0, 0], psec.D[0, 0])

    def test_rotation_of_material(self):
        pm = sh.PlateMaterial(1, "L", 6000e6, 200e6, 400e6, 0.02, 400e6, 40e6)
        Q = pm.plane_stress()
        Q90 = sh.rotate_plane_stress(Q, 90.0)
        self.assertAlmostEqual(Q90[0, 0] / Q[1, 1], 1.0, places=10)
        self.assertAlmostEqual(Q90[1, 1] / Q[0, 0], 1.0, places=10)
        Q45 = sh.rotate_plane_stress(Q, 45.0)
        self.assertAlmostEqual(Q45[0, 0], Q45[1, 1], delta=1e-3)
        self.assertTrue(np.allclose(sh.rotate_plane_stress(Q, 180.0), Q, rtol=1e-10, atol=1e-3))


# ----------------------------------------------------------------------
# element
# ----------------------------------------------------------------------

class TestElementMatrices(unittest.TestCase):

    def _rigid(self, points, conn):
        psec = _section()
        nodes, elems = _mesh(points, conn, psec)
        K, _ = _assemble(nodes, elems)
        self.assertLess(np.abs(K - K.T).max(), 1e-12 * np.abs(K).max())
        w = np.linalg.eigvalsh(K)
        self.assertEqual(int(np.sum(np.abs(w) < 1e-8 * w.max())), 6)
        for a in range(6):
            u = np.zeros(K.shape[0])
            for i, p in enumerate(points):
                if a < 3:
                    u[6 * i + a] = 1.0
                else:
                    om = np.zeros(3)
                    om[a - 3] = 1.0
                    u[6 * i:6 * i + 3] = np.cross(om, p)
                    u[6 * i + 3:6 * i + 6] = om
            self.assertLess(np.abs(K @ u).max(), 1e-10 * np.abs(K).max())

    def test_rigid_body_modes(self):
        R = np.linalg.qr(np.random.default_rng(1).normal(size=(3, 3)))[0]
        # a distorted and warped quadrilateral, and a triangle, in a tilted plane
        quad = np.array([[0, 0, 0], [2, 0.1, 0.05], [2.3, 1.4, -0.04], [-0.2, 1.1, 0.03]]) @ R.T
        tri = np.array([[0, 0, 0], [2, 0.1, 0], [0.4, 1.3, 0]]) @ R.T
        self._rigid(quad, [[0, 1, 2, 3]])
        self._rigid(tri, [[0, 1, 2]])

    def _patch(self, conn):
        E, nu, t = 1.0e6, 0.25, 0.001
        psec = _section(E, nu, t)
        nodes, elems = _mesh(_PATCH_NODES, conn, psec)
        K, batches = _assemble(nodes, elems)
        X = np.array(_PATCH_NODES)
        x, y = X[:, 0], X[:, 1]
        fixed = [d for i in range(4) for d in range(6 * i, 6 * i + 6)]
        free = [d for d in range(48) if d not in fixed]
        for kind in ("membrane", "bending"):
            u = np.zeros((8, 6))
            if kind == "membrane":
                u[:, 0] = 1e-3 * (x + y / 2)
                u[:, 1] = 1e-3 * (y + x / 2)
                exact = E / (1 - nu ** 2) * t * 1e-3 * np.array([1 + nu, 1 + nu, (1 - nu) / 2])
                rows = slice(0, 3)
            else:
                u[:, 2] = 1e-3 * (x * x + x * y + y * y) / 2
                u[:, 3] = 1e-3 * (y + x / 2)
                u[:, 4] = -1e-3 * (x + y / 2)
                D = E * t ** 3 / 12 / (1 - nu ** 2)
                exact = -D * 1e-3 * np.array([1 + nu, 1 + nu, (1 - nu) / 2])
                rows = slice(3, 6)
            U = np.zeros(48)
            U[fixed] = u.reshape(-1)[fixed]
            U[free] = np.linalg.solve(K[np.ix_(free, free)], -K[np.ix_(free, fixed)] @ U[fixed])
            self.assertLess(np.abs(U.reshape(8, 6) - u).max(), 1e-9 * np.abs(u).max())
            forces = np.concatenate([b.results(U[:, None])[1][:, :, 0] for b in batches])
            self.assertLess(np.abs(forces[:, rows] - exact).max(), 1e-8 * np.abs(exact).max())
            self.assertLess(np.abs(forces[:, 6:8]).max(), 1e-8 * np.abs(exact).max() / t)

    def test_patch_test_quadrilaterals(self):
        self._patch(_PATCH_QUADS)

    def test_patch_test_triangles(self):
        self._patch(_PATCH_TRIS)

    def test_local_axes(self):
        psec = _section()
        # horizontal: x = global X, z = up for a counter-clockwise order seen from above
        _, e = _mesh([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], [[0, 1, 2, 3]], psec)
        sh.build_batches(e)
        self.assertTrue(np.allclose(e[0].ex, [1, 0, 0]) and np.allclose(e[0].ez, [0, 0, 1]))
        self.assertAlmostEqual(e[0].area, 1.0)
        # wall in the YZ plane: the normal is along X, so x = global Y
        _, e = _mesh([[0, 0, 0], [0, 1, 0], [0, 1, 1], [0, 0, 1]], [[0, 1, 2, 3]], psec)
        sh.build_batches(e)
        self.assertTrue(np.allclose(e[0].ez, [1, 0, 0]) and np.allclose(e[0].ex, [0, 1, 0]))
        # THETA turns x about the normal
        _, e = _mesh([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], [[0, 1, 2, 3]], _section(theta=90.0))
        sh.build_batches(e)
        self.assertTrue(np.allclose(e[0].ex, [0, 1, 0], atol=1e-12))
        # a slope keeps x in the vertical plane of global X
        _, e = _mesh([[0, 0, 0], [1, 0, 1], [1, 1, 1], [0, 1, 0]], [[0, 1, 2, 3]], psec)
        sh.build_batches(e)
        self.assertTrue(np.allclose(e[0].ex, [math.sqrt(0.5), 0, math.sqrt(0.5)]))

    def test_bad_shapes(self):
        psec = _section()
        _, e = _mesh([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], [[0, 1, 2, 3]], psec)
        with self.assertRaisesRegex(ValueError, "SHEL 0"):
            sh.build_batches(e)
        _, e = _mesh([[0, 0, 0], [1, 0, 0], [2, 0, 0]], [[0, 1, 2]], psec)
        with self.assertRaisesRegex(ValueError, "SHEL 0 has zero area"):
            sh.build_batches(e)


# ----------------------------------------------------------------------
# solutions
# ----------------------------------------------------------------------

class TestPlateSolutions(unittest.TestCase):

    def test_simply_supported_plate_quadrilaterals(self):
        for t in (0.001, 0.01, 0.1):        # a/t = 1000, 100, 10
            w, m, r = _plate(16, 1.0, t)
            self.assertAlmostEqual(w, 1.0, delta=0.003)
            self.assertAlmostEqual(m, 1.0, delta=0.012)
            self.assertAlmostEqual(r, 1.0, places=9)

    def test_simply_supported_plate_triangles(self):
        for t, tol in ((0.01, 0.02), (0.1, 0.02)):
            w, m, r = _plate(16, 1.0, t, tri=True)
            self.assertAlmostEqual(w, 1.0, delta=tol)
            self.assertAlmostEqual(r, 1.0, places=9)

    def test_convergence(self):
        errors = [abs(_plate(n, 1.0, 0.01)[0] - 1.0) for n in (4, 8, 16)]
        self.assertLess(errors[1], errors[0] / 3.0)
        self.assertLess(errors[2], errors[1] / 3.0)

    def _cantilever(self, nx, ny, mode):
        E, nu, L, b, t, P = 1.0e7, 0.0, 10.0, 1.0, 0.1, 1.0
        nodes, elems, idx = _grid(nx, ny, lambda u, v: (L * u, b * v, 0.0))
        cons = {idx(0, j): [1] * 6 for j in range(ny + 1)}
        tip = [idx(nx, j) for j in range(ny + 1)]
        wts = np.ones(ny + 1)
        wts[0] = wts[-1] = 0.5
        wts /= wts.sum()
        comp = 1 if mode == "inplane" else 2
        plods = []
        for i, w in zip(tip, wts):
            f = [0.0] * 6
            f[comp] = P * w
            plods.append((i, f))
        mdl = _solve(_dat(E, nu, t, nodes, elems, cons, plods=plods))
        if mode == "inplane":
            ref = P * L ** 3 / (3 * E * t * b ** 3 / 12) + P * L / (5 / 6 * E / 2 * b * t)
        else:
            ref = P * L ** 3 / (3 * E * b * t ** 3 / 12)
        return mdl.nds[tip[0]].disps[comp, 0] / ref, mdl

    def test_cantilever_against_beam_theory(self):
        # one element over the depth: the incompatible modes carry in-plane bending
        self.assertAlmostEqual(self._cantilever(10, 1, "inplane")[0], 1.0, delta=0.005)
        ratio, mdl = self._cantilever(10, 1, "bending")
        self.assertAlmostEqual(ratio, 1.0, delta=0.005)
        # moment at the centre of the root element: P (L - x) / b
        root = min(mdl.shells, key=lambda s: s.center[0])
        self.assertAlmostEqual(root.forces[3, 0] / (-1.0 * (10.0 - 0.5) / 1.0), 1.0, delta=0.01)
        self.assertAlmostEqual(root.forces[6, 0], 1.0, delta=0.01)       # Qx = P / b

    def test_scordelis_lo_roof(self):
        R, Lh, t, E, q = 25.0, 25.0, 0.25, 4.32e8, 90.0
        phi = math.radians(40)
        n = 8
        nodes, elems, idx = _grid(n, n, lambda u, v: (R * math.sin(phi * u), Lh * v, R * math.cos(phi * u)))
        cons = {}
        for j in range(n + 1):
            for i in range(n + 1):
                c = [0] * 6
                if j == 0:
                    c[0] = c[2] = 1
                if j == n:
                    c[1] = c[3] = c[5] = 1
                if i == 0:
                    c[0] = c[4] = c[5] = 1
                if any(c):
                    cons[idx(i, j)] = c
        mdl = _solve(_dat(E, 0.0, t, nodes, elems, cons, slods=[(3, -q)]))
        self.assertAlmostEqual(-mdl.nds[idx(n, n)].disps[2, 0] / 0.3024, 1.0, delta=0.02)

    def test_twisted_beam_warped_quadrilaterals(self):
        L, b, t, E, nu = 12.0, 1.1, 0.32, 29.0e6, 0.22

        def f(u, v):
            th = math.pi / 2 * u
            y = b * (v - 0.5)
            return (L * u, y * math.cos(th), y * math.sin(th))

        for comp, ref in ((2, 0.005424), (1, 0.001754)):
            nodes, elems, idx = _grid(12, 2, f)
            cons = {idx(0, j): [1] * 6 for j in range(3)}
            plods = []
            for j, w in zip(range(3), (0.25, 0.5, 0.25)):
                force = [0.0] * 6
                force[comp] = w
                plods.append((idx(12, j), force))
            mdl = _solve(_dat(E, nu, t, nodes, elems, cons, plods=plods))
            self.assertAlmostEqual(mdl.nds[idx(12, 1)].disps[comp, 0] / ref, 1.0, delta=0.01)

    def test_clt_strip_deflection(self):
        # one-way strip, 5-layer CLT: bending + shear deflection by hand
        psec = _clt()
        L, b, q, n = 3.0, 0.5, 5000.0, 12
        D, S = psec.D[0, 0], psec.S[0, 0]
        ref = 5 * q * L ** 4 / (384 * D) + q * L ** 2 / (8 * S)
        lines = ["PMAT, 1, L, 6000, 200, 400, 0.0, 400, 40, 4.0",
                 "PSEC, 1, CLT, 2, , , 0.0"]
        lines += ["PLAY, 1, %d, 30.0, 1, 1, %r" % (k + 1, a) for k, a in enumerate((0.0, 90.0, 0.0, 90.0, 0.0))]
        nodes, elems, idx = _grid(n, 1, lambda u, v: (L * u, b * v, 0.0))
        lines += ["NODE, %d, %r, %r, %r" % (i, *p) for i, p in enumerate(nodes)]
        lines += ["SHEL, %d, 1, %s" % (k, ", ".join(map(str, e))) for k, e in enumerate(elems)]
        for j in range(2):
            lines.append("CONS, %d, 1, 1, 1, 0, 0, 0" % idx(0, j))
            lines.append("CONS, %d, 0, 1, 1, 0, 0, 0" % idx(n, j))
        lines.append("SLOD, 1, 1, 1, 3, %r" % (-q / 1e3))
        mdl = _solve([l + "\n" for l in lines])
        self.assertAlmostEqual(-mdl.nds[idx(n // 2, 0)].disps[2, 0] / ref, 1.0, delta=0.01)
        # the shear part is not negligible, so the comparison tests S as well
        self.assertGreater(q * L ** 2 / (8 * S) / ref, 0.05)
        text = format_results(mdl)
        self.assertIn("SLYR,", text)
        # layer stresses at mid-span: outer layer s1 = E z M / D
        mid = min(mdl.shells, key=lambda s: abs(s.center[0] - L / 2 + L / n / 2))
        M = mid.forces[3, 0]
        lay = sh.layer_stresses(psec, mid.strains[:, 0:1], mid.forces[:, 0:1])
        self.assertAlmostEqual(lay[-1]["top"][0, 0] / (6000e6 * 0.075 * M / D), 1.0, delta=1e-6)
        # the cross layers carry almost no bending stress along the span
        self.assertLess(abs(lay[1]["top"][1, 0]), 0.05 * abs(lay[-1]["top"][0, 0]))


# ----------------------------------------------------------------------
# records, loads and output
# ----------------------------------------------------------------------

class TestRecords(unittest.TestCase):

    def _lines(self):
        with open(os.path.join(DATA, "sample_shell.dat"), encoding="utf-8") as fh:
            return fh.readlines()

    def test_sample_equilibrium(self):
        mdl = _solve(self._lines())
        self.assertEqual(len(mdl.shells), 24)
        steel = sum(e.len * e.sec.A * e.sec.mat.gamma for e in mdl.elms)
        slab = 6.0 * 4.0 * 0.15 * 24000.0
        col = {lc: k for k, lc in enumerate(mdl.lcs)}
        total = {lc: sum(c.nd.reacts[col[lc], 2] for c in mdl.cons) for lc in (0, 1, 2)}
        self.assertAlmostEqual(total[0], slab + steel, delta=1e-6 * slab)
        self.assertAlmostEqual(total[1], 2000.0 * 24.0, delta=1e-6 * slab)
        self.assertAlmostEqual(total[2], total[0] + total[1], delta=1e-6 * slab)       # LCMB
        s = mdl.shells[9]
        self.assertTrue(np.allclose(s.forces[:, col[2]], s.forces[:, col[0]] + s.forces[:, col[1]]))

    def test_output_records(self):
        mdl = _solve(self._lines())
        text = format_results(mdl)
        rows = [l for l in text.splitlines() if l.startswith("SFRC,")]
        self.assertEqual(len(rows), 24 * 3)
        first = [v.strip() for v in rows[0].split(",")]
        self.assertEqual(len(first), 11)
        s = next(x for x in mdl.shells if x.id == int(first[2]))
        col = mdl.lcs.index(int(first[1]))
        self.assertAlmostEqual(float(first[6]), s.forces[3, col] * 1e-3, delta=1e-4 * abs(s.forces[3, col] * 1e-3) + 1e-9)
        sstr = [l for l in text.splitlines() if l.startswith("SSTR,")]
        self.assertEqual(len(sstr), 24 * 3 * 2)
        self.assertNotIn("SLYR,", text)
        # top and bottom stresses of a homogeneous plate: N/t +- 6M/t^2
        top = next(l for l in sstr if l.split(",")[1].strip() == first[1] and int(l.split(",")[2]) == s.id
                   and int(l.split(",")[3]) == 1)
        sx = float(top.split(",")[4])
        self.assertAlmostEqual(sx, (s.forces[0, col] / 0.15 + 6 * s.forces[3, col] / 0.15 ** 2) * 1e-6, delta=1e-6 + 1e-4 * abs(sx))

    def test_input_echo_round_trip(self):
        mdl = parse_input(self._lines())
        echo = RegisterInputData(mdl)
        for tag in ("PSEC,", "SHEL,", "SLOD,"):
            self.assertIn(tag, echo)
        again = parse_input(echo.splitlines(True))
        self.assertEqual(len(again.shells), 24)
        solve_model(mdl)
        solve_model(again)
        a = max(abs(n.disps[2, 0]) for n in mdl.nds)
        b = max(abs(n.disps[2, 0]) for n in again.nds)
        self.assertAlmostEqual(a, b, delta=1e-6 * a)

    def test_models_without_shells_keep_their_echo(self):
        with open(os.path.join(DATA, "sample_pushover.dat"), encoding="utf-8") as fh:
            mdl = parse_input(fh.readlines())
        echo = RegisterInputData(mdl)
        for tag in ("PSEC", "SHEL", "SLOD", "PMAT", "PLAY"):
            self.assertNotIn(tag, echo)
        solve_model(mdl)
        self.assertNotIn("SFRC", format_results(mdl))

    def test_modal_mass_from_shell_loads(self):
        mdl = parse_input(self._lines())
        res = modal_model(mdl, num_modes=3, mass_load_cases={0: 1.0})
        steel = sum(e.len * e.sec.A * e.sec.mat.gamma for e in mdl.elms)
        slab = 6.0 * 4.0 * 0.15 * 24000.0
        self.assertAlmostEqual(float(np.sum(res.node_mass_kg)) * 9.80665, slab + steel, delta=1e-6 * slab)
        self.assertTrue(0.05 < res.periods[0] < 1.0)

    def _square(self, extra, points=None):
        pts = points or [(0, 0, 0), (2, 0, 0), (2, 1, 0), (0, 1, 0)]
        lines = ["MATE, 1, M, 205000, 79000, 78.5, 0, 0", "PSEC, 1, P, 0, 1, 10.0, 0.0"]
        lines += ["NODE, %d, %r, %r, %r" % (i, *map(float, p)) for i, p in enumerate(pts)]
        lines += ["SHEL, 1, 1, 0, 1, 2, 3"]
        lines += ["CONS, %d, 1, 1, 1, 1, 1, 1" % i for i in range(4)]
        return [l + "\n" for l in lines + extra]

    def _total(self, mdl):
        return np.array([sum(c.nd.reacts[0, d] for c in mdl.cons) for d in range(3)])

    def test_surface_load_directions(self):
        slope = [(0, 0, 0), (2, 0, 2), (2, 1, 2), (0, 1, 0)]         # 45 degrees, area 2 sqrt(2)
        area = 2.0 * math.sqrt(2.0)
        s = math.sqrt(0.5)
        cases = (
            ("SLOD, 1, 0, 1, 0, 1.5", 1500.0 * area * np.array([-s, 0.0, s])),     # normal
            ("SLOD, 1, 0, 1, 3, -1.5", 1500.0 * area * np.array([0.0, 0.0, -1.0])),
            ("SLOD, 1, 1, 1, 6, -1.5", 1500.0 * 2.0 * np.array([0.0, 0.0, -1.0])),  # per projected area
            ("SLOD, 1, 2, , 1, 1.5", 1500.0 * area * np.array([1.0, 0.0, 0.0])),
            ("SLOD, 1, 2, , 4, 1.5", 1500.0 * 2.0 * np.array([1.0, 0.0, 0.0])),
        )
        for line, load in cases:
            mdl = _solve(self._square([line], slope))
            self.assertTrue(np.allclose(self._total(mdl), -load, rtol=1e-9, atol=1e-6), line)

    def test_self_weight(self):
        mdl = _solve(self._square(["GLOD, 1, 0, 0, -9.80665"]))
        self.assertAlmostEqual(self._total(mdl)[2], 78500.0 * 0.01 * 2.0, delta=1e-6)

    def test_input_errors(self):
        for extra, message in (
            (["SHEL, 2, 9, 0, 1, 2"], "PSEC id not found"),
            (["SHEL, 2, 1, 0, 1, 7"], "NODE id not found"),
            (["SHEL, 1, 1, 0, 1, 2"], "duplicate SHEL id"),
            (["SHEL, 2, 1, 0, 1"], "needs 3 or 4 nodes"),
            (["SHEL, 2, 1, 0, 1, 1"], "repeated"),
            (["SLOD, 1, 0, 5, 3, -1.0"], "SHEL id not found"),
            (["SLOD, 1, 1, 5, 3, -1.0"], "PSEC id not found"),
            (["SLOD, 1, 0, 1, 9, -1.0"], "DIR"),
            (["PSEC, 2, X, 2, , , 0"], "needs PLAY"),
            (["PSEC, 2, X, 1, 5, 10, 0"], "PMAT id not found"),
            (["PSEC, 2, X, 0, 1, 0, 0"], "thickness"),
            (["PLAY, 1, 1, 10, 0, 1, 0"], "not layered"),
        ):
            with self.assertRaises(StbParseError, msg=str(extra)) as ctx:
                parse_input(self._square(extra))
            self.assertIn(message, str(ctx.exception))

    def test_warped_quadrilateral_warning(self):
        mdl = parse_input(self._square([], [(0, 0, 0), (2, 0, 0), (2, 1, 1.2), (0, 1, 0)]))
        self.assertTrue(any("far from one plane" in w for w in mdl.input_warnings))
        mdl = parse_input(self._square([]))
        self.assertFalse(any("far from one plane" in w for w in mdl.input_warnings))

    def test_triangle_record(self):
        lines = self._square([])
        lines = [l for l in lines if not l.startswith("SHEL")] + ["SHEL, 1, 1, 0, 1, 2\n", "SHEL, 2, 1, 0, 2, 3, \n"]
        mdl = parse_input(lines)
        self.assertEqual([len(s.nodes) for s in mdl.shells], [3, 3])
        echo = RegisterInputData(mdl)
        self.assertEqual(len(parse_input(echo.splitlines(True)).shells), 2)


class TestGuiData(unittest.TestCase):

    PATH = "data/sample_shell.dat"

    def test_model_data(self):
        from stb_gui.model_json import SHELL_RESULT_NAMES, load_model_dict
        d = load_model_dict(self.PATH, solve=False, use_cached=False)
        self.assertEqual(len(d["shells"]), 24)
        self.assertEqual(d["plate_sections"][0]["thickness_mm"], 150.0)
        first = d["shells"][0]
        self.assertEqual(len(first["nodes"]), 4)
        self.assertNotIn("results", first)
        self.assertAlmostEqual(first["area"], 1.0)
        self.assertEqual(first["ez"][2], 1.0)
        d = load_model_dict(self.PATH, solve=True, use_cached=False)
        first = d["shells"][0]
        self.assertEqual(sorted(first["results"]), ["0", "1", "2"])
        values = first["results"]["2"]
        self.assertEqual(len(values), len(SHELL_RESULT_NAMES))
        # top stress of the homogeneous slab from N and M: N/t + 6M/t^2 [N/mm2]
        nx, mx = values[0], values[3]
        self.assertAlmostEqual(values[8], (nx / 0.15 + 6 * mx / 0.15 ** 2) * 1e-3, delta=1e-4)
        # von Mises from the components
        sx, sy, txy = values[8:11]
        self.assertAlmostEqual(values[13], math.sqrt(sx * sx - sx * sy + sy * sy + 3 * txy * txy), delta=1e-4)

    def test_deleting_a_node_deletes_its_shell_elements(self):
        from stb_gui.dat_edit import delete_nodes
        with open(self.PATH, encoding="utf-8") as fh:
            text = fh.read()
        new, _ = delete_nodes(text, [8])          # an inner node of the slab: 4 elements meet there
        shells = [l for l in new.splitlines() if l.startswith("SHEL")]
        self.assertEqual(len(shells), 24 - 4)
        self.assertEqual(len(parse_input([l + "\n" for l in new.splitlines()]).shells), 20)

    def test_engine_accessor(self):
        from stb_engine import run_from_file, shell_resultants
        mdl, _ = run_from_file("data/sample_clt.dat")
        k = list(mdl.lcs).index(2)
        mid = [s for s in mdl.shells if abs(s.center[0] - 2.0) < 0.3]
        m = np.mean([shell_resultants(s, k)[3] for s in mid])
        # sagging moment (tension on the bottom face is negative): q x (L - x) / 2 at the
        # element centres, less q h^2 / 8 because the load reaches the element at its nodes
        q, L, x, h = 2600.0, 4.0, 1.75, 0.5
        self.assertAlmostEqual(-m, q * x * (L - x) / 2 - q * h * h / 8, delta=1.0)

    def test_models_without_shells(self):
        from stb_gui.model_json import load_model_dict
        d = load_model_dict("data/sample_pushover.dat", solve=False, use_cached=False)
        self.assertEqual(d["shells"], [])
        self.assertEqual(d["plate_sections"], [])

    def test_shell_edges_in_the_analysis_views(self):
        from stb_gui.modal_view import build_modal_view
        view = build_modal_view(self.PATH, modes=3)
        edges = view["shell_edges"]
        # 6 x 4 grid: 6*5 + 4*7 edges, each once
        self.assertEqual(len(edges), 6 * 5 + 4 * 7)
        self.assertEqual(len({tuple(sorted(e)) for e in edges}), len(edges))
        self.assertTrue(all(0 <= i < len(view["nodes"]) for e in edges for i in e))


class TestTimeHistoryEnvelope(unittest.TestCase):
    """Stress resultants of the shell elements in the time-history analysis."""

    @staticmethod
    def _model(extra=()):
        with open(os.path.join(DATA, "sample_shell.dat"), encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        mdl = parse_input([l + "\n" for l in lines + list(extra)])
        mdl.filepath = os.path.join(DATA, "sample_shell.dat")
        solve_model(mdl)
        return mdl

    @staticmethod
    def _wave(dt=0.01, n=300):
        from classes.wave import GroundMotion
        t = np.arange(n) * dt
        return GroundMotion.from_samples(dt, 3.0 * np.sin(2.0 * math.pi * 2.5 * t) * np.exp(-0.5 * t))

    def test_recovery_equals_the_static_result(self):
        from classes.dynamic import ShellForceRecovery
        mdl = self._model()
        nlc = len(mdl.lcs)
        U = np.zeros((6 * len(mdl.nds), nlc))
        for nd in mdl.nds:
            U[6 * nd.cid:6 * nd.cid + 6, :] = np.asarray(nd.disps, dtype=np.float64)[:, :nlc]
        rec = ShellForceRecovery(mdl, 6)
        want = np.stack([np.asarray(s.forces)[:, :nlc] for s in mdl.shells])
        self.assertEqual(rec.ids, [s.id for s in mdl.shells])
        np.testing.assert_allclose(rec.forces(U), want, rtol=1e-9, atol=1e-6 * np.abs(want).max())

    def test_envelope_and_static_part(self):
        from stb_engine import dynamic_model, format_dynamic_results
        mdl = self._model()
        dt = 0.01
        res = dynamic_model(mdl, waves={"x": self._wave(dt)}, dt=dt, damping=0.03,
                            mass_load_cases={0: 1.0, 1: 1.0}, static_load_cases={0: 1.0, 1: 0.5},
                            snapshot_dt=dt)
        n = len(mdl.shells)
        self.assertEqual(res.shell_max.shape, (n, 8))
        self.assertTrue(np.all(res.shell_max >= 0.0) and np.all(res.shell_min <= 0.0))
        self.assertGreater(np.abs(res.shell_max).max(), 1.0)

        # The same envelope from the stored displacements, by the static routine.
        snaps = np.asarray(res.snapshot_disps, dtype=np.float64)         # (frames, nodes, 6)
        U = snaps.reshape(snaps.shape[0], -1).T
        hi = np.full((n, 8), -np.inf)
        lo = np.full((n, 8), np.inf)
        row = {id(s): k for k, s in enumerate(mdl.shells)}
        for b in mdl.ShellBatches():
            _, f = b.results(U, 6)
            rows = [row[id(s)] for s in b.shells]
            hi[rows] = f.max(axis=2)
            lo[rows] = f.min(axis=2)
        # The stored displacements are single precision, hence the tolerance.
        scale = np.abs(hi).max()
        np.testing.assert_allclose(res.shell_max, hi, rtol=0.0, atol=1e-3 * scale)
        np.testing.assert_allclose(res.shell_min, lo, rtol=0.0, atol=1e-3 * scale)

        lcs = list(mdl.lcs)
        want = np.stack([np.asarray(s.forces)[:, lcs.index(0)] + 0.5 * np.asarray(s.forces)[:, lcs.index(1)]
                         for s in mdl.shells])
        np.testing.assert_allclose(res.shell_static, want, rtol=1e-9, atol=1e-6 * np.abs(want).max())

        text = format_dynamic_results(mdl, histories=False)
        rows = {tag: [l for l in text.splitlines() if l.startswith(tag + ",")]
                for tag in ("SMAX", "SMIN", "SSTA", "SCMX", "SCMN")}
        for tag in rows:
            self.assertEqual(len(rows[tag]), n, tag)
        vals = {tag: np.array([float(v) for v in rows[tag][0].split(",")[2:]]) for tag in rows}
        np.testing.assert_allclose(vals["SCMX"], vals["SSTA"] + vals["SMAX"], rtol=1e-3, atol=1e-3)
        np.testing.assert_allclose(vals["SCMN"], vals["SSTA"] + vals["SMIN"], rtol=1e-3, atol=1e-3)

    def test_nonlinear_analysis_with_elastic_and_yielding_hinges(self):
        from stb_engine import dynamic_model, format_dynamic_results
        wave = self._wave()
        kw = dict(dt=0.01, damping=0.03, mass_load_cases={0: 1.0, 1: 1.0}, static_load_cases={0: 1.0, 1: 1.0})
        linear = dynamic_model(self._model(), waves={"x": wave}, **kw)
        hinges = ["NLEJ, {0}, 1, 1, 1, 1".format(e) for e in range(4)]

        # Hinges that never yield: the nonlinear solve gives the linear result.
        mdl = self._model(["SKEL, 1, COL, 2, 0, 1.0e6, 0.01"] + hinges)
        strong = dynamic_model(mdl, waves={"x": wave}, **kw)
        self.assertTrue(strong.nonlinear)
        scale = np.abs(linear.shell_max).max()
        np.testing.assert_allclose(strong.shell_max, linear.shell_max, rtol=1e-4, atol=1e-5 * scale)
        np.testing.assert_allclose(strong.shell_min, linear.shell_min, rtol=1e-4, atol=1e-5 * scale)
        np.testing.assert_allclose(strong.shell_static, linear.shell_static, rtol=1e-6,
                                   atol=1e-6 * np.abs(linear.shell_static).max())

        # Yielding column hinges change what the slab carries.
        mdl = self._model(["SKEL, 1, COL, 2, 0, 20.0, 0.01"] + hinges)
        weak = dynamic_model(mdl, waves={"x": wave}, **kw)
        self.assertTrue(any(s.yielded for s in weak.springs) if hasattr(weak.springs[0], "yielded")
                        else np.any(np.abs(weak.spring_max_def) > weak.spring_dy))
        self.assertTrue(np.all(np.isfinite(weak.shell_max)))
        self.assertGreater(np.abs(weak.shell_max - linear.shell_max).max(), 1e-3 * scale)
        self.assertIn("SMAX,", format_dynamic_results(mdl, histories=False))

    def test_models_without_shells(self):
        from stb_engine import dynamic_model, format_dynamic_results
        with open(os.path.join(_STB_ROOT, "examples", "cantilever.dat"), encoding="utf-8") as fh:
            mdl = parse_input(fh.readlines())
        solve_model(mdl)
        res = dynamic_model(mdl, waves={"x": self._wave()}, dt=0.01, damping=0.03,
                            mass_load_cases={list(mdl.lcs)[0]: 1.0})
        self.assertEqual(res.shell_ids, [])
        self.assertNotIn("SMAX", format_dynamic_results(mdl, histories=False))


class TestLargeSystemFactorization(unittest.TestCase):

    def test_symmetric_ordering_gives_the_same_answer(self):
        import classes.solve as solve_module
        import solve as flat_solve_module
        n = 24            # above LARGE_SYSTEM_NNZ
        w_large = _plate(n, 1.0, 0.01)[0]
        saved = (solve_module.LARGE_SYSTEM_NNZ, flat_solve_module.LARGE_SYSTEM_NNZ)
        try:
            solve_module.LARGE_SYSTEM_NNZ = flat_solve_module.LARGE_SYSTEM_NNZ = 10 ** 12
            w_small = _plate(n, 1.0, 0.01)[0]
        finally:
            solve_module.LARGE_SYSTEM_NNZ, flat_solve_module.LARGE_SYSTEM_NNZ = saved
        self.assertAlmostEqual(w_large, w_small, places=9)


if __name__ == "__main__":
    unittest.main()
