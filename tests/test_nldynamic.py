"""Nonlinear time-history analysis: hysteresis rules and the integration."""

import math
import os
import sys
import unittest

import numpy as np

_STB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _STB_ROOT not in sys.path:
    sys.path.insert(0, _STB_ROOT)
_TESTS = os.path.dirname(os.path.abspath(__file__))
if _TESTS not in sys.path:
    sys.path.insert(0, _TESTS)

from stb_engine import dynamic_model, format_dynamic_results, parse_input, pushover_model, solve_model
from stb_engine.errors import StbParseError, StbSolveError
from classes.io import RegisterInputData

from classes.nlspring import (
    HYST_BILINEAR, HYST_SLIP, HYST_TAKEDA, Skeleton, make_state,
)
from classes.wave import GroundMotion
from test_pushover import _portal, _wall

K0 = 1000.0


def _walk(state, targets, n=50):
    """Commit the deformation along straight runs to each target; the points reached."""
    out = []
    d0 = state.d
    for target in targets:
        for d in np.linspace(d0, target, n + 1)[1:]:
            state.commit(float(d))
        out.append(state.f)
        d0 = target
    return out


def _work(state, targets, n=200):
    """Work done on the spring along the path."""
    work = 0.0
    d0, f0 = state.d, state.f
    for target in targets:
        for d in np.linspace(d0, target, n + 1)[1:]:
            state.commit(float(d))
            work += 0.5 * (f0 + state.f) * (d - d0)
            d0, f0 = float(d), state.f
    return work


