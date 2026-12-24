import math
import os
import sys
import unittest

import numpy as np

_STB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _STB_ROOT not in sys.path:
    sys.path.insert(0, _STB_ROOT)

from stb_engine import (
    format_pushover_results,
    parse_input,
    pushover_model,
    solve_model,
)
from stb_engine.errors import StbParseError, StbSolveError

from classes.nlspring import Skeleton, SpringState
from classes.pushover import SPRING_AXIAL

_OUT = os.path.join(_STB_ROOT, "tests", "_tmp_out", "pushover")

STEEL = "MATE, 1, STEEL, 205000, 79000, 0.0, 1.2e-05, 78.5"
E = 205000.0e6


def _portal(extra=(), hinges=True):
    """Fixed-base portal, h = 3 m, span 4 m, 100 kN sideways at the beam.
    Plastic hinges of 100 kNm at both ends of the columns."""
    lines = [
        STEEL,
        "SECT, 1, BOX, 1, 0, 200, 200",
        "NODE, 1, 0, 0, 0", "NODE, 2, 0, 0, 3", "NODE, 3, 4, 0, 3", "NODE, 4, 4, 0, 0",
        "ELEM, 1, 1, 2, 1, 0.0", "ELEM, 2, 2, 3, 1, 0.0", "ELEM, 3, 4, 3, 1, 0.0",
        "CONS, 1, 1, 1, 1, 1, 1, 1", "CONS, 4, 1, 1, 1, 1, 1, 1",
        "PLOD, 2, 0, 100.0, 0, 0, 0, 0, 0",
        "PLAT, 0, 1.0",
    ]
    if hinges:
        lines += ["SKEL, 1, MP100, 0, 0, 100.0, 0.0", "NLEJ, 1, 1, , 1, ", "NLEJ, 3, 1, , 1, "]
    return lines + list(extra)


def _fixed_beam(extra=()):
    """Beam fixed at both ends, L = 6 m in two members, uniform load 1 kN/m
    downwards as a member load. Hinges of 90 kNm at the supports and at
    mid-span."""
    return [
        STEEL,
        "SECT, 1, BOX, 1, 0, 200, 200",
        "NODE, 1, 0, 0, 0", "NODE, 2, 3, 0, 0", "NODE, 3, 6, 0, 0",
        "ELEM, 1, 1, 2, 1, 0.0", "ELEM, 2, 2, 3, 1, 0.0",
        "CONS, 1, 1, 1, 1, 1, 1, 1", "CONS, 3, 1, 1, 1, 1, 1, 1",
        "ELOD, 1, 0, 0, 0.0, 0.0, -1.0, 0.0, 0.0, -1.0",
        "ELOD, 2, 0, 0, 0.0, 0.0, -1.0, 0.0, 0.0, -1.0",
        "SKEL, 1, MP90, 0, 0, 90.0, 0.0",
        "NLEJ, 1, 1, , 1, ", "NLEJ, 2, , , 1, ",
        "PLAT, 0, 1.0",
    ] + list(extra)


def _column(n, p_kn, h_kn=1.0, length=4.0):
    """Cantilever column in n members: axial load in load case 0, tip load in 1.
    Shear deformation is switched off by a huge shear modulus."""
    lines = ["MATE, 1, STEEL, 205000, 79000000, 0.0, 1.2e-05, 0.0", "SECT, 1, BOX, 1, 0, 100, 100"]
    for i in range(n + 1):
        lines.append("NODE, {0}, 0, 0, {1}".format(i + 1, length * i / n))
    for i in range(n):
        lines.append("ELEM, {0}, {1}, {2}, 1, 0.0".format(i + 1, i + 1, i + 2))
    return lines + [
        "CONS, 1, 1, 1, 1, 1, 1, 1",
        "PLOD, {0}, 0, 0, 0, {1}, 0, 0, 0".format(n + 1, -p_kn),
        "PLOD, {0}, 1, {1}, 0, 0, 0, 0, 0".format(n + 1, h_kn),
        "PSTA, 0, 1.0", "PLAT, 1, 1.0",
    ]


def _wall(extra=()):
    """One bay with a rated wall as a shear panel and a softening skeleton."""
    return [
        "MATE, 1, SUGI, 9500, 633, 5.0, 3.0e-06, 20",
        "SECT, 1, C120, 1, 0, 120, 120",
        "NODE, 1, 0, 0, 0", "NODE, 2, 1.82, 0, 0", "NODE, 3, 1.82, 0, 2.73", "NODE, 4, 0, 0, 2.73",
        "ELEM, 1, 1, 4, 1, 0.0", "ELEM, 2, 2, 3, 1, 0.0", "ELEM, 3, 4, 3, 1, 0.0",
        "CONS, 1, 1, 1, 1, 1, 1, 1", "CONS, 2, 1, 1, 1, 1, 1, 1",
        "WWLL, 1, W1, 1, 2.0, , , 0, 0.0083333333, 1, 2, 3, 4, , 1",
        "PLOD, 4, 0, 1.0, 0, 0, 0, 0, 0",
        "SKEL, 1, WALL, 0, 0, 4.0, 0.3, 6.0, -0.2, 2.0, 0.0",
        "NLWW, 1, 1", "PLAT, 0, 1.0",
    ] + list(extra)