class TestHysteresisRules(unittest.TestCase):
    """Each rule against forces followed by hand.

    Skeleton: yield 10 at 0.01, then 0.3 x 1000 up to 16 at 0.03, then 50.
    """

    VALUES = [10.0, 0.3, 16.0, 0.05]

    def _state(self, hyst, values=None):
        return make_state(Skeleton(1, "T", hyst, 0, values or self.VALUES), K0)

    def test_all_rules_follow_the_skeleton_on_first_loading(self):
        for hyst in (0, HYST_SLIP, HYST_BILINEAR, HYST_TAKEDA):
            f = _walk(self._state(hyst), [0.005, 0.02, 0.05])
            np.testing.assert_allclose(f, [5.0, 13.0, 17.0], rtol=1e-12, err_msg=str(hyst))
            f = _walk(self._state(hyst), [-0.005, -0.02, -0.05])
            np.testing.assert_allclose(f, [-5.0, -13.0, -17.0], rtol=1e-12, err_msg=str(hyst))

    def test_tangent_is_the_slope_of_the_force(self):
        path = [0.03, -0.02, 0.01, 0.05, -0.06, 0.0, 0.04]
        for hyst in (0, HYST_SLIP, HYST_BILINEAR, HYST_TAKEDA):
            state = self._state(hyst)
            d0 = 0.0
            for target in path:
                for d in np.linspace(d0, target, 23)[1:]:
                    # Just ahead in the direction of travel (the points of the
                    # path sit on corners of the rules), by a central difference.
                    h = 1.0e-9 * (1.0 if target > d0 else -1.0)
                    f1, _ = state.force(float(d) + h)
                    f2, k = state.force(float(d) + 2 * h)
                    f3, _ = state.force(float(d) + 3 * h)
                    if abs((f3 - f2) - (f2 - f1)) < 1.0e-9 * abs(h) * K0:   # no corner here
                        self.assertAlmostEqual((f3 - f1) / (2 * h), k, delta=1.0e-4 * K0,
                                               msg="rule {0} at {1}".format(hyst, d))
                    state.commit(float(d))
                d0 = target

    def test_slip(self):
        s = self._state(HYST_SLIP)
        # To the peak (0.03, 16): the slack ends at 0.03 - 16 / 1000 = 0.014.
        f = _walk(s, [0.03, 0.020, 0.014, 0.005, 0.0, 0.010, 0.020, 0.03, 0.04])
        np.testing.assert_allclose(f, [16.0, 6.0, 0.0, 0.0, 0.0, 0.0, 6.0, 16.0, 16.5], atol=1e-9)
        # The other side is untouched: it starts on its skeleton.
        f = _walk(self._state(HYST_SLIP), [0.03, -0.005, -0.02])
        np.testing.assert_allclose(f, [16.0, -5.0, -13.0], atol=1e-9)

    def test_slip_absorbs_energy_only_while_the_peak_grows(self):
        s = self._state(HYST_SLIP)
        first = _work(s, [0.03, 0.0])
        again = _work(s, [0.03, 0.0, 0.03, 0.0])
        self.assertGreater(first, 0.0)
        self.assertAlmostEqual(again, 0.0, delta=1e-9)

    def test_bilinear(self):
        s = self._state(HYST_BILINEAR, [10.0, 0.1])
        # Yield at 0.01; hardening 100. Elastic range of 20 after any reversal.
        f = _walk(s, [0.03, 0.02, 0.01, -0.01, 0.0])
        np.testing.assert_allclose(f, [12.0, 2.0, -8.0, -10.0, 0.0], atol=1e-9)

    def test_bilinear_closed_loop_work(self):
        s = self._state(HYST_BILINEAR, [10.0, 0.1])
        _walk(s, [0.03, -0.03])
        loop = _work(s, [0.03, -0.03])
        # Parallelogram: plastic part (k0 - 100) yields at 9; 4 x 9 x (0.03 - 0.01).
        self.assertAlmostEqual(loop, 4 * 9.0 * 0.02, places=4)

    def test_bilinear_with_three_slopes_follows_masing(self):
        s = self._state(HYST_BILINEAR)
        # From (0.03, 16): the unloading curve is the skeleton at twice the scale.
        f = _walk(s, [0.03, 0.01, -0.03])
        np.testing.assert_allclose(f, [16.0, -4.0, -16.0], atol=1e-9)

    def test_bilinear_needs_falling_slopes_and_both_sides(self):
        with self.assertRaises(ValueError):
            self._state(HYST_BILINEAR, [10.0, 0.1, 12.0, 0.5])
        with self.assertRaises(ValueError):
            self._state(HYST_BILINEAR, [10.0, 0.3, 16.0, -0.2])
        with self.assertRaises(ValueError):
            make_state(Skeleton(1, "T", HYST_BILINEAR, 1, [10.0, 0.1]), K0)
        with self.assertRaises(ValueError):
            make_state(Skeleton(1, "T", HYST_TAKEDA, -1, [10.0, 0.1]), K0)

    def test_takeda_before_yielding(self):
        s = self._state(HYST_TAKEDA)
        # Peak (0.02, 13): unloading stiffness (13 + 10) / (0.02 + 0.01).
        ku = 23.0 / 0.03
        f = _walk(s, [0.02, 0.01])
        np.testing.assert_allclose(f, [13.0, 13.0 - ku * 0.01], rtol=1e-12)
        # Zero force at d0; from there straight to the cracking point of the other side.
        d0 = 0.02 - 13.0 / ku
        f = _walk(s, [d0, -0.01, -0.02])
        np.testing.assert_allclose(f, [0.0, -10.0, -13.0], atol=1e-9)

    def test_takeda_after_yielding(self):
        s = self._state(HYST_TAKEDA)
        _walk(s, [0.05])                       # peak (0.05, 17), beyond yield (0.03, 16)
        ku = (16.0 + 10.0) / (0.03 + 0.01) * (0.05 / 0.03) ** -0.4
        d0 = 0.05 - 17.0 / ku
        f = _walk(s, [d0])
        self.assertAlmostEqual(f[0], 0.0, delta=1e-9)
        # The other side has not yielded: aim at its yield point (-0.03, -16).
        mid = 0.5 * (d0 - 0.03)
        f = _walk(s, [mid, -0.03, -0.04])
        np.testing.assert_allclose(f, [-8.0, -16.0, -16.5], atol=1e-9)
        # Back: from zero force towards the old peak (0.05, 17).
        ku_neg = (16.0 + 10.0) / 0.04 * (0.04 / 0.03) ** -0.4
        d1 = -0.04 + 16.5 / ku_neg
        f = _walk(s, [d1, 0.5 * (d1 + 0.05), 0.05, 0.06])
        np.testing.assert_allclose(f, [0.0, 8.5, 17.0, 17.5], atol=1e-9)

    def test_takeda_small_loop_returns_to_where_it_left(self):
        s = self._state(HYST_TAKEDA)
        _walk(s, [0.05, -0.04])
        ku_neg = (16.0 + 10.0) / 0.04 * (0.04 / 0.03) ** -0.4
        d1 = -0.04 + 16.5 / ku_neg
        a = 0.5 * (d1 + 0.05)                  # on the line to the peak, force 8.5
        _walk(s, [a])
        fa = s.f
        self.assertAlmostEqual(fa, 8.5, places=9)
        f = _walk(s, [a - 0.002, a, 0.05])     # unload a little, come back, go on
        self.assertLess(f[0], fa)
        self.assertAlmostEqual(f[1], fa, places=9)
        self.assertAlmostEqual(f[2], 17.0, places=9)

    def test_rules_never_give_energy_back(self):
        rng = np.random.default_rng(3)
        for hyst in (0, HYST_SLIP, HYST_BILINEAR, HYST_TAKEDA):
            s = self._state(hyst)
            path = list(rng.uniform(-0.06, 0.06, 40)) + [0.0]
            work = _work(s, path, n=60)
            # Whatever is still stored can be at most the elastic energy of the force left.
            self.assertGreater(work + 1.0e-9, -0.5 * s.f ** 2 / K0 - 1e-9, msg=str(hyst))

    def test_snapshot_restores_the_state(self):
        for hyst in (HYST_SLIP, HYST_BILINEAR, HYST_TAKEDA):
            s = self._state(hyst)
            _walk(s, [0.04, -0.02])
            snap = s.snapshot()
            before = [s.force(d)[0] for d in (-0.05, 0.0, 0.03, 0.06)]
            _walk(s, [0.06, -0.06, 0.01])
            s.restore(snap)
            after = [s.force(d)[0] for d in (-0.05, 0.0, 0.03, 0.06)]
            np.testing.assert_allclose(after, before, rtol=1e-12)


# ---------------------------------------------------------------- one mass

MASS_T = 2000.0


def _bar(hyst, values="300.0, 0.2, 420.0, 0.02", extra=()):
    """A bar along X that works as an axial spring, with one mass at its free end."""
    return [
        "MATE, 1, STEEL, 205000, 79000, 0.0, 1.2e-05, 0.0",
        "SECT, 1, BOX, 1, 0, 100, 100",
        "NODE, 1, 0, 0, 0", "NODE, 2, 2, 0, 0",
        "ELEM, 1, 1, 2, 1, 0.0",
        "CONS, 1, 1, 1, 1, 1, 1, 1", "CONS, 2, 0, 1, 1, 1, 1, 1",
        "NMAS, 2, {0}".format(MASS_T),
        "SKEL, 1, S, {0}, 0, {1}".format(hyst, values),
        "NLAX, 1, 1",
    ] + list(extra)


def _motion(dt=0.002, duration=6.0, peak=4.0):
    t = np.arange(0.0, duration + dt / 2.0, dt)
    ag = peak * np.sin(2.0 * math.pi * 2.5 * t) * np.exp(-0.3 * t) * np.minimum(t / 0.5, 1.0)
    return t, ag


def _reference(skel, k0, mass, h, dt, ag, sub=20):
    """The same single mass by the central difference method with a step 20
    times smaller: another integration scheme, written out here."""
    c = 2.0 * h * math.sqrt(k0 * mass)
    hs = dt / sub
    state = make_state(skel, k0)
    u = 0.0
    um = 0.5 * hs * hs * (-ag[0])
    out = np.zeros(len(ag))
    for k in range(len(ag) - 1):
        for j in range(sub):
            a_g = ag[k] + (ag[k + 1] - ag[k]) * j / sub
            state.commit(u)
            un = (-mass * a_g - state.f + (2.0 * mass / hs ** 2) * u
                  - (mass / hs ** 2 - c / (2.0 * hs)) * um) / (mass / hs ** 2 + c / (2.0 * hs))
            um, u = u, un
        out[k + 1] = u
    return out