def _braced(extra=()):
    """Rigid frame with two pin-ended braces that work in tension only (50 kN)."""
    return [
        STEEL,
        "SECT, 1, BOX, 1, 0, 100, 100", "SECT, 2, ROD, 1, 0, 20, 20",
        "NODE, 1, 0, 0, 0", "NODE, 2, 4, 0, 0", "NODE, 3, 4, 0, 3", "NODE, 4, 0, 0, 3",
        "ELEM, 1, 1, 4, 1, 0.0", "ELEM, 2, 2, 3, 1, 0.0", "ELEM, 3, 4, 3, 1, 0.0",
        "ELEM, 4, 1, 3, 2, 0.0", "ELEM, 5, 2, 4, 2, 0.0",
        "EJNT, 4, 0, 0, 0, 0", "EJNT, 5, 0, 0, 0, 0",
        "CONS, 1, 1, 1, 1, 1, 1, 1", "CONS, 2, 1, 1, 1, 1, 1, 1",
        "PLOD, 4, 0, 1.0, 0, 0, 0, 0, 0",
        "SKEL, 1, BRACE, 0, 1, 50.0, 0.0", "NLAX, 4, 1", "NLAX, 5, 1", "PLAT, 0, 1.0",
    ] + list(extra)


class TestSpringLaw(unittest.TestCase):
    """The skeleton curve and the state of one spring, followed by hand."""

    def test_bilinear_skeleton(self):
        sk = Skeleton(1, "B", 0, 0, [100.0, 0.1])
        curve = sk.curve(1000.0)
        self.assertAlmostEqual(curve.d_yield, 0.1)
        self.assertEqual(curve.value(0.05), (50.0, 1000.0, 0))
        f, slope, seg = curve.value(0.3)
        self.assertAlmostEqual(f, 100.0 + 100.0 * 0.2)
        self.assertEqual((slope, seg), (100.0, 1))

    def test_trilinear_with_falling_branch_ends_at_zero(self):
        # 100 at 0.1, rises at 0.5 k to 150 (d = 0.2), falls at -0.25 k.
        curve = Skeleton(1, "T", 0, 0, [100.0, 0.5, 150.0, -0.25]).curve(1000.0)
        self.assertAlmostEqual(curve.d[1], 0.2)
        self.assertAlmostEqual(curve.value(0.15)[0], 125.0)
        self.assertAlmostEqual(curve.value(0.4)[0], 150.0 - 250.0 * 0.2)
        self.assertAlmostEqual(curve.d_zero, 0.8)
        self.assertEqual(curve.value(1.0)[:2], (0.0, 0.0))
        self.assertEqual([curve.segment(d) for d in (0.05, 0.15, 0.3)], [0, 1, 2])

    def test_ratios_refer_to_the_reference_stiffness(self):
        # A hinge at a rigid end: nearly rigid up to yield, 0.1 x k_ref beyond.
        curve = Skeleton(1, "H", 0, 0, [100.0, 0.1]).curve(1.0e9, 1000.0)
        self.assertAlmostEqual(curve.d_yield, 1.0e-7)
        self.assertAlmostEqual(curve.value(0.1)[1], 100.0)

    def test_unloads_elastically_and_slides_at_zero_force(self):
        s = SpringState(Skeleton(1, "B", 0, 0, [100.0, 0.0]), 1000.0)
        self.assertEqual(s.force(0.05), (50.0, 1000.0))
        s.commit(0.3)
        self.assertEqual(s.f, 100.0)
        self.assertAlmostEqual(s.force(0.25)[0], 50.0)       # unloading at k0
        self.assertEqual(s.force(0.25)[1], 1000.0)
        self.assertEqual(s.force(0.35), (100.0, 0.0))        # back on the plateau
        self.assertEqual(s.force(0.1), (0.0, 0.0))           # slides at zero force
        s.commit(0.1)
        self.assertAlmostEqual(s.force(-0.05)[0], -50.0)     # then the other side
        self.assertEqual(s.force(-0.5), (-100.0, 0.0))
        self.assertAlmostEqual(s.ductility(), 3.0)
        self.assertEqual(s.segment(), 1)

    def test_tension_only(self):
        s = SpringState(Skeleton(1, "T", 0, 1, [100.0, 0.0]), 1000.0)
        self.assertEqual(s.force(-0.2), (0.0, 0.0))
        self.assertEqual(s.force(0.05), (50.0, 1000.0))
        self.assertEqual(s.elastic_limit(), (0.0, 0.1))
        s.commit(-0.2)
        self.assertEqual(s.segment(), 0)

    def test_skeleton_errors(self):
        for values in ([100.0], [0.0, 0.1], [100.0, 0.5, 80.0, 0.0], [100.0, -0.5, 150.0, 0.0],
                       [100.0, 0.0, 150.0, 0.0]):
            with self.subTest(values=values):
                with self.assertRaises(ValueError):
                    Skeleton(1, "X", 0, 0, values)
        with self.assertRaises(ValueError):
            Skeleton(1, "X", 9, 0, [100.0, 0.0])
        with self.assertRaises(ValueError):
            Skeleton(1, "X", 0, 2, [100.0, 0.0])