class TestSingleMass(unittest.TestCase):

    def _run(self, hyst, **kw):
        dt = 0.002
        _, ag = _motion(dt)
        mdl = parse_input(_bar(hyst))
        res = dynamic_model(mdl, waves={0: GroundMotion.from_samples(dt, ag)}, damping=0.03,
                            out_nodes=[2], out_elems=[1], **kw)
        return mdl, res, dt, ag

    def test_each_rule_matches_another_integration(self):
        for hyst in (0, HYST_SLIP, HYST_BILINEAR, HYST_TAKEDA):
            mdl, res, dt, ag = self._run(hyst)
            self.assertTrue(res.nonlinear)
            k0 = float(res.spring_k0[0])
            ref = _reference(mdl.skels[1], k0, MASS_T * 1.0e3, 0.03, dt, ag)
            got = res.node_hist[2]["disp"][:, 0]
            peak = float(np.max(np.abs(ref)))
            self.assertGreater(float(res.spring_ductility[0]), 10.0)      # well into yielding
            self.assertLess(float(np.sqrt(np.mean((got - ref) ** 2))) / peak, 2.0e-3, msg=str(hyst))
            self.assertAlmostEqual(float(np.max(np.abs(got))) / peak, 1.0, delta=2.0e-3)
            # A permanent offset is left, and both integrations agree on it.
            self.assertAlmostEqual(got[-1], ref[-1], delta=2.0e-3 * peak)

    def test_member_force_is_the_spring_force(self):
        _, res, _, _ = self._run(HYST_BILINEAR)
        self.assertAlmostEqual(res.elem_max[0, 6], res.spring_max_force[0], delta=1.0)
        self.assertAlmostEqual(res.elem_min[0, 6], res.spring_min_force[0], delta=1.0)
        hist = res.elem_hist[1][:, 6]
        np.testing.assert_allclose(hist, res.spring_hist_force[:, 0], rtol=1e-5, atol=1.0)
        # The force never leaves the skeleton: 300 kN, then 420 kN, then 2 % of k0.
        k0 = float(res.spring_k0[0])
        d = float(res.spring_max_def[0])
        d1 = 300.0e3 / k0
        d2 = d1 + 120.0e3 / (0.2 * k0)
        self.assertGreater(d, d2)
        self.assertAlmostEqual(res.spring_max_force[0], 420.0e3 + 0.02 * k0 * (d - d2), delta=5.0)

    def test_energy_balance_and_absorbed_energy(self):
        _, res, _, _ = self._run(HYST_BILINEAR)
        self.assertLess(res.energy_error, 1.0e-6)
        # The loops absorb energy: more is left in "strain" than the elastic part.
        self.assertGreater(res.energy[-1, 3], 0.2 * res.energy[-1, 0])

    def test_small_motion_equals_the_linear_analysis(self):
        dt = 0.002
        _, ag = _motion(dt, peak=0.02)
        wave = GroundMotion.from_samples(dt, ag)
        for hyst in (0, HYST_SLIP, HYST_BILINEAR, HYST_TAKEDA):
            res = dynamic_model(parse_input(_bar(hyst)), waves={0: wave}, damping=0.03, out_nodes=[2])
            lin = dynamic_model(parse_input(_bar(hyst)), waves={0: wave}, damping=0.03, out_nodes=[2],
                                nonlinear=False)
            self.assertTrue(res.nonlinear)
            self.assertFalse(lin.nonlinear)
            self.assertLess(float(res.spring_ductility[0]), 1.0)
            np.testing.assert_allclose(res.node_hist[2]["disp"], lin.node_hist[2]["disp"],
                                       rtol=1e-7, atol=1e-12)
            np.testing.assert_allclose(res.base_shear, lin.base_shear, rtol=1e-7, atol=1e-6)
            np.testing.assert_allclose(res.elem_max, lin.elem_max, rtol=1e-6, atol=1e-3)
            self.assertEqual(res.events, [])

    def test_events_and_cumulative_deformation(self):
        _, res, _, _ = self._run(HYST_BILINEAR)
        points = [seg for _, i, seg in res.events if i == 0]
        self.assertEqual(points, [1, 2])
        steps = [step for step, _, _ in res.events]
        self.assertEqual(steps, sorted(steps))
        # At least the plastic part of the largest excursion, and it only grows.
        k0 = float(res.spring_k0[0])
        plastic = float(res.spring_max_def[0]) - float(res.spring_max_force[0]) / k0
        self.assertGreater(float(res.spring_cum[0]), plastic)

    def test_tangent_damping_lowers_the_damping_force(self):
        _, res0, _, _ = self._run(HYST_BILINEAR)
        _, res1, _, _ = self._run(HYST_BILINEAR, tangent_damping=True)
        self.assertTrue(res1.tangent_damping)
        # Base shear = spring force + damping force. With the initial stiffness
        # the damping force stays large while the spring yields.
        over0 = float(np.max(np.abs(res0.base_shear[:, 0]))) - float(res0.spring_max_force[0])
        over1 = float(np.max(np.abs(res1.base_shear[:, 0]))) - float(res1.spring_max_force[0])
        self.assertLess(over1, over0)
        self.assertLess(res1.energy[-1, 2], res0.energy[-1, 2])


# ---------------------------------------------------------------- frames