class TestElasticRange(unittest.TestCase):
    """Before anything yields the analysis is the static one."""

    def test_equals_the_static_solve(self):
        extra = [
            "EJNT, 2, 20000, , 30000, ",
            "ELOD, 2, 1, 0, 0.0, 0.0, -12.0, 0.0, 0.0, -12.0",
            "PLOD, 3, 1, 0, 0, -30.0, 0, 0, 0",
            "PSTA, 1, 1.0",
            "NLEJ, 2, 1, , 1, ",
        ]
        static = solve_model(parse_input(_portal(extra=extra)))
        # Hinges on spring ends only: the very same structure. With hinges at
        # rigid ends too, those are springs of 10^6 x 6EI/L before yielding.
        springs_only = [l for l in _portal(extra=extra) if not l.startswith(("NLEJ, 1", "NLEJ, 3"))]
        for lines, rtol in ((springs_only, 1e-9), (_portal(extra=extra), 5e-6)):
            res = pushover_model(parse_input(lines), control="load", target=0.5, steps=4)
            self.assertEqual(res.events, [])
            self.assertIsNone(res.stopped)
            for step, fac in ((0, (0.0, 1.0)), (4, (0.5, 1.0))):
                for i, nid in enumerate(res.node_ids):
                    d = np.asarray(static.nodes_by_id[nid].disps)
                    np.testing.assert_allclose(res.disps[step, i], fac[0] * d[:, 0] + fac[1] * d[:, 1],
                                               rtol=rtol, atol=1e-13)
                for k, e in enumerate(static.elms):
                    f = np.asarray(e.forces)
                    np.testing.assert_allclose(res.elem_forces[step, k],
                                               fac[0] * f[:, 0] + fac[1] * f[:, 1],
                                               rtol=max(rtol, 1e-6), atol=0.1)
        np.testing.assert_allclose(res.load_factor, [0.0, 0.125, 0.25, 0.375, 0.5])
        np.testing.assert_allclose(res.base_shear[-1], [50.0e3, 0.0, 0.0])
        # The spring force is the member-end moment (the sign is the spring's own).
        k = res.elem_ids.index(2)
        moments = sorted(abs(float(v)) for v in (res.elem_forces[4, k, 4], res.elem_forces[4, k, 10]))
        springs = sorted(abs(float(v)) for v in res.spring_force[4, -2:])
        np.testing.assert_allclose(springs, moments, rtol=1e-6)

    def test_no_springs_is_reported(self):
        res = pushover_model(parse_input(_portal(hinges=False)), steps=2)
        self.assertTrue(any("no nonlinear springs" in w for w in res.warnings))
        self.assertEqual(res.num_steps, 2)


class TestCollapseLoads(unittest.TestCase):
    """Collapse loads of plastic analysis, and the order of the hinges."""

    def test_portal_sway_mechanism(self):
        res = pushover_model(parse_input(_portal()), control="disp", target=0.06, steps=30)
        self.assertIsNone(res.stopped)
        self.assertEqual(res.num_steps, 30)
        # Four hinges of Mp in the columns: H = 4 Mp / h.
        self.assertAlmostEqual(res.load_factor[-1] * 100.0, 4.0 * 100.0 / 3.0, places=6)
        self.assertAlmostEqual(float(np.max(res.load_factor)), 4.0 / 3.0, places=8)
        order = [res.springs[i].comp for _, i, _ in res.events]
        self.assertEqual(order, ["Ryi", "Ryi", "Ryj", "Ryj"])
        self.assertLess(res.events[0][0], res.events[2][0])
        # The hinge moments are Mp, and the columns carry the whole load.
        for k in (0, 2):
            self.assertAlmostEqual(abs(res.elem_forces[-1, k, 4]), 100.0e3, delta=0.5)
            self.assertAlmostEqual(abs(res.elem_forces[-1, k, 10]), 100.0e3, delta=0.5)
        np.testing.assert_allclose(np.abs(res.spring_force[-1]), 100.0e3, rtol=1e-9)
        for s in (3, 10, 30):
            shear = abs(res.elem_forces[s, 0, 2]) + abs(res.elem_forces[s, 2, 2])
            self.assertAlmostEqual(shear, res.load_factor[s] * 100.0e3, delta=1.0)
        self.assertTrue(np.all(res.spring_ductility[-1] > 5.0))
        self.assertTrue(np.all(res.spring_segment[-1] == 1))

    def test_first_yield_is_where_the_elastic_moment_reaches_mp(self):
        static = solve_model(parse_input(_portal(hinges=False)))
        m_base = max(abs(float(static.elms[0].forces[4, 0])), abs(float(static.elms[2].forces[4, 0])))
        lam_y = 100.0e3 / m_base
        res = pushover_model(parse_input(_portal()), control="load", target=1.3, steps=260)
        first = res.events[0][0]
        self.assertLessEqual(res.load_factor[first - 1], lam_y + 1e-9)
        self.assertGreaterEqual(res.load_factor[first], lam_y - 1e-9)

    def test_load_control_stops_at_the_collapse_load(self):
        res = pushover_model(parse_input(_portal()), control="load", target=2.0, steps=20)
        self.assertIsNotNone(res.stopped)
        self.assertIn("no equilibrium beyond load factor", res.stopped)
        self.assertLess(res.load_factor[-1], 4.0 / 3.0)
        self.assertGreater(res.load_factor[-1], 4.0 / 3.0 - 1e-3)

    def test_hardening_hinges_carry_on(self):
        lines = [l.replace("100.0, 0.0", "100.0, 0.02") if l.startswith("SKEL") else l for l in _portal()]
        res = pushover_model(parse_input(lines), control="load", target=1.5, steps=30)
        self.assertIsNone(res.stopped)
        self.assertAlmostEqual(res.load_factor[-1], 1.5)
        self.assertTrue(np.all(np.diff(res.control_disp) > 0.0))
        self.assertTrue(np.all(np.abs(res.spring_force[-1]) > 100.0e3))

    def test_fixed_beam_under_a_member_load(self):
        # Hinges at the supports at w = 12 Mp / L^2, collapse at 16 Mp / L^2.
        res = pushover_model(parse_input(_fixed_beam()), control="disp", target=-0.05,
                             steps=100, node=2, direction="z")
        self.assertIsNone(res.stopped)
        w_y = 12.0 * 90.0 / 36.0
        w_u = 16.0 * 90.0 / 36.0
        self.assertAlmostEqual(float(np.max(res.load_factor)), w_u, places=4)
        first = res.events[0][0]
        self.assertLessEqual(res.load_factor[first - 1], w_y + 1e-9)
        self.assertGreaterEqual(res.load_factor[first], w_y - 1e-9)
        self.assertEqual(sorted(res.springs[i].label() for _, i, _ in res.events),
                         ["EJNT 1 Ryi", "EJNT 1 Ryj", "EJNT 2 Ryj"])
        self.assertEqual(res.springs[res.events[-1][1]].label(), "EJNT 1 Ryj")
        # End, centre and end moments of the first member at collapse: the
        # parabola of the member load between -Mp at the support and +Mp at mid-span.
        f = res.elem_forces[-1, 0]
        self.assertAlmostEqual(abs(f[4]), 90.0e3, delta=1.0)
        self.assertAlmostEqual(abs(f[10]), 90.0e3, delta=1.0)
        self.assertAlmostEqual(f[4] * f[10], -(90.0e3 ** 2), delta=2.0e5)
        chord = 0.5 * (f[4] + f[10])
        self.assertAlmostEqual(abs(f[12] - chord), w_u * 1.0e3 * 3.0 ** 2 / 8.0, delta=1.0)

    def test_hinge_on_a_spring_end(self):
        # Cantilever on a rotational spring k at the base: yield at H = My / L,
        # then the spring has 0.2 k.
        k_spring = 5000.0e3
        lines = [
            STEEL, "SECT, 1, BOX, 1, 0, 200, 200",
            "NODE, 1, 0, 0, 0", "NODE, 2, 0, 0, 3",
            "ELEM, 1, 1, 2, 1, 0.0",
            "EJNT, 1, {0}, , , ".format(k_spring * 1e-3),
            "CONS, 1, 1, 1, 1, 1, 1, 1",
            "PLOD, 2, 0, 1.0, 0, 0, 0, 0, 0",
            "SKEL, 1, S, 0, 0, 30.0, 0.2", "NLEJ, 1, 1, , , ", "PLAT, 0, 1.0",
        ]
        static = solve_model(parse_input(lines))
        flex = float(np.asarray(static.nodes_by_id[2].disps)[0, 0]) / 1.0e3      # m / N
        res = pushover_model(parse_input(lines), control="load", target=20.0, steps=20)
        d = res.disps[:, 1, 0]
        np.testing.assert_allclose(d[:11], res.load_factor[:11] * 1.0e3 * flex, rtol=1e-9)
        # Past H = 10 kN the spring adds L^2 (1/(0.2 k) - 1/k) to the flexibility.
        flex2 = flex + 9.0 * (1.0 / (0.2 * k_spring) - 1.0 / k_spring)
        np.testing.assert_allclose(d[20] - d[10], 10.0e3 * flex2, rtol=1e-9)
        self.assertAlmostEqual(res.spring_ductility[-1, 0], 1.0 + 30.0e3 / (0.2 * k_spring) / (30.0e3 / k_spring))


class TestWallsAndBraces(unittest.TestCase):

    def test_wall_follows_its_skeleton_through_the_falling_branch(self):
        mdl = parse_input(_wall())
        res = pushover_model(mdl, control="disp", target=0.08, steps=80, node=4, direction="x")
        self.assertIsNone(res.stopped)
        k = float(res.spring_k0[0])
        self.assertAlmostEqual(k, mdl.wshears[0].k)
        d1 = 4.0e3 / k
        d2 = d1 + 2.0e3 / (0.3 * k)
        d3 = d2 + 4.0e3 / (0.2 * k)

        def skeleton(x):
            if x <= d1:
                return k * x
            if x <= d2:
                return 4.0e3 + 0.3 * k * (x - d1)
            if x <= d3:
                return 6.0e3 - 0.2 * k * (x - d2)
            return 2.0e3

        q = res.spring_force[:, 0]
        d = res.spring_def[:, 0]
        np.testing.assert_allclose(q, [skeleton(x) for x in d], rtol=1e-10, atol=1e-6)
        self.assertGreater(float(np.max(d)), d2)
        self.assertLess(q[-1], float(np.max(q)) - 1.0e3)      # it did come down
        np.testing.assert_allclose(res.wall_shear[:, 0], q, atol=1e-6)
        self.assertEqual([seg for _, _, seg in res.events], [1, 2])
        # The frame takes what the wall does not.
        frame = np.abs(res.elem_forces[:, 0, 2]) + np.abs(res.elem_forces[:, 1, 2])
        applied = res.load_factor * 1.0e3
        self.assertTrue(np.all(frame[1:] > 0.0))
        self.assertTrue(np.all(applied[1:] > q[1:]))

    def test_wall_of_equivalent_braces_follows_its_skeleton(self):
        lines = [l.replace("WWLL, 1, W1, 1,", "WWLL, 1, W1, 0,") for l in _wall()]
        mdl = parse_input(lines)
        res = pushover_model(mdl, control="disp", target=0.08, steps=80, node=4, direction="x")
        self.assertIsNone(res.stopped)
        # One axial spring per brace, each with its share of the wall's curve.
        self.assertEqual([s.kind for s in res.springs], [SPRING_AXIAL, SPRING_AXIAL])
        self.assertEqual({s.wall_id for s in res.springs}, {1})
        q = res.wall_shear[:, 0]
        length = float(np.hypot(1.82, 2.73))
        np.testing.assert_allclose(
            q, (res.spring_force[:, 0] - res.spring_force[:, 1]) * 1.82 / length, rtol=1e-9, atol=1e-6)
        np.testing.assert_allclose(res.spring_force[:, 0], -res.spring_force[:, 1], rtol=2e-2, atol=1.0)
        # Both braces pass the same points in the same step: 4 kN, then the 6 kN peak.
        self.assertEqual([seg for _, _, seg in res.events], [1, 1, 2, 2])
        first, peak = res.events[0][0], res.events[2][0]
        self.assertTrue(q[first - 1] < 4.0e3 <= q[first] + 1.0)
        self.assertAlmostEqual(float(np.max(q)), 6.0e3, delta=60.0)
        self.assertLessEqual(float(np.max(q)), 6.0e3 + 1e-6)
        self.assertLess(abs(int(np.argmax(q)) - peak), 2)
        self.assertLess(q[-1], 4.0e3)                           # on the falling branch

    def test_nonlinear_wall_of_wall_elements_is_refused(self):
        lines = [l.replace("WWLL, 1, W1, 1,", "WWLL, 1, W1, 3,") + (", 1, 9" if l.startswith("WWLL") else "")
                 for l in _wall()]
        with self.assertRaises(StbSolveError) as cm:
            pushover_model(parse_input(lines), steps=2)
        self.assertIn("shear panel model", str(cm.exception))

    def test_tension_only_braces(self):
        res = pushover_model(parse_input(_braced()), control="disp", target=0.03, steps=30,
                             node=4, direction="x")
        self.assertIsNone(res.stopped)
        k4 = res.elem_ids.index(4)
        k5 = res.elem_ids.index(5)
        # The brace in tension yields at 50 kN; the other one carries nothing.
        self.assertAlmostEqual(res.elem_forces[-1, k4, 0], 50.0e3, delta=0.5)
        np.testing.assert_allclose(res.elem_forces[:, k5, 0], 0.0, atol=1e-3)
        self.assertEqual([res.springs[i].label() for _, i, _ in res.events], ["AXIAL 4 N"])
        # Before yield the frame is the one without the slack brace.
        lines = [l for l in _braced() if not l.startswith(("ELEM, 5", "EJNT, 5", "NLAX", "SKEL", "PLAT"))]
        static = solve_model(parse_input(lines))
        d = float(np.asarray(static.nodes_by_id[4].disps)[0, 0])
        self.assertAlmostEqual(res.control_disp[1] / res.load_factor[1], d, delta=abs(d) * 1e-8)