def _portal_dynamic(hyst=2, extra=()):
    """The portal of the pushover tests (hinges of 100 kNm at the column ends)
    with 200 kN on each column top as load case 1: the mass and the static load."""
    lines = [l.replace("SKEL, 1, MP100, 0,", "SKEL, 1, MP100, {0},".format(hyst)) for l in _portal()]
    return lines + [
        "PLOD, 2, 1, 0, 0, -200, 0, 0, 0", "PLOD, 3, 1, 0, 0, -200, 0, 0, 0",
        "LNME, 1, 1, DL", "DLVL, 3.0",
    ] + list(extra)


def _portal_wave(dt=0.005, duration=8.0, peak=6.0):
    t = np.arange(0.0, duration + dt / 2.0, dt)
    ag = peak * np.sin(2.0 * math.pi * 1.5 * t) * np.exp(-0.25 * t) * np.minimum(t / 0.5, 1.0)
    return GroundMotion.from_samples(dt, ag)


class TestFrame(unittest.TestCase):

    def test_hinge_moments_stop_at_the_plastic_moment(self):
        for hyst in (0, HYST_BILINEAR, HYST_TAKEDA):
            mdl = parse_input(_portal_dynamic(hyst))
            res = dynamic_model(mdl, waves={0: _portal_wave()}, damping=0.03,
                                static_load_cases={1: 1.0})
            self.assertTrue(res.nonlinear)
            np.testing.assert_allclose(res.spring_max_force, 100.0e3, rtol=1e-6)
            np.testing.assert_allclose(res.spring_min_force, -100.0e3, rtol=1e-6)
            # Column 1: Myi (index 4) and Myj (10), static + change, stay within Mp.
            for k in (0, 2):
                for col in (4, 10):
                    total_max = res.elem_static[k, col] + res.elem_max[k, col]
                    total_min = res.elem_static[k, col] + res.elem_min[k, col]
                    self.assertLessEqual(total_max, 100.0e3 * (1 + 1e-6))
                    self.assertGreaterEqual(total_min, -100.0e3 * (1 + 1e-6))
            self.assertEqual(len(res.events), 4)

    def test_storey_shear_is_limited_by_the_mechanism(self):
        mdl = parse_input(_portal_dynamic())
        res = dynamic_model(mdl, waves={0: _portal_wave()}, damping=0.0)
        lin = dynamic_model(parse_input(_portal_dynamic()), waves={0: _portal_wave()}, damping=0.0,
                            nonlinear=False)
        # Without damping the base shear is the restoring force: 4 Mp / h = 133.3 kN.
        self.assertAlmostEqual(float(np.max(np.abs(res.base_shear[:, 0]))), 4 * 100.0e3 / 3.0,
                               delta=0.01 * 133.3e3)
        self.assertGreater(float(np.max(np.abs(lin.base_shear[:, 0]))), 200.0e3)
        np.testing.assert_allclose(res.level_shear[:, 0, 0], res.base_shear[:, 0], rtol=1e-9, atol=1e-6)

    def test_static_loads_are_the_initial_state(self):
        beam = "ELOD, 2, 1, 1, 0.0, 0.0, -30.0, 0.0, 0.0, -30.0"
        mdl = parse_input(_portal_dynamic(extra=[beam]))
        res = dynamic_model(mdl, waves={0: _portal_wave(peak=0.5)}, damping=0.03,
                            static_load_cases={1: 1.0}, mass_load_cases={1: 1.0})
        ref = parse_input(_portal_dynamic(extra=[beam]))
        solve_model(ref)
        static = np.stack([np.asarray(e.forces)[:, 1] for e in ref.elms])
        # The hinges stay elastic under these loads: the state is the static solution.
        np.testing.assert_allclose(res.elem_static, static, rtol=1e-5, atol=1.0)
        self.assertEqual(res.static_load_cases, {1: 1.0})
        self.assertLess(float(np.max(res.spring_ductility)), 1.0)
        # The column base moments under the beam load are part of the spring forces.
        self.assertAlmostEqual(res.spring_static_force[0], static[0, 4] * -1.0
                               if abs(res.spring_static_force[0] + static[0, 4]) < 1.0
                               else static[0, 4], delta=1.0)

    def test_static_moment_uses_up_part_of_the_hinge(self):
        # A beam load that bends the column tops: those hinges yield earlier
        # one way than the other.
        beam = "ELOD, 2, 1, 1, 0.0, 0.0, -30.0, 0.0, 0.0, -30.0"
        res = dynamic_model(parse_input(_portal_dynamic(extra=[beam])), waves={0: _portal_wave()},
                            damping=0.03, static_load_cases={1: 1.0}, mass_load_cases={1: 1.0})
        self.assertGreater(float(np.max(np.abs(res.spring_static_force))), 5.0e3)
        np.testing.assert_allclose(np.max(np.abs(np.stack(
            [res.spring_max_force, res.spring_min_force])), axis=0), 100.0e3, rtol=1e-6)
        # Displacements are the change from the static state: zero at the start.
        self.assertEqual(float(np.max(np.abs(res.snapshot_disps[0]))), 0.0)

    def test_pdelta_makes_the_response_larger(self):
        args = dict(waves={0: _portal_wave()}, damping=0.03, static_load_cases={1: 20.0},
                    mass_load_cases={1: 1.0})
        off = dynamic_model(parse_input(_portal_dynamic()), **args)
        on = dynamic_model(parse_input(_portal_dynamic()), pdelta=True, **args)
        self.assertFalse(off.pdelta)
        self.assertTrue(on.pdelta)
        self.assertGreater(float(np.max(on.max_disp[:, 0])), 1.02 * float(np.max(off.max_disp[:, 0])))

    def test_pdelta_without_springs_matches_the_softened_period(self):
        # No hinges: the P-Delta effect lowers the stiffness; the free vibration
        # after a pulse shows the longer period.
        lines = [l for l in _portal_dynamic() if not l.startswith(("SKEL", "NLEJ"))]
        dt = 0.002
        t = np.arange(0.0, 6.0 + dt / 2, dt)
        ag = np.where(t < 0.1, 1.0, 0.0)
        wave = GroundMotion.from_samples(dt, ag)

        def period(res):
            u = res.node_hist[2]["disp"][:, 0][t > 0.2]
            cross = np.nonzero((u[:-1] < 0.0) & (u[1:] >= 0.0))[0]
            return float(np.mean(np.diff(cross))) * dt

        args = dict(waves={0: wave}, damping=0.0, static_load_cases={1: 20.0},
                    mass_load_cases={1: 1.0}, out_nodes=[2], nonlinear=True)
        off = dynamic_model(parse_input(lines), **args)
        on = dynamic_model(parse_input(lines), pdelta=True, **args)
        self.assertTrue(any("no nonlinear springs" in w for w in off.warnings))
        # Without P-Delta: the natural period of the sway mode in X.
        t0 = min((float(p) for p in off.modal.periods), key=lambda p: abs(p - period(off)))
        self.assertAlmostEqual(period(off), t0, delta=0.005)
        # Sway stiffness k of the frame from that period; the columns carry
        # 2 x 4000 kN over 3 m, which takes N / h away.
        m = float(off.modal.total_mass_kg[0])
        k = m * (2 * math.pi / t0) ** 2
        expected = 2 * math.pi * math.sqrt(m / (k - 2 * 4000.0e3 / 3.0))
        self.assertAlmostEqual(period(on), expected, delta=0.01 * expected)

    def test_wall_shear_follows_the_skeleton(self):
        lines = [l for l in _wall() if not l.startswith("PLAT")]
        lines = [l.replace("SKEL, 1, WALL, 0,", "SKEL, 1, WALL, 1,") for l in lines]
        lines += ["NMAS, 3, 1.0", "NMAS, 4, 1.0", "DOUT, 2, 1"]
        dt = 0.005
        t = np.arange(0.0, 6.0 + dt / 2, dt)
        ag = 5.0 * np.sin(2 * math.pi * 2.0 * t) * np.minimum(t / 1.0, 1.0)
        res = dynamic_model(parse_input(lines), waves={0: GroundMotion.from_samples(dt, ag)},
                            damping=0.05)
        self.assertEqual(len(res.springs), 1)
        # The wall reaches its largest force (6 kN) and comes down the falling branch.
        self.assertAlmostEqual(float(res.spring_max_force[0]), 6.0e3, delta=60.0)
        self.assertGreaterEqual(int(res.spring_segment[0]), 2)
        np.testing.assert_allclose(res.wall_hist[1], res.spring_hist_force[:, 0], rtol=1e-4, atol=1.0)
        self.assertAlmostEqual(float(res.wall_max[0]), float(res.spring_max_force[0]), delta=1.0)

    def test_step_cutting_reaches_the_same_answer(self):
        # Newton turns the corners of these rules in a few iterations, so a step
        # that fails is made here: now and then the spring evaluation gives up.
        # The step is then halved and the analysis goes on.
        import classes.nldynamic as nld

        _StepFailure = nld._StepFailure     # the class the solver itself catches

        wave = _portal_wave()
        base = dynamic_model(parse_input(_portal_dynamic(HYST_TAKEDA)), waves={0: wave}, damping=0.03)
        self.assertEqual(base.cut_steps, 0)
        original = nld.NonlinearDynamicSolve._eval_springs
        calls = {"n": 0}

        def flaky(self_, *args, **kw):
            calls["n"] += 1
            if calls["n"] in (700, 1500, 2600):
                raise _StepFailure("made to fail")
            return original(self_, *args, **kw)

        nld.NonlinearDynamicSolve._eval_springs = flaky
        try:
            cut = dynamic_model(parse_input(_portal_dynamic(HYST_TAKEDA)), waves={0: wave}, damping=0.03)
        finally:
            nld.NonlinearDynamicSolve._eval_springs = original
        self.assertEqual(cut.cut_steps, 3)
        self.assertTrue(any("halved" in w or "cut" in w for w in cut.warnings), cut.warnings)
        self.assertEqual(len(cut.times), len(base.times))
        peak = float(np.max(base.max_disp[:, 0]))
        self.assertAlmostEqual(float(np.max(cut.max_disp[:, 0])), peak, delta=1.0e-3 * peak)
        self.assertLess(cut.energy_error, 1.0e-6)

    def test_matches_the_pushover_capacity(self):
        # A slow ramp of ground acceleration is a static push: the base shear
        # settles at the capacity the pushover analysis gives.
        lines = _portal_dynamic()
        psh = parse_input(lines)
        solve_model(psh)
        push = pushover_model(psh, lateral_load_cases={0: 1.0}, control="disp", target=0.05,
                              steps=50, node=2, direction="x")
        capacity = float(np.max(push.base_shear[:, 0]))
        dt = 0.01
        t = np.arange(0.0, 20.0 + dt / 2, dt)
        ag = -0.02 * t * 9.80665            # up to 0.4 g: more than the frame can resist
        res = dynamic_model(parse_input(lines), waves={0: GroundMotion.from_samples(dt, ag)},
                            damping=0.0)
        yielded = res.times > res.times[max(step for step, _, _ in res.events)]
        # Once the mechanism has formed the restoring force stays at the capacity.
        spring_sum = np.abs(res.spring_hist_force).sum(axis=1)[yielded] / 3.0
        np.testing.assert_allclose(spring_sum, capacity, rtol=1e-3)


class TestRecordsAndOutput(unittest.TestCase):

    def test_dyna_options_round_trip(self):
        lines = _portal_dynamic(extra=["DYNA, 0.005, 4.0, , 1, 1"])
        mdl = parse_input(lines)
        self.assertTrue(mdl.dyna.pdelta)
        self.assertTrue(mdl.dyna.tangent_damping)
        again = parse_input(RegisterInputData(mdl).splitlines())
        self.assertTrue(again.dyna.pdelta)
        self.assertTrue(again.dyna.tangent_damping)
        self.assertEqual(again.skels[1].hyst, 2)
        with self.assertRaises(StbParseError):
            parse_input(_portal_dynamic(extra=["DYNA, 0.005, 4.0, , 2"]))
        with self.assertRaises(StbParseError):
            parse_input(_portal_dynamic(hyst=7))

    def test_record_options_are_used(self):
        mdl = parse_input(_portal_dynamic(extra=["DYNA, , 2.0, , 1, 1", "DSTA, 1, 1.0"]))
        res = dynamic_model(mdl, waves={0: _portal_wave()}, damping=0.03)
        self.assertTrue(res.pdelta)
        self.assertTrue(res.tangent_damping)
        self.assertEqual(res.static_load_cases, {1: 1.0})

    def test_rule_errors_are_reported(self):
        lines = [l.replace("100.0, 0.0", "100.0, 0.1, 120.0, 0.5") for l in _portal_dynamic()]
        with self.assertRaises(StbSolveError) as cm:
            dynamic_model(parse_input(lines), waves={0: _portal_wave()}, damping=0.03)
        self.assertIn("bilinear", str(cm.exception))

    def test_result_text(self):
        mdl = parse_input(_portal_dynamic(extra=["DOUT, 1, 1"]))
        dynamic_model(mdl, waves={0: _portal_wave()}, damping=0.03, static_load_cases={1: 1.0},
                      duration=2.0)
        txt = format_dynamic_results(mdl)
        self.assertIn("TIME HISTORY (NONLINEAR SPRINGS", txt)
        self.assertIn("# P-DELTA: off", txt)
        self.assertIn("K = INITIAL STIFFNESS", txt)
        self.assertIn("STATIC LOAD CASES ON THE STRUCTURE BEFORE THE GROUND MOTION: LC 1 x 1", txt)
        rows = [l for l in txt.splitlines() if l.startswith("SPMX")]
        self.assertEqual(len(rows), 4)
        self.assertEqual([c.strip() for c in rows[0].split(",")][1:4], ["EJNT", "1", "Ryi"])
        self.assertAlmostEqual(float(rows[0].split(",")[4]), 100.0, places=3)
        self.assertEqual(sum(l.startswith("SYLD") for l in txt.splitlines()), 4)
        # Histories of the springs of element 1 (DOUT): two hinges, every step.
        self.assertEqual(sum(l.startswith("THSP") for l in txt.splitlines()), 2 * 401)
        short = format_dynamic_results(mdl, histories=False)
        self.assertNotIn("THSP", short)
        self.assertIn("SPMX", short)

    def test_linear_result_text_is_unchanged(self):
        mdl = parse_input(_portal_dynamic())
        dynamic_model(mdl, waves={0: _portal_wave()}, damping=0.03, duration=1.0, nonlinear=False)
        txt = format_dynamic_results(mdl)
        self.assertIn("TIME HISTORY (LINEAR, NEWMARK BETA = 1/4)", txt)
        self.assertNotIn("SPMX", txt)
        self.assertNotIn("P-DELTA", txt)

    def test_sample_file(self):
        path = os.path.join(_STB_ROOT, "data", "sample_pushover.dat")
        with open(path, encoding="utf-8") as f:
            mdl = parse_input(f.read().splitlines())
        mdl.filepath = path
        res = dynamic_model(mdl, duration=8.0)
        self.assertTrue(res.nonlinear)
        self.assertTrue(res.pdelta)
        self.assertEqual(len(res.springs), 6)
        self.assertGreater(float(np.max(res.spring_ductility)), 1.0)
        self.assertLess(res.energy_error, 1.0e-6)

    def test_gui_view_and_routes(self):
        from stb_gui.dynamic_view import build_dynamic_view, dynamic_defaults

        path = "data/sample_pushover.dat"
        d = dynamic_defaults(path)
        self.assertEqual(d["springs"], 4)
        self.assertTrue(d["pdelta"])
        self.assertFalse(d["tangent_damping"])
        v = build_dynamic_view(path, [("sample_wave.acc", 1.5), ("", 1.0), ("", 1.0)],
                               duration=8.0, damping_type=1, h1=0.02, static_lc="0", pdelta=True)
        self.assertTrue(v["nonlinear"])
        self.assertEqual(len(v["springs"]), 6)
        s = v["springs"][0]
        for key in ("at", "events", "ductility", "fmax", "dmin", "cumulative", "final",
                    "yield_time", "hist", "force_unit"):
            self.assertIn(key, s)
        self.assertEqual(v["spring_hist"]["count"], 6)
        yielded = [s for s in v["springs"] if s["point"] > 0]
        self.assertTrue(yielded)
        for s in yielded:
            frame, point = s["events"][0]
            self.assertGreaterEqual(v["frame_times"][frame], s["yield_time"] - 1e-9)
            self.assertEqual(point, 1)
        lin = build_dynamic_view(path, [("sample_wave.acc", 1.5), ("", 1.0), ("", 1.0)],
                                 duration=2.0, damping_type=1, h1=0.02, linear=True)
        self.assertFalse(lin["nonlinear"])
        self.assertEqual(lin["springs"], [])

        try:
            from fastapi.testclient import TestClient
        except Exception:
            self.skipTest("fastapi test client is not available")
        from stb_gui.server import create_app

        client = TestClient(create_app())
        r = client.get("/api/dynamic", params={"path": path, "wx": "sample_wave.acc", "sx": 1.5,
                                               "duration": 2.0, "h1": 0.02, "pdelta": 1, "kdamp": 1})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["nonlinear"])
        self.assertTrue(r.json()["tangent_damping"])
        r = client.get("/api/dynamic", params={"path": path, "wx": "sample_wave.acc",
                                               "duration": 2.0, "linear": 1})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["nonlinear"])


if __name__ == "__main__":
    unittest.main()