class TestPDelta(unittest.TestCase):
    """P-Delta effect of the axial forces under the initial loads."""

    L = 4.0
    EI = E * 0.1 ** 4 / 12.0

    def _tip(self, n, p, pdelta=True):
        res = pushover_model(parse_input(_column(n, p * 1e-3)), control="load", target=1.0,
                             steps=2, pdelta=pdelta)
        return res, float(res.disps[-1, -1, 0] - res.disps[0, -1, 0])

    def test_one_member_is_the_storey_effect(self):
        # A single member acts as a link: u = H / (k - P / L).
        p_cr = math.pi ** 2 * self.EI / (4.0 * self.L ** 2)
        k = 3.0 * self.EI / self.L ** 3
        for ratio in (0.2, 0.5):
            p = ratio * p_cr
            res, d = self._tip(1, p)
            self.assertAlmostEqual(d, 1.0e3 / (k - p / self.L), delta=d * 1e-6)
            # The base moment includes P x displacement.
            self.assertAlmostEqual(abs(res.elem_forces[-1, 0, 4]), 1.0e3 * self.L + p * d, delta=0.05)

    def test_divided_column_approaches_the_beam_column(self):
        p_cr = math.pi ** 2 * self.EI / (4.0 * self.L ** 2)
        p = 0.5 * p_cr
        kl = math.sqrt(p / self.EI) * self.L
        exact = 1.0e3 * self.L ** 3 / (3.0 * self.EI) * 3.0 * (math.tan(kl) - kl) / kl ** 3
        errors = []
        for n in (2, 8):
            _, d = self._tip(n, p)
            errors.append(abs(d / exact - 1.0))
        self.assertLess(errors[1], 0.005)
        self.assertLess(errors[1], errors[0])
        # About 1 / (1 - P / Pcr) times the first-order displacement.
        _, d1 = self._tip(8, p, pdelta=False)
        self.assertAlmostEqual(d1, 1.0e3 * self.L ** 3 / (3.0 * self.EI), delta=d1 * 1e-5)
        _, d2 = self._tip(8, p)
        self.assertAlmostEqual(d2 / d1, 2.0, delta=0.03)

    def test_tension_stiffens(self):
        _, d0 = self._tip(1, 0.0)
        _, dt = self._tip(1, -50.0e3)
        _, dc = self._tip(1, 50.0e3)
        self.assertLess(dt, d0)
        self.assertGreater(dc, d0)

    def test_lowers_the_collapse_load(self):
        gravity = ["PLOD, 2, 1, 0, 0, -300.0, 0, 0, 0", "PLOD, 3, 1, 0, 0, -300.0, 0, 0, 0", "PSTA, 1, 1.0"]
        plain = pushover_model(parse_input(_portal(extra=gravity)), control="disp", target=0.06, steps=30)
        with_pd = pushover_model(parse_input(_portal(extra=gravity)), control="disp", target=0.06,
                                 steps=30, pdelta=True)
        self.assertAlmostEqual(float(np.max(plain.load_factor)), 4.0 / 3.0, places=6)
        # Past the mechanism the load falls by (sum of P) x displacement / h.
        lam = with_pd.load_factor
        d = with_pd.control_disp
        self.assertLess(lam[-1], lam[-2])
        slope = (lam[-1] - lam[-2]) * 100.0e3 / (d[-1] - d[-2])
        self.assertAlmostEqual(slope, -600.0e3 / 3.0, delta=600.0e3 / 3.0 * 0.01)
        self.assertLess(float(np.max(lam)), 4.0 / 3.0)


class TestLevels(unittest.TestCase):

    def test_storey_shear_and_drift(self):
        res = pushover_model(parse_input(_portal(extra=["DLVL, 3.0"])), control="disp",
                             target=0.03, steps=15)
        np.testing.assert_allclose(res.level_z, [3.0])
        np.testing.assert_allclose(res.level_shear[:, 0, 0], res.load_factor * 100.0e3)
        mean = 0.5 * (res.disps[:, 1, 0] + res.disps[:, 2, 0])
        np.testing.assert_allclose(res.level_disp[:, 0, 0], mean, atol=1e-12)
        np.testing.assert_allclose(res.level_drift()[:, 0, 0], mean / 3.0, atol=1e-12)
        self.assertIn("PLVL", format_pushover_results(parse_and_run(_portal(extra=["DLVL, 3.0"]))))


def _read(path):
    with open(path) as f:
        return f.read()


def parse_and_run(lines, **kw):
    mdl = parse_input(lines)
    pushover_model(mdl, **kw)
    return mdl


class TestRecordsAndFiles(unittest.TestCase):

    def test_records_are_read_and_echoed(self):
        extra = ["SKEL, 7, TRI, 0, 1, 40.0, 0.5, 60.0, -0.1",
                 "NLAX, 2, 7", "PSTA, 0, 0.5", "PUSH, 1, 25.0, 40, 2, X, 1"]
        mdl = parse_input(_portal(extra=extra))
        sk = mdl.skels[7]
        self.assertEqual((sk.name, sk.hyst, sk.side), ("TRI", 0, 1))
        self.assertEqual(sk.forces, [40.0e3, 60.0e3])
        self.assertEqual(sk.ratios, [0.5, -0.1])
        self.assertEqual(mdl.nlej, [(1, [1, None, 1, None]), (3, [1, None, 1, None])])
        self.assertEqual(mdl.nlax, [(2, 7)])
        push = mdl.push
        self.assertEqual((push.control, push.steps, push.node, push.direction, push.pdelta),
                         (1, 40, 2, 0, True))
        self.assertAlmostEqual(push.target, 0.025)
        self.assertEqual(push.static_load_cases, {0: 0.5})
        self.assertEqual(push.lateral_load_cases, {0: 1.0})

        from classes.io import RegisterInputData
        echo = parse_input(RegisterInputData(mdl).splitlines())
        self.assertEqual(echo.skels[7].forces, sk.forces)
        self.assertEqual(echo.skels[7].ratios, sk.ratios)
        self.assertEqual(echo.skels[7].side, 1)
        self.assertEqual(echo.nlej, mdl.nlej)
        self.assertEqual(echo.nlax, mdl.nlax)
        self.assertEqual((echo.push.control, echo.push.steps, echo.push.node, echo.push.direction,
                          echo.push.pdelta), (1, 40, 2, 0, True))
        self.assertAlmostEqual(echo.push.target, 0.025)
        self.assertEqual(echo.push.static_load_cases, {0: 0.5})

        plain = RegisterInputData(parse_input(_portal(hinges=False)[:-1]))
        for key in ("SKEL", "NLEJ", "NLAX", "NLWW", "PUSH", "PSTA", "PLAT"):
            self.assertNotIn(key, plain)

    def test_settings_of_the_model_are_used(self):
        mdl = parse_and_run(_portal(extra=["PUSH, 1, 60.0, 30, 3, X"]))
        res = mdl.pushover
        self.assertEqual((res.control, res.control_node, res.control_direction), (1, 3, 0))
        self.assertAlmostEqual(res.control_disp[-1], 0.060)
        self.assertEqual(res.num_steps, 30)
        # Arguments override the records.
        res = pushover_model(parse_input(_portal(extra=["PUSH, 1, 60.0, 30, 3, X"])),
                             control="load", target=1.0, steps=4)
        self.assertEqual(res.control, 0)
        self.assertAlmostEqual(res.load_factor[-1], 1.0)

    def test_record_errors(self):
        for bad in ("SKEL, 0, X, 0, 0, 10, 0", "SKEL, 1, X, 0, 0, 10, 0",   # id 1 is taken
                    "SKEL, 2, X, 0, 0, 10", "SKEL, 2, X, 5, 0, 10, 0",
                    "NLEJ, 2, , , , ", "NLEJ, 1, 1, , , ", "NLEJ, 2, 9, , , ",
                    "NLAX, 2, 9", "NLWW, 1, 9",
                    "PLAT, 0", "PUSH, 2, 1.0", "PUSH, 0, 0.0", "PUSH, 0, 1.0, 0",
                    "PUSH, 1, 10, 10, 2, Q"):
            with self.subTest(bad=bad):
                with self.assertRaises(StbParseError):
                    parse_input(_portal(extra=[bad]))

    def test_solve_errors(self):
        cases = [
            (dict(lateral_load_cases={}), "lateral load cases"),
            (dict(lateral_load_cases={5: 1.0}), "load case 5 is not in the model"),
            (dict(static_load_cases={5: 1.0}), "load case 5 is not in the model"),
            (dict(node=99), "Control node 99"),
            (dict(control="disp"), "target displacement"),
            (dict(control="disp", target=0.01, node=1), "is supported"),
            (dict(control="sideways"), "control must be"),
            (dict(steps=0), "steps must be"),
        ]
        for kw, text in cases:
            with self.subTest(kw=kw):
                with self.assertRaises(StbSolveError) as cm:
                    pushover_model(parse_input(_portal()), **kw)
                self.assertIn(text, str(cm.exception))
        with self.assertRaises(StbSolveError) as cm:
            pushover_model(parse_input(_portal(extra=["EJNT, 2, 0, , , ", "NLEJ, 2, 1, , , "])))
        self.assertIn("pin", str(cm.exception))
        with self.assertRaises(StbSolveError) as cm:
            pushover_model(parse_input(_portal(extra=["NLWW, 5, 1"])))
        self.assertIn("wall 5 is not in the model", str(cm.exception))

    def test_result_text(self):
        mdl = parse_and_run(_portal(), control="disp", target=0.06, steps=30)
        txt = format_pushover_results(mdl)
        rows = [l for l in txt.splitlines() if l.startswith("PSTP")]
        self.assertEqual(len(rows), 31)
        last = [float(v) for v in rows[-1].split(",")[1:]]
        self.assertEqual(last[0], 30)
        self.assertAlmostEqual(last[1], 4.0 / 3.0, places=5)
        self.assertAlmostEqual(last[2], 60.0, places=3)
        self.assertAlmostEqual(last[3], 400.0 / 3.0, places=3)
        self.assertEqual(last[6], 4)
        self.assertEqual(len([l for l in txt.splitlines() if l.startswith("PYLD")]), 4)
        spr = [l for l in txt.splitlines() if l.startswith("PSPR")]
        self.assertEqual(len(spr), 4)
        self.assertAlmostEqual(abs(float(spr[0].split(",")[4])), 100.0, places=3)
        self.assertEqual(len([l for l in txt.splitlines() if l.startswith("PNDS")]), 4)
        efc = [l for l in txt.splitlines() if l.startswith("PEFC")]
        self.assertEqual(len(efc), 3)
        self.assertEqual(len(efc[0].split(",")), 16)
        self.assertIn("# CONTROL: displacement of node 2 in X to 60 mm", txt)

        # Another step can be written instead of the last.
        early = format_pushover_results(mdl, step=2)
        self.assertIn("SPRINGS AT STEP 2", early)
        self.assertAlmostEqual(abs(float([l for l in early.splitlines()
                                          if l.startswith("PSPR")][0].split(",")[4])),
                               abs(mdl.pushover.spring_force[2, 0]) * 1e-3, places=3)
        with self.assertRaises(StbSolveError):
            format_pushover_results(mdl, step=31)

    def test_cli(self):
        from stb_cli.main import main

        os.makedirs(_OUT, exist_ok=True)
        dat = os.path.join(_OUT, "portal.dat")
        with open(dat, "w") as f:
            f.write("\n".join(_portal()) + "\n")
        out = os.path.join(_OUT, "portal.psh")
        self.assertEqual(main(["pushover", dat, "-o", out, "--control", "disp", "--target", "60",
                               "--steps", "30", "--node", "2", "--direction", "x", "-q"]), 0)
        txt = _read(out)
        self.assertIn("# CONTROL: displacement of node 2 in X to 60 mm", txt)
        self.assertEqual(len([l for l in txt.splitlines() if l.startswith("PSTP")]), 31)

        # Load control past the collapse load ends early with a warning, not an error.
        self.assertEqual(main(["pushover", dat, "-o", out, "--target", "2", "--steps", "20", "-q"]), 0)
        self.assertIn("# WARNING: Stopped after step", _read(out))

        self.assertEqual(main(["pushover", dat, "-o", out, "--lateral-lc", "0:2", "--target", "0.5",
                               "--steps", "5", "--pdelta", "--step", "3", "-q"]), 0)
        txt = _read(out)
        self.assertIn("load factor x (LC 0 x 2)", txt)
        self.assertIn("# P-DELTA: on", txt)
        self.assertIn("SPRINGS AT STEP 3", txt)

        self.assertEqual(main(["pushover", dat, "--lateral-lc", "all", "-q"]), 1)
        self.assertEqual(main(["pushover", dat, "--steps", "0", "-q"]), 1)
        self.assertEqual(main(["pushover", dat, "--lateral-lc", "7", "-q"]), 2)

    def test_large_displacement_warning(self):
        path = os.path.join(_STB_ROOT, "data", "sample_pushover.dat")
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()

        def run(**kw):
            mdl = parse_input(lines)
            return pushover_model(mdl, **kw)

        # As in the file (200 mm over a height of 7 m): no warning.
        self.assertFalse(any("small-displacement" in w for w in run().warnings))
        # Load control up to and past the capacity: the displacement runs away.
        res = run(control="load", target=1.0, steps=80)
        hit = [w for w in res.warnings if "small-displacement" in w]
        self.assertEqual(len(hit), 1)
        self.assertIn("lower it, or use displacement control", hit[0])
        self.assertIn("height of the model (7 m)", hit[0])
        res = run(control="load", target=0.95, steps=80)
        self.assertFalse(any("small-displacement" in w for w in res.warnings))
        res = run(control="disp", target=2.0, steps=40)
        hit = [w for w in res.warnings if "small-displacement" in w]
        self.assertEqual(len(hit), 1)
        self.assertIn("Check the target displacement", hit[0])

    def test_gui_view(self):
        import base64

        from stb_gui.pushover_view import (
            build_pushover_view, last_result_forces, last_result_text, pushover_defaults,
        )

        os.makedirs(_OUT, exist_ok=True)
        dat = os.path.join(_OUT, "gui_portal.dat")
        with open(dat, "w") as f:
            f.write("\n".join(_portal(extra=["PUSH, 1, 60, 30, 2, X, 0", "DLVL, 3.0"])) + "\n")
        path = os.path.relpath(dat, _STB_ROOT)

        d = pushover_defaults(path)
        self.assertTrue(d["from_file"])
        self.assertEqual((d["lateral_lc"], d["control"], d["target"], d["steps"], d["node"], d["direction"]),
                         ("0", 1, 60.0, 30, 2, "x"))
        self.assertEqual(d["springs"], 4)

        v = build_pushover_view(path, lateral_lc="0", control=1, target=60.0, steps=30, node=2,
                                direction="x")
        self.assertEqual(v["steps"], 30)
        self.assertAlmostEqual(v["control_disp_mm"][-1], 60.0, places=6)
        self.assertAlmostEqual(max(v["load_factor"]), 4.0 / 3.0, places=6)
        self.assertEqual(len(v["springs"]), 4)
        self.assertEqual([o["point"] for o in v["order"]], [1, 1, 1, 1])
        # A hinge is drawn near its own end of the member.
        hinge = v["springs"][0]
        self.assertEqual((hinge["kind"], hinge["comp"]), ("EJNT", "Ryi"))
        self.assertGreater(hinge["at"][0][1], 0.8)

        def floats(text):
            return np.frombuffer(base64.b64decode(text), dtype="<f4")

        frames = floats(v["frames_b64"]).reshape(31, 4, 3)
        k = [n[0] for n in v["nodes"]].index(2)
        np.testing.assert_allclose(frames[:, k, 0] * 1e3, v["control_disp_mm"], atol=1e-3)
        moments = floats(v["spring_force_b64"]).reshape(31, 4)
        self.assertAlmostEqual(float(np.max(np.abs(moments))), 100.0, places=3)
        self.assertEqual(float(np.max(floats(v["spring_point_b64"]))), 1.0)
        self.assertEqual(v["yielded"][-1], 4)
        self.assertEqual(v["yielded"][0], 0)
        level = v["levels"][0]
        np.testing.assert_allclose(level["shear_kn"]["X"], np.array(v["load_factor"]) * 100.0, atol=1e-3)

        raw = last_result_forces(v["key"], "My")
        forces = np.frombuffer(raw, dtype="<f4").reshape(31, 3, 2)
        self.assertAlmostEqual(float(np.max(np.abs(forces))), 100.0, places=3)
        np.testing.assert_allclose(forces[0], 0.0, atol=1e-6)        # change from step 0
        self.assertIsNone(last_result_forces("other", "My"))
        with self.assertRaises(ValueError):
            last_result_forces(v["key"], "Mx")
        self.assertIn("SPRINGS AT STEP 12", last_result_text(v["key"], 12))
        self.assertIsNone(last_result_text("other"))
        with self.assertRaises(ValueError):
            last_result_text(v["key"], 99)

        with self.assertRaises(ValueError):
            build_pushover_view(path, lateral_lc="7")
        with self.assertRaises(ValueError):
            build_pushover_view(path, lateral_lc="mass")

    def test_gui_routes(self):
        try:
            from fastapi.testclient import TestClient
        except Exception:                                   # pragma: no cover
            self.skipTest("fastapi test client is not available")
        import warnings

        from stb_gui.server import create_app

        os.makedirs(_OUT, exist_ok=True)
        dat = os.path.join(_OUT, "gui_routes.dat")
        with open(dat, "w") as f:
            f.write("\n".join(_portal()) + "\n")
        path = os.path.relpath(dat, _STB_ROOT)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            client = TestClient(create_app())
        self.assertEqual(client.get("/static/pushover.html").status_code, 200)
        self.assertEqual(client.get("/api/pushover/defaults", params={"path": path}).status_code, 200)
        r = client.get("/api/pushover", params={"path": path, "lateral_lc": "0", "control": 0,
                                                "target": 2, "steps": 20})
        self.assertEqual(r.status_code, 200)
        view = r.json()
        self.assertIn("no equilibrium", view["stopped"])
        self.assertLess(view["steps"], 20)
        self.assertEqual(client.get("/api/pushover/forces",
                                    params={"key": view["key"], "component": "N"}).status_code, 200)
        self.assertEqual(client.get("/api/pushover/text", params={"key": view["key"]}).status_code, 200)
        self.assertEqual(client.get("/api/pushover/text", params={"key": "x"}).status_code, 404)
        for bad in ({"lateral_lc": "9"}, {"lateral_lc": "0", "steps": 0}, {"lateral_lc": "0", "control": 3},
                    {"lateral_lc": "0", "direction": "q"}):
            self.assertEqual(client.get("/api/pushover", params=dict(path=path, **bad)).status_code, 400)


if __name__ == "__main__":
    unittest.main()
