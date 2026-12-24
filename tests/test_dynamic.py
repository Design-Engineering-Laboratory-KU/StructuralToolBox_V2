import math
import os
import sys
import unittest
import unittest.mock

import numpy as np

_STB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _STB_ROOT not in sys.path:
    sys.path.insert(0, _STB_ROOT)
_TESTS = os.path.dirname(os.path.abspath(__file__))
if _TESTS not in sys.path:
    sys.path.insert(0, _TESTS)

from stb_engine import (
    dynamic_model,
    format_dynamic_results,
    modal_model,
    parse_input,
    solve_model,
)
from stb_engine.errors import StbParseError, StbSolveError
from stb_engine.run import format_results
from test_modal import HEADER, _cantilever, _two_story_column

from classes.dynamic import DAMPING_RAYLEIGH, DampingSpec
from classes.wave import GroundMotion, read_ground_motion

_OUT = os.path.join(_STB_ROOT, "tests", "_tmp_out", "dynamic")


def _exact_sdof(omega, h, dt, ag):
    """Relative displacement and velocity of a damped single mass under a
    ground acceleration that is linear between samples (Nigam and Jennings).
    Independent of the time integration under test, and exact for that input.
    """

    wd = omega * math.sqrt(1.0 - h * h)
    e = math.exp(-h * omega * dt)
    s = math.sin(wd * dt)
    c = math.cos(wd * dt)
    a11 = e * (h * omega / wd * s + c)
    a12 = e * s / wd
    a21 = -omega / math.sqrt(1.0 - h * h) * e * s
    a22 = e * (c - h * omega / wd * s)
    t1 = (2.0 * h * h - 1.0) / (omega ** 2 * dt)
    t2 = 2.0 * h / (omega ** 3 * dt)
    b11 = e * ((t1 + h / omega) * s / wd + (t2 + 1.0 / omega ** 2) * c) - t2
    b12 = -e * (t1 * s / wd + t2 * c) - 1.0 / omega ** 2 + t2
    b21 = (e * ((t1 + h / omega) * (c - h * omega / wd * s)
                - (t2 + 1.0 / omega ** 2) * (wd * s + h * omega * c))
           + 1.0 / (omega ** 2 * dt))
    b22 = -e * (t1 * (c - h * omega / wd * s) - t2 * (wd * s + h * omega * c)) \
        - 1.0 / (omega ** 2 * dt)
    u = np.zeros(len(ag))
    v = np.zeros(len(ag))
    for k in range(len(ag) - 1):
        u[k + 1] = a11 * u[k] + a12 * v[k] + b11 * ag[k] + b12 * ag[k + 1]
        v[k + 1] = a21 * u[k] + a22 * v[k] + b21 * ag[k] + b22 * ag[k + 1]
    return u, v


def _pulse(dt, duration, freq=8.0, peak=1.5):
    t = np.arange(0.0, duration + dt / 2.0, dt)
    return t, peak * np.sin(2.0 * math.pi * freq * t) * np.exp(-t)


def _tip_mass_cantilever():
    """Cantilever along X with 2 t at the tip: one bending mode in Y."""
    return parse_input(_cantilever(extra=["NMAS, 1, 2.0"]))


class TestSingleMass(unittest.TestCase):

    def test_matches_exact_solution(self):
        dt = 0.0005
        t, ag = _pulse(dt, 2.0)
        wave = GroundMotion.from_samples(dt, ag)
        for h in (0.02, 0.05, 0.20):
            mdl = _tip_mass_cantilever()
            res = dynamic_model(mdl, waves={"y": wave}, damping=h, out_nodes=[1])
            omega = float(res.modal.omegas[0])
            u, v = _exact_sdof(omega, h, dt, ag)
            got = res.node_hist[1]
            scale = np.max(np.abs(u))
            self.assertLess(np.max(np.abs(got["disp"][:, 1] - u)) / scale, 2.0e-3)
            self.assertLess(
                np.max(np.abs(got["vel"][:, 1] - v)) / np.max(np.abs(v)), 2.0e-3)
            # Absolute acceleration of a single mass: -(2 h w v + w^2 u)
            acc = -(2.0 * h * omega * v + omega ** 2 * u)
            self.assertLess(
                np.max(np.abs(got["acc"][:, 1] - acc)) / np.max(np.abs(acc)), 2.0e-3)
            self.assertAlmostEqual(res.damping_ratios[0], h, places=12)

    def test_error_falls_with_the_square_of_the_time_step(self):
        errors = []
        for dt in (0.004, 0.002, 0.001):
            # The same smooth input sampled finely, so only the step changes.
            t, ag = _pulse(0.0005, 1.0)
            wave = GroundMotion.from_samples(0.0005, ag)
            mdl = _tip_mass_cantilever()
            res = dynamic_model(mdl, waves={"y": wave}, dt=dt, damping=0.05, out_nodes=[1])
            omega = float(res.modal.omegas[0])
            u, _ = _exact_sdof(omega, 0.05, 0.0005, ag)
            every = int(round(dt / 0.0005))
            errors.append(np.max(np.abs(res.node_hist[1]["disp"][:, 1] - u[::every])))
        self.assertAlmostEqual(errors[0] / errors[1], 4.0, delta=0.6)
        self.assertAlmostEqual(errors[1] / errors[2], 4.0, delta=0.6)

    def test_free_vibration_period_and_decay(self):
        # A short pulse, then free vibration: count the period between
        # upward zero crossings and the decay between peaks.
        dt = 0.0002
        h = 0.05
        t = np.arange(0.0, 1.0 + dt / 2.0, dt)
        ag = np.where(t < 0.01, 5.0 * np.sin(math.pi * t / 0.01), 0.0)
        mdl = _tip_mass_cantilever()
        res = dynamic_model(mdl, waves={"y": GroundMotion.from_samples(dt, ag)},
                            damping=h, out_nodes=[1])
        u = res.node_hist[1]["disp"][:, 1]
        omega = float(res.modal.omegas[0])
        k0 = int(0.05 / dt)
        up = [k for k in range(k0, len(u) - 1) if u[k] < 0.0 <= u[k + 1]]
        cross = [t[k] - u[k] * dt / (u[k + 1] - u[k]) for k in up]
        period = (cross[-1] - cross[0]) / (len(cross) - 1)
        damped = 2.0 * math.pi / (omega * math.sqrt(1.0 - h * h))
        self.assertAlmostEqual(period / damped, 1.0, places=3)
        peaks = [u[k] for k in range(k0, len(u) - 1) if u[k - 1] < u[k] > u[k + 1]]
        decrement = math.log(peaks[0] / peaks[1])
        self.assertAlmostEqual(
            decrement / (2.0 * math.pi * h / math.sqrt(1.0 - h * h)), 1.0, places=2)

    def test_base_shear_and_member_forces(self):
        dt = 0.0005
        t, ag = _pulse(dt, 1.0)
        mdl = _tip_mass_cantilever()
        res = dynamic_model(mdl, waves={"y": GroundMotion.from_samples(dt, ag)},
                            out_nodes=[1], out_elems=[0])
        omega = float(res.modal.omegas[0])
        u = res.node_hist[1]["disp"][:, 1]
        k = 2000.0 * omega ** 2
        # Undamped: the inertia force of the mass is the spring force.
        np.testing.assert_allclose(res.base_shear[:, 1], k * u, rtol=1e-6,
                                   atol=1e-6 * np.max(np.abs(k * u)))
        # The member carries it as shear, and as root moment = shear x length.
        f = res.elem_hist[0]
        np.testing.assert_allclose(np.abs(f[:, 1]), np.abs(k * u), rtol=1e-6,
                                   atol=1e-6 * np.max(np.abs(k * u)))
        np.testing.assert_allclose(np.abs(f[:, 5]), 2.0 * np.abs(k * u), rtol=1e-6,
                                   atol=1e-6 * np.max(np.abs(k * u)))
        np.testing.assert_allclose(res.elem_max[0], np.max(f, axis=0), atol=1e-9)
        np.testing.assert_allclose(res.elem_min[0], np.min(f, axis=0), atol=1e-9)
        self.assertAlmostEqual(res.max_disp[1, 1], np.max(np.abs(u)), places=15)
        # No mass in Z, no motion there.
        self.assertEqual(res.max_disp[1, 2], 0.0)

    def test_member_forces_equal_static_forces_for_the_same_shape(self):
        """End forces of a step = static end forces under the same deflection."""
        dt = 0.001
        t, ag = _pulse(dt, 0.3)
        mdl = _tip_mass_cantilever()
        res = dynamic_model(mdl, waves={"y": GroundMotion.from_samples(dt, ag)},
                            out_nodes=[1], out_elems=[0])
        k = int(np.argmax(np.abs(res.node_hist[1]["disp"][:, 1])))
        u = res.node_hist[1]["disp"][k, 1]
        stiff = 2000.0 * float(res.modal.omegas[0]) ** 2
        static = solve_model(parse_input(_cantilever(extra=[
            "PLOD, 1, 0, 0, {0}, 0, 0, 0, 0".format(stiff * u * 1e-3)])))
        # All 14 values: the end forces and the moments at mid-length.
        ref = np.asarray(static.elms[0].forces)[:, 0]
        self.assertEqual(res.elem_hist[0].shape[1], 14)
        np.testing.assert_allclose(res.elem_hist[0][k], ref, rtol=1e-6,
                                   atol=1e-6 * np.max(np.abs(ref)))
        self.assertGreater(abs(ref[13]), 0.1 * abs(ref[5]))

    def test_energy_balance(self):
        dt = 0.002
        t, ag = _pulse(dt, 2.0)
        for h in (None, 0.05):
            mdl = _tip_mass_cantilever()
            res = dynamic_model(mdl, waves={"y": GroundMotion.from_samples(dt, ag)}, damping=h)
            self.assertLess(res.energy_error, 1.0e-9)
            self.assertGreater(np.max(res.energy[:, 0]), 0.0)
            if h is None:
                self.assertEqual(np.max(np.abs(res.energy[:, 2])), 0.0)
                self.assertTrue(any("undamped" in w for w in res.warnings))
            else:
                # Damping only ever takes energy out.
                self.assertTrue(np.all(np.diff(res.energy[:, 2]) >= -1e-12))

    def test_record_that_starts_off_zero(self):
        dt = 0.001
        t = np.arange(0.0, 1.0 + dt / 2.0, dt)
        ag = 2.0 * np.cos(2.0 * math.pi * 5.0 * t)   # 2 m/s2 at t = 0
        mdl = _tip_mass_cantilever()
        res = dynamic_model(mdl, waves={"y": GroundMotion.from_samples(dt, ag)},
                            damping=0.05, out_nodes=[1])
        self.assertLess(res.energy_error, 1.0e-9)
        self.assertTrue(np.all(np.isfinite(res.node_hist[1]["disp"])))


class TestTwoMasses(unittest.TestCase):

    def test_matches_mode_superposition(self):
        """Direct integration = sum of the two modes solved one by one."""
        dt = 0.001
        h = 0.03
        t, ag = _pulse(dt, 2.0, freq=4.0)
        wave = GroundMotion.from_samples(dt, ag)
        mdl = parse_input(_two_story_column())
        res = dynamic_model(mdl, waves={"x": wave}, damping=h, out_nodes=[1, 2])

        # The modes that move in X, from the eigenvalue analysis.
        modal = modal_model(parse_input(_two_story_column()), num_modes=4)
        w1 = float(modal.omegas[0])
        u1 = np.zeros(len(t))
        u2 = np.zeros(len(t))
        shear = np.zeros(len(t))
        used = 0
        for i in range(modal.num_modes):
            beta = float(modal.participation[i, 0])
            if abs(beta) < 1e-6:
                continue
            used += 1
            w = float(modal.omegas[i])
            # Stiffness-proportional damping: h grows with the frequency.
            q, qv = _exact_sdof(w, h * w / w1, dt, ag)
            p1 = modal.node_shape(i, 1)[0]
            p2 = modal.node_shape(i, 2)[0]
            u1 += beta * p1 * q
            u2 += beta * p2 * q
            acc = -(2.0 * (h * w / w1) * w * qv + w * w * q)
            shear += -beta * (3000.0 * p1 + 2000.0 * p2) * acc
        self.assertEqual(used, 2)
        scale = np.max(np.abs(u2))
        self.assertLess(np.max(np.abs(res.node_hist[1]["disp"][:, 0] - u1)) / scale, 5e-3)
        self.assertLess(np.max(np.abs(res.node_hist[2]["disp"][:, 0] - u2)) / scale, 5e-3)
        self.assertLess(
            np.max(np.abs(res.base_shear[:, 0] - shear)) / np.max(np.abs(shear)), 1e-2)
        self.assertLess(res.energy_error, 1.0e-9)

    def test_rayleigh_damping_ratios(self):
        dt = 0.002
        t, ag = _pulse(dt, 0.5)
        wave = GroundMotion.from_samples(dt, ag)
        mdl = parse_input(_two_story_column())
        spec = DampingSpec(DAMPING_RAYLEIGH, 0.02, 0.05, 1, 3)
        res = dynamic_model(mdl, waves={"x": wave}, damping=spec)
        self.assertAlmostEqual(res.damping_ratios[0], 0.02, places=12)
        self.assertAlmostEqual(res.damping_ratios[2], 0.05, places=12)
        self.assertGreater(res.damping_alpha_m, 0.0)
        self.assertGreater(res.damping_alpha_k, 0.0)

        # Reference periods instead of modes.
        t1 = float(res.modal.periods[0])
        spec = DampingSpec(DAMPING_RAYLEIGH, 0.03, 0.03, _t1=t1, _t2=t1 / 5.0)
        res = dynamic_model(parse_input(_two_story_column()), waves={"x": wave}, damping=spec)
        self.assertAlmostEqual(res.damping_ratios[0], 0.03, places=12)

        # Two references at the same frequency leave nothing to fit.
        with self.assertRaises(StbSolveError):
            dynamic_model(parse_input(_two_story_column()), waves={"x": wave},
                          damping=DampingSpec(DAMPING_RAYLEIGH, 0.02, 0.02, _t1=0.5, _t2=0.5))
        with self.assertRaises(ValueError):
            DampingSpec(DAMPING_RAYLEIGH, 0.02, 0.02, 2, 2)
        with self.assertRaises(ValueError):
            DampingSpec(3, 0.02)

    def test_two_directions_at_once_superpose(self):
        dt = 0.002
        t, ag = _pulse(dt, 1.0, freq=4.0)
        wx = GroundMotion.from_samples(dt, ag)
        wy = GroundMotion.from_samples(dt, 0.5 * ag[::-1].copy())

        def run(waves):
            return dynamic_model(parse_input(_two_story_column()), waves=waves,
                                 damping=0.05, out_nodes=[2])

        both = run({"x": wx, "y": wy}).node_hist[2]["disp"]
        only_x = run({"x": wx}).node_hist[2]["disp"]
        only_y = run({"y": wy}).node_hist[2]["disp"]
        np.testing.assert_allclose(both, only_x + only_y, atol=1e-12)
        # The scale factor is the same as scaling the record.
        scaled = run({"x": (wx, 2.0)}).node_hist[2]["disp"]
        np.testing.assert_allclose(scaled, 2.0 * only_x, atol=1e-12)

    def test_level_response(self):
        dt = 0.002
        t, ag = _pulse(dt, 1.0, freq=4.0)
        wave = GroundMotion.from_samples(dt, ag)
        res = dynamic_model(parse_input(_two_story_column()), waves={"x": wave},
                            damping=0.05, out_nodes=[1, 2], levels=[6.0, 3.0])
        np.testing.assert_allclose(res.level_z, [3.0, 6.0])
        np.testing.assert_allclose(res.level_mass[:, 0], [3000.0, 2000.0])
        u1 = res.node_hist[1]["disp"][:, 0]
        u2 = res.node_hist[2]["disp"][:, 0]
        a1 = res.node_hist[1]["acc"][:, 0]
        a2 = res.node_hist[2]["acc"][:, 0]
        # One node per level: its displacement is the level's.
        np.testing.assert_allclose(res.level_disp[:, 0, 0], u1, atol=1e-15)
        np.testing.assert_allclose(res.level_disp[:, 1, 0], u2, atol=1e-15)
        # Shear below the top level is its own inertia force; below the first
        # level it is the base shear.
        np.testing.assert_allclose(res.level_shear[:, 1, 0], -2000.0 * a2, atol=1e-9)
        np.testing.assert_allclose(res.level_shear[:, 0, 0], -3000.0 * a1 - 2000.0 * a2, atol=1e-9)
        np.testing.assert_allclose(res.level_shear[:, 0, :], res.base_shear, atol=1e-9)
        drift = res.level_drift()
        np.testing.assert_allclose(drift[:, 0, 0], u1 / 3.0, atol=1e-15)
        np.testing.assert_allclose(drift[:, 1, 0], (u2 - u1) / 3.0, atol=1e-15)
        self.assertEqual(res.level_base_z, 0.0)

        mdl = parse_input(_two_story_column(extra=["DLVL, 3.0, 6.0"]))
        self.assertEqual(mdl.dyna.levels, [3.0, 6.0])
        res = dynamic_model(mdl, waves={"x": wave}, damping=0.05)
        rows = [l for l in format_dynamic_results(mdl, histories=False).splitlines()
                if l.startswith("LVMX")]
        self.assertEqual(len(rows), 2)
        top = rows[1].split(",")
        self.assertAlmostEqual(float(top[4]) / (np.max(np.abs(res.level_shear[:, 1, 0])) * 1e-3),
                               1.0, places=4)
        # No levels asked for, no project file: no level response.
        res = dynamic_model(parse_input(_two_story_column()), waves={"x": wave}, damping=0.05)
        self.assertIsNone(res.level_z)

        with self.assertRaises(StbSolveError):      # at the supports
            dynamic_model(parse_input(_two_story_column()), waves={"x": wave}, levels=[0.0, 3.0])
        with self.assertRaises(StbSolveError):      # nothing up there
            dynamic_model(parse_input(_two_story_column()), waves={"x": wave}, levels=[3.0, 9.0])

    def test_levels_from_the_project_file(self):
        path = os.path.join(_STB_ROOT, "data", "UK_240416.dat")
        with open(path, encoding="utf-8") as fh:
            mdl = parse_input(fh.read().splitlines())
        mdl.filepath = path
        wave = read_ground_motion(os.path.join(_STB_ROOT, "data", "sample_wave.acc"))
        res = dynamic_model(mdl, waves={"x": wave}, damping=0.05, duration=2.0)
        # The tops of the storeys in UK_240416.project.json.
        np.testing.assert_allclose(res.level_z[:3], [3.04, 6.04, 8.62], atol=1e-6)
        # Storey shear falls with height, and never exceeds the base shear
        # at the same instant by more than the mass below the first level.
        peak = np.max(np.abs(res.level_shear[:, :, 0]), axis=0)
        self.assertTrue(np.all(np.diff(peak) < 0.0))
        self.assertLessEqual(peak[0], 1.05 * np.max(np.abs(res.base_shear[:, 0])))

    def test_vertical_motion_puts_mass_on_z(self):
        dt = 0.0005
        t, ag = _pulse(dt, 0.2, freq=30.0)
        res = dynamic_model(parse_input(_two_story_column()),
                            waves={"z": GroundMotion.from_samples(dt, ag)}, damping=0.05)
        self.assertEqual(res.directions, (0, 1, 2))
        self.assertGreater(res.max_disp[2, 2], 0.0)


class TestBuildingModels(unittest.TestCase):

    def _run(self, name, **kw):
        path = os.path.join(_STB_ROOT, "data", name)
        with open(path, encoding="utf-8") as fh:
            mdl = parse_input(fh.read().splitlines())
        wave = read_ground_motion(os.path.join(_STB_ROOT, "data", "sample_wave.acc"))
        res = dynamic_model(mdl, waves={"x": wave, "y": (wave, 0.5)}, damping=0.05,
                            duration=6.0, **kw)
        return mdl, res

    def test_rigid_diaphragm_model(self):
        mdl, res = self._run("UK_240416_floors_1to3_rigid_diaphragm.dat")
        self.assertLess(res.energy_error, 1.0e-8)
        self.assertEqual(res.num_steps, 600)
        self.assertEqual(res.snapshot_disps.shape, (301, len(mdl.nds), 6))
        # Supports do not move.
        for c in mdl.cons:
            for d in range(3):
                if c.csts[d]:
                    self.assertEqual(res.max_disp[c.nd.cid, d], 0.0)
        # Nodes of a rigid floor move together in plan: the same largest X
        # displacement up to the floor's rotation.
        self.assertGreater(np.max(res.max_disp[:, 0]), 1.0e-4)
        self.assertTrue(np.all(np.isfinite(res.elem_max)))
        self.assertTrue(np.all(res.elem_max >= res.elem_min))

    def test_base_shear_is_the_sum_of_inertia_forces(self):
        path = os.path.join(_STB_ROOT, "data", "UK_240416_floors_1to3_rigid_diaphragm.dat")
        with open(path, encoding="utf-8") as fh:
            mdl = parse_input(fh.read().splitlines())
        ids = [n.id for n in mdl.nds]
        wave = read_ground_motion(os.path.join(_STB_ROOT, "data", "sample_wave.acc"))
        res = dynamic_model(mdl, waves={"x": wave}, damping=0.05, duration=4.0, out_nodes=ids)

        # Rebuilt from the recorded absolute accelerations of every node, which
        # went through the rigid-floor expansion.
        fixed = {(c.nd.id, d) for c in mdl.cons for d in range(3) if c.csts[d]}
        shear = np.zeros(res.num_steps + 1)
        for n in mdl.nds:
            if (n.id, 0) in fixed:
                continue
            shear -= res.modal.node_mass_kg[n.cid] * res.node_hist[n.id]["acc"][:, 0]
        np.testing.assert_allclose(res.base_shear[:, 0], shear, rtol=1e-9,
                                   atol=1e-9 * np.max(np.abs(shear)))
        weight = float(res.modal.total_mass_kg[0]) * 9.80665
        cb = np.max(np.abs(shear)) / weight
        self.assertGreater(cb, 0.01)
        self.assertLess(cb, 5.0)
        # No ground motion in Y, but the floors can twist: Y stays small.
        self.assertLess(np.max(np.abs(res.base_shear[:, 1])), 0.5 * np.max(np.abs(shear)))


class TestRecordsAndFiles(unittest.TestCase):

    def setUp(self):
        os.makedirs(_OUT, exist_ok=True)

    def _write(self, name, text):
        path = os.path.join(_OUT, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def test_acc_file_formats(self):
        path = self._write("a.acc", "# comment\nNAME = Test wave\nDT = 0.02\nUNIT = gal\n"
                                    "0 100 -50\n25, 0  # tail comment\n")
        gm = read_ground_motion(path)
        self.assertEqual(gm.name, "Test wave")
        np.testing.assert_allclose(gm.acc, [0.0, 1.0, -0.5, 0.25, 0.0])
        np.testing.assert_allclose(gm.times, [0.0, 0.02, 0.04, 0.06, 0.08])
        self.assertAlmostEqual(gm.dt, 0.02)
        self.assertAlmostEqual(gm.peak, 1.0)
        # Linear between samples, zero after the end.
        np.testing.assert_allclose(gm.sample([0.01, 0.03, 1.0]), [0.5, 0.25, 0.0])

        path = self._write("b.acc", "UNIT = g\n0.0 0.0\n0.1 0.5\n0.3 -0.5\n")
        gm = read_ground_motion(path)
        np.testing.assert_allclose(gm.acc, [0.0, 0.5 * 9.80665, -0.5 * 9.80665])
        self.assertAlmostEqual(gm.dt, 0.1)
        self.assertEqual(gm.name, "b")

        path = self._write("c.acc", "DT = 0.01\nUNIT = m/s2\n1 2 3\n")
        np.testing.assert_allclose(read_ground_motion(path).acc, [1.0, 2.0, 3.0])

    def test_acc_file_errors(self):
        cases = {
            "unit.acc": "DT = 0.01\nUNIT = kine\n1 2 3\n",
            "text.acc": "DT = 0.01\n1 2 x\n",
            "key.acc": "STEP = 0.01\n1 2 3\n",
            "pairs.acc": "0.0 1.0\n0.1 2.0 3.0\n",
            "order.acc": "0.0 1.0\n0.2 2.0\n0.1 3.0\n",
            "short.acc": "DT = 0.01\n1\n",
            "dt.acc": "DT = 0\n1 2 3\n",
        }
        for name, text in cases.items():
            with self.assertRaises(ValueError, msg=name):
                read_ground_motion(self._write(name, text))
        with self.assertRaises(ValueError):
            read_ground_motion(os.path.join(_OUT, "missing.acc"))

    def test_records_are_read_and_echoed(self):
        lines = _two_story_column(extra=[
            "DYNA, 0.005, 1.5, 0.05",
            "DAMP, 2, 0.02, 0.03, 1, 3",
            "WAVE, 0, wave_x.acc, 1.5",
            "WAVE, Y, sub/wave_y.acc",
            "DOUT, 0, 1, 2",
            "DOUT, 1, 0",
        ])
        mdl = parse_input(lines)
        d = mdl.dyna
        self.assertEqual((d.dt, d.duration, d.snapshot_dt), (0.005, 1.5, 0.05))
        self.assertEqual((d.damping.type, d.damping.h1, d.damping.h2), (2, 0.02, 0.03))
        self.assertEqual((d.damping.mode1, d.damping.mode2), (1, 3))
        self.assertEqual(d.waves, [(0, "wave_x.acc", 1.5), (1, "sub/wave_y.acc", 1.0)])
        self.assertEqual((d.out_nodes, d.out_elems), ([1, 2], [0]))

        # The input echo reads back to the same settings.
        from classes.io import RegisterInputData
        d2 = parse_input(RegisterInputData(mdl).splitlines()).dyna
        self.assertEqual((d2.dt, d2.duration, d2.snapshot_dt), (0.005, 1.5, 0.05))
        self.assertEqual(d2.waves, d.waves)
        self.assertEqual((d2.damping.type, d2.damping.h1, d2.damping.h2,
                          d2.damping.mode1, d2.damping.mode2), (2, 0.02, 0.03, 1, 3))
        self.assertEqual((d2.out_nodes, d2.out_elems), ([1, 2], [0]))

        # A model without these records has none, and its echo is unchanged.
        self.assertIsNone(parse_input(_two_story_column()).dyna)
        plain = RegisterInputData(parse_input(_two_story_column()))
        for tag in ("DYNA", "DAMP", "WAVE", "DOUT"):
            self.assertNotIn(tag, plain)

    def test_record_errors(self):
        for bad in ("DYNA, -0.01", "DAMP, 5, 0.02", "DAMP, 1, -0.1", "WAVE, 3, a.acc",
                    "WAVE, 0", "DOUT, 3, 1", "DSTA, x"):
            with self.assertRaises(StbParseError, msg=bad):
                parse_input(_two_story_column(extra=[bad]))
        with self.assertRaises(StbParseError):
            parse_input(_two_story_column(extra=["WAVE, 0, a.acc", "WAVE, X, b.acc"]))
        with self.assertRaises(StbParseError):
            parse_input(_two_story_column(extra=["DSTA, 0", "DSTA, 0, 0.5"]))

    def test_analysis_from_records_and_result_text(self):
        dt = 0.002
        t, ag = _pulse(dt, 1.0, freq=4.0)
        self._write("rec_x.acc", "NAME = pulse\nDT = {0}\nUNIT = m/s2\n".format(dt)
                    + "\n".join("{0:.9e}".format(v) for v in ag) + "\n")
        dat = self._write("rec.dat", "\n".join(_two_story_column(extra=[
            "DYNA, , 0.8",
            "DAMP, 1, 0.05",
            "WAVE, 0, rec_x.acc, 2.0",
            "DOUT, 0, 2",
            "DOUT, 1, 0",
        ])) + "\n")
        with open(dat, encoding="utf-8") as fh:
            mdl = parse_input(fh.read().splitlines())
        mdl.filepath = dat
        res = dynamic_model(mdl)
        self.assertEqual(res.num_steps, 400)
        self.assertAlmostEqual(res.dt, dt)
        self.assertEqual(res.wave_scales[0], 2.0)
        self.assertAlmostEqual(np.max(np.abs(res.ground_acc[:, 0])),
                               2.0 * np.max(np.abs(ag[:401])))
        self.assertEqual(sorted(res.node_hist), [2])
        self.assertEqual(sorted(res.elem_hist), [0])

        # The same run with everything passed as arguments.
        wave = GroundMotion.from_samples(dt, ag)
        ref = dynamic_model(parse_input(_two_story_column()), waves={"x": (wave, 2.0)},
                            duration=0.8, damping=0.05, out_nodes=[2])
        np.testing.assert_allclose(res.node_hist[2]["disp"], ref.node_hist[2]["disp"],
                                   rtol=1e-6, atol=1e-12)

        txt = format_dynamic_results(mdl)
        rows = [l for l in txt.splitlines() if l and not l.startswith("#")]
        tags = {}
        for l in rows:
            tags[l.split(",")[0]] = tags.get(l.split(",")[0], 0) + 1
        self.assertEqual(tags["THBS"], 401)
        self.assertEqual(tags["THND"], 401)
        self.assertEqual(tags["THEL"], 401)
        self.assertEqual(tags["THEN"], 401)
        self.assertEqual(tags["NMAX"], 3)
        self.assertEqual(tags["EMAX"], 2)
        self.assertEqual(tags["EMIN"], 2)
        self.assertEqual(tags["BSMX"], 2)
        nmax = [l for l in rows if l.startswith("NMAX")][-1].split(",")
        self.assertEqual(int(nmax[1]), 2)
        self.assertAlmostEqual(float(nmax[2]) / res.max_disp[2, 0], 1.0, places=4)
        short = format_dynamic_results(mdl, histories=False)
        self.assertNotIn("THBS", short)
        self.assertIn("NMAX", short)

    def test_errors(self):
        dt = 0.002
        t, ag = _pulse(dt, 0.2)
        wave = GroundMotion.from_samples(dt, ag)
        with self.assertRaises(StbSolveError):      # no ground motion
            dynamic_model(parse_input(_two_story_column()))
        with self.assertRaises(StbSolveError):      # no mass
            dynamic_model(parse_input(_cantilever()), waves={"x": wave})
        with self.assertRaises(StbSolveError):      # unknown output node
            dynamic_model(parse_input(_two_story_column()), waves={"x": wave}, out_nodes=[99])
        with self.assertRaises(StbSolveError):      # missing file
            dynamic_model(parse_input(_two_story_column()), waves={"x": "nope.acc"})
        with self.assertRaises(StbSolveError):      # damping mode that does not exist
            dynamic_model(parse_input(_two_story_column()), waves={"x": wave},
                          damping=DampingSpec(1, 0.05, _mode1=9))
        # A coarse step is reported, not refused.
        res = dynamic_model(parse_input(_two_story_column()), waves={"x": wave}, dt=0.05,
                            duration=0.2, damping=0.05)
        self.assertTrue(any("1/20 of the first period" in w for w in res.warnings))
        self.assertTrue(any("sampling interval" in w for w in res.warnings))

    def test_static_and_modal_results_are_left_alone(self):
        dt = 0.002
        t, ag = _pulse(dt, 0.2)
        lines = _two_story_column(extra=["PLOD, 2, 0, 1, 0, 0, 0, 0, 0"])
        mdl = solve_model(parse_input(lines))
        before = format_results(mdl)
        dynamic_model(mdl, waves={"x": GroundMotion.from_samples(dt, ag)}, damping=0.05)
        self.assertIsNone(mdl.modal)
        after = format_results(mdl)
        strip = lambda s: [l for l in s.splitlines() if "DATE" not in l]
        self.assertEqual(strip(before), strip(after))

    def test_gui_view(self):
        import base64

        from stb_gui.dynamic_view import (
            build_dynamic_view, dynamic_defaults, last_result_forces, last_result_text,
            parse_static_load_cases,
        )

        d = dynamic_defaults("data/UK_240416.dat")
        self.assertFalse(d["from_file"])
        self.assertEqual([w["file"] for w in d["waves"]], ["", "", ""])
        self.assertEqual(d["damping"]["type"], 1)

        data = build_dynamic_view(
            "data/UK_240416_floors_1to3_rigid_diaphragm.dat",
            [("sample_wave.acc", 1.0), ("", 1.0), ("", 1.0)], duration=3.0, h1=0.05)
        self.assertEqual(data["steps"], 300)
        self.assertEqual(len(data["times"]), 301)
        self.assertEqual(sorted(data["ground_acc"]), ["X"])
        self.assertEqual(sorted(data["base_shear_kn"]), ["X", "Y"])
        frames = np.frombuffer(base64.b64decode(data["frames_b64"]), dtype="<f4")
        self.assertEqual(len(frames), len(data["frame_times"]) * len(data["nodes"]) * 3)
        self.assertAlmostEqual(float(np.max(np.abs(frames))), data["max_disp_m"], places=6)
        self.assertEqual(len(data["elements"][0]), 3)
        self.assertIn("THBS", last_result_text(data["key"]))
        self.assertIsNone(last_result_text("other"))

        # Member forces for the diagrams: envelope, no static part asked for.
        ne = len(data["elements"])
        forces = data["forces"]
        env = np.frombuffer(base64.b64decode(forces["envelope_b64"]), dtype="<f4").reshape(ne, 14, 2)
        self.assertTrue(np.all(env[:, :, 0] >= env[:, :, 1]))
        self.assertIsNone(forces["static_b64"])
        self.assertEqual(forces["static_load_cases"], [])
        self.assertTrue(forces["frames"])
        self.assertEqual(forces["components"]["My"], [4, 12, 10])
        # Every frame of one component: within the envelope, and zero at the start.
        raw = last_result_forces(data["key"], "My")
        frames = np.frombuffer(raw, dtype="<f4").reshape(len(data["frame_times"]), ne, 2)
        self.assertEqual(float(np.max(np.abs(frames[0]))), 0.0)
        self.assertTrue(np.all(frames[:, :, 0] <= env[None, :, 4, 0] + 1e-3))
        self.assertTrue(np.all(frames[:, :, 1] >= env[None, :, 10, 1] - 1e-3))
        self.assertGreater(float(np.max(np.abs(frames))), 1.0)
        self.assertIsNone(last_result_forces("other", "My"))
        with self.assertRaises(ValueError):
            last_result_forces(data["key"], "Mx")

        # Rated walls of the model, without and with a static part.
        self.assertEqual(len(data["walls"]), 16)
        self.assertTrue(all(w["static_kn"] is None for w in data["walls"]))
        self.assertTrue(all(w["qmax_kn"] >= w["qmin_kn"] for w in data["walls"]))

        self.assertEqual(parse_static_load_cases(""), {})
        self.assertEqual(parse_static_load_cases(" None "), {})
        self.assertEqual(parse_static_load_cases("mass"), "mass")
        self.assertEqual(parse_static_load_cases("0, 1:0.5"), {0: 1.0, 1: 0.5})
        with self.assertRaises(ValueError):
            parse_static_load_cases("dead")
        data = build_dynamic_view(
            "data/UK_240416_floors_1to3_rigid_diaphragm.dat",
            [("sample_wave.acc", 1.0), ("", 1.0), ("", 1.0)], duration=1.0, h1=0.05,
            static_lc="0")
        forces = data["forces"]
        self.assertEqual(forces["static_load_cases"], [{"load_case": 0, "factor": 1.0}])
        static = np.frombuffer(base64.b64decode(forces["static_b64"]), dtype="<f4").reshape(ne, 14)
        # The same forces as the static solve of that load case, element by element.
        from stb_gui.model_session import get_parsed_model
        from stb_gui.model_json import resolve_model_path
        import copy
        solved = solve_model(copy.deepcopy(get_parsed_model(resolve_model_path(
            "data/UK_240416_floors_1to3_rigid_diaphragm.dat"))))
        by_id = {e.id: e for e in solved.elms}
        for k in (0, ne // 2, ne - 1):
            ref = np.asarray(by_id[data["elements"][k][2]].forces)[:, 0] * 1e-3
            np.testing.assert_allclose(static[k], ref, rtol=1e-5, atol=1e-5)
        self.assertTrue(all(w["static_kn"] is not None for w in data["walls"]))
        self.assertIn("ESTA", last_result_text(data["key"]))

        with self.assertRaises(ValueError):     # no wave
            build_dynamic_view("data/UK_240416.dat", [("", 1.0)] * 3)
        with self.assertRaises(ValueError):     # outside the project
            build_dynamic_view("data/UK_240416.dat", [("../../outside.acc", 1.0), ("", 1), ("", 1)])
        with self.assertRaises(ValueError):     # missing
            build_dynamic_view("data/UK_240416.dat", [("none.acc", 1.0), ("", 1), ("", 1)])

    def test_cli(self):
        from stb_cli.main import main

        dt = 0.002
        t, ag = _pulse(dt, 0.5, freq=4.0)
        acc = self._write("cli_x.acc", "DT = {0}\nUNIT = m/s2\n".format(dt)
                          + "\n".join("{0:.9e}".format(v) for v in ag) + "\n")
        dat = self._write("cli.dat", "\n".join(_two_story_column()) + "\n")
        out = os.path.join(_OUT, "cli.dyn")
        self.assertEqual(main(["dynamic", dat, "--wave", "x=" + acc + ":1.5",
                               "--damping", "0.05", "-o", out, "-q"]), 0)
        with open(out, encoding="utf-8") as fh:
            txt = fh.read()
        self.assertIn("SCALE 1.5", txt)
        self.assertIn("STIFFNESS PROPORTIONAL, h = 0.05", txt)
        self.assertEqual(sum(1 for l in txt.splitlines() if l.startswith("THBS")), 251)
        self.assertEqual(main(["dynamic", dat, "--wave", "x=" + acc, "--no-history",
                               "--dt", "0.004", "--duration", "0.2", "-o", out, "-q"]), 0)
        with open(out, encoding="utf-8") as fh:
            txt = fh.read()
        self.assertNotIn("THBS", txt)
        self.assertIn("STEPS: 50", txt)
        self.assertNotIn("ESTA", txt)

        # Static load cases to combine, typed on the command line.
        loaded = self._write("cli_loaded.dat", "\n".join(_two_story_column(extra=[
            "PLOD, 2, 0, 0.0, 0.0, -10.0, 0, 0, 0"])) + "\n")
        self.assertEqual(main(["dynamic", loaded, "--wave", "x=" + acc, "--no-history",
                               "--static-lc", "0:2", "-o", out, "-q"]), 0)
        with open(out, encoding="utf-8") as fh:
            txt = fh.read()
        self.assertIn("STATIC LOAD CASES COMBINED: LC 0 x 2", txt)
        esta = [l for l in txt.splitlines() if l.startswith("ESTA")][0].split(",")
        self.assertAlmostEqual(float(esta[2]), -20.0, places=3)   # axial force, 2 x 10 kN
        with unittest.mock.patch("sys.stderr"):
            self.assertEqual(main(["dynamic", loaded, "--wave", "x=" + acc,
                                   "--static-lc", "all", "-q"]), 1)   # invalid option

        with unittest.mock.patch("sys.stderr"):
            self.assertEqual(main(["dynamic", dat, "-q"]), 2)                       # no wave
            self.assertEqual(main(["dynamic", dat, "--wave", "w=" + acc]), 1)
            self.assertEqual(main(["dynamic", dat, "--wave", "x=" + acc, "--dt", "0"]), 1)
            self.assertEqual(main(["dynamic", dat, "--wave", "x=" + acc, "--damping", "-1"]), 1)
            self.assertEqual(main(["dynamic", dat, "--wave", "x=" + acc, "--mass-lc", "abc"]), 1)
            self.assertEqual(main(["dynamic", os.path.join(_OUT, "none.dat"),
                                   "--wave", "x=" + acc]), 1)
            self.assertEqual(main(["dynamic", dat, "--wave", "x=missing.acc", "-q"]), 2)



def _loaded_cantilever(extra=()):
    """Cantilever with a tip mass and static loads in two load cases."""
    return _cantilever(extra=[
        "NMAS, 1, 2.0",
        "PLOD, 1, 0, 0.0, 0.0, -5.0, 0, 0, 0",
        "ELOD, 0, 0, 0, 0.0, 0.0, -3.0, 0.0, 0.0, -3.0",
        "PLOD, 1, 1, 0.0, 4.0, 0.0, 0, 0, 0",
    ] + list(extra))


class TestStaticCombination(unittest.TestCase):
    """Static member forces reported with, and added to, the envelopes."""

    def _wave(self):
        dt = 0.002
        t, ag = _pulse(dt, 0.4)
        return GroundMotion.from_samples(dt, ag)

    def test_static_part_and_combined_envelope(self):
        factors = {0: 1.0, 1: 0.5}
        mdl = parse_input(_loaded_cantilever())
        res = dynamic_model(mdl, waves={"y": self._wave()}, damping=0.03,
                            static_load_cases=factors)
        static = solve_model(parse_input(_loaded_cantilever()))
        f = np.asarray(static.elms[0].forces)
        ref = 1.0 * f[:, 0] + 0.5 * f[:, 1]
        self.assertEqual(res.static_load_cases, factors)
        np.testing.assert_allclose(res.elem_static[0], ref, rtol=1e-9, atol=1e-6)
        # The member load shows in the static moment at mid-length.
        self.assertNotAlmostEqual(ref[12], 0.5 * (ref[4] + ref[10]), delta=1.0)

        # The response is that of the ground motion alone, with or without it.
        plain = dynamic_model(parse_input(_loaded_cantilever()), waves={"y": self._wave()},
                              damping=0.03)
        self.assertIsNone(plain.elem_static)
        np.testing.assert_allclose(res.elem_max, plain.elem_max, rtol=1e-12, atol=1e-9)
        np.testing.assert_allclose(res.max_disp, plain.max_disp, rtol=1e-12, atol=1e-15)

        rows = {}
        for line in format_dynamic_results(mdl, histories=False).splitlines():
            if line[:4] in ("EMAX", "EMIN", "ESTA", "ECMX", "ECMN"):
                rows[line[:4]] = np.array([float(v) for v in line.split(",")[2:]])
        self.assertEqual(len(rows["EMAX"]), 14)
        np.testing.assert_allclose(rows["ESTA"], ref * 1e-3, atol=6e-5)
        np.testing.assert_allclose(rows["ECMX"], rows["ESTA"] + rows["EMAX"], atol=2e-4)
        np.testing.assert_allclose(rows["ECMN"], rows["ESTA"] + rows["EMIN"], atol=2e-4)
        self.assertIn("STATIC LOAD CASES COMBINED: LC 0 x 1 + LC 1 x 0.5",
                      format_dynamic_results(mdl, histories=False))
        self.assertNotIn("ESTA", format_dynamic_results(plain_model(self._wave()),
                                                        histories=False))

    def test_mass_keyword_record_and_errors(self):
        mdl = parse_input(_loaded_cantilever())
        res = dynamic_model(mdl, waves={"y": self._wave()}, damping=0.03,
                            mass_load_cases={0: 1.0}, static_load_cases="mass")
        self.assertEqual(res.static_load_cases, {0: 1.0})

        # DSTA records are the default, and "none" switches them off.
        lines = _loaded_cantilever(extra=["DSTA, 0", "DSTA, 1, 0.5"])
        mdl = parse_input(lines)
        self.assertEqual(mdl.dyna.static_load_cases, {0: 1.0, 1: 0.5})
        from classes.io import RegisterInputData
        echo = parse_input(RegisterInputData(mdl).splitlines())
        self.assertEqual(echo.dyna.static_load_cases, {0: 1.0, 1: 0.5})
        res = dynamic_model(mdl, waves={"y": self._wave()}, damping=0.03)
        self.assertEqual(res.static_load_cases, {0: 1.0, 1: 0.5})
        res = dynamic_model(parse_input(lines), waves={"y": self._wave()}, damping=0.03,
                            static_load_cases="none")
        self.assertIsNone(res.elem_static)

        with self.assertRaises(StbSolveError):
            dynamic_model(parse_input(_loaded_cantilever()), waves={"y": self._wave()},
                          static_load_cases={7: 1.0})
        with self.assertRaises(StbSolveError):
            dynamic_model(parse_input(_loaded_cantilever()), waves={"y": self._wave()},
                          static_load_cases="everything")


def plain_model(wave):
    mdl = parse_input(_loaded_cantilever())
    dynamic_model(mdl, waves={"y": wave}, damping=0.03)
    return mdl


def _wall_frame(model, extra=()):
    """One bay with a rated wall (WWLL MODEL = model) and masses at the top."""
    panel = ", 1, 9" if model == 3 else ""
    return [
        "MATE, 1, SUGI, 9500, 633, 5.0, 3.0e-06, 20",
        "SECT, 1, C120, 1, 0, 120, 120",
        "NODE, 1, 0, 0, 0",
        "NODE, 2, 1.82, 0, 0",
        "NODE, 3, 1.82, 0, 2.73",
        "NODE, 4, 0, 0, 2.73",
        "ELEM, 1, 1, 4, 1, 0.0",
        "ELEM, 2, 2, 3, 1, 0.0",
        "ELEM, 3, 4, 3, 1, 0.0",
        "CONS, 1, 1, 1, 1, 1, 1, 1",
        "CONS, 2, 1, 1, 1, 1, 1, 1",
        "WWLL, 1, W1, {0}, 2.0, , , 0, 0.0083333333, 1, 2, 3, 4, , 1{1}".format(model, panel),
        "NMAS, 3, 1.0",
        "NMAS, 4, 1.0",
    ] + list(extra)


class TestWallShear(unittest.TestCase):
    """Shear of the rated walls, for each way a wall is modelled."""

    def _static_reference(self, model, loads):
        """Wall shear [N] from the static solve, by the code the checks use."""
        from stb_checks.wood import _wall_shear_for_load_case
        mdl = solve_model(parse_input(_wall_frame(model, extra=loads)))
        warnings = []
        value = _wall_shear_for_load_case(mdl, mdl.wwalls[0], 0, {0: 0}, warnings) * 1e3
        self.assertEqual(warnings, [])
        return mdl, value

    def test_equals_the_static_wall_shear_for_the_same_loads(self):
        dt = 0.001
        t, ag = _pulse(dt, 0.4, freq=5.0)
        wave = GroundMotion.from_samples(dt, ag)
        for model in (0, 1, 3):
            with self.subTest(model=model):
                mdl = parse_input(_wall_frame(model))
                res = dynamic_model(mdl, waves={"x": wave}, out_nodes=[3, 4], out_walls=[1])
                q = res.wall_hist[1]
                k = int(np.argmax(np.abs(q)))
                self.assertGreater(abs(q[k]), 100.0)
                self.assertAlmostEqual(res.wall_max[0], np.max(q), delta=1e-6)
                self.assertAlmostEqual(res.wall_min[0], np.min(q), delta=1e-6)

                # Undamped: the structure carries the inertia forces of that
                # instant, so the static solve under them gives the same state.
                loads = []
                for nid in (3, 4):
                    a = res.node_hist[nid]["acc"][k]
                    loads.append("PLOD, {0}, 0, {1!r}, {2!r}, 0, 0, 0, 0".format(
                        nid, float(-1.0 * a[0]), float(-1.0 * a[1])))  # 1 t x m/s2 = kN
                static, ref = self._static_reference(model, loads)
                for nid in (3, 4):
                    np.testing.assert_allclose(
                        np.asarray(static.nodes_by_id[nid].disps)[0:3, 0],
                        res.node_hist[nid]["disp"][k, 0:3], rtol=1e-6, atol=1e-10)
                # The checks report the brace model without a sign.
                if model == 0:
                    self.assertAlmostEqual(abs(q[k]) / ref, 1.0, places=5)
                else:
                    self.assertAlmostEqual(q[k] / ref, 1.0, places=5)
                # Positive when the top moves from N1 towards N2 (+X here).
                drift = 0.5 * (res.node_hist[3]["disp"][k, 0] + res.node_hist[4]["disp"][k, 0])
                self.assertGreater(q[k] * drift, 0.0)

    def test_wall_carries_most_of_the_base_shear(self):
        dt = 0.001
        t, ag = _pulse(dt, 0.4, freq=5.0)
        mdl = parse_input(_wall_frame(1))
        res = dynamic_model(mdl, waves={"x": GroundMotion.from_samples(dt, ag)}, out_walls=[1])
        k = int(np.argmax(np.abs(res.base_shear[:, 0])))
        share = res.wall_hist[1][k] / res.base_shear[k, 0]
        self.assertGreater(share, 0.5)
        self.assertLess(share, 1.0)

    def test_static_shear_and_result_text(self):
        extra = ["PLOD, 4, 0, 3.0, 0, 0, 0, 0, 0", "DSTA, 0, 2.0", "DOUT, 2, 1"]
        dt = 0.002
        t, ag = _pulse(dt, 0.3, freq=5.0)
        for model in (0, 1, 3):
            with self.subTest(model=model):
                mdl = parse_input(_wall_frame(model, extra=extra))
                self.assertEqual(mdl.dyna.out_walls, [1])
                res = dynamic_model(mdl, waves={"x": GroundMotion.from_samples(dt, ag)},
                                    damping=0.05)
                _, ref = self._static_reference(model, extra[:1])
                self.assertAlmostEqual(res.wall_static[0] / (2.0 * ref), 1.0, places=6)
                self.assertGreater(res.wall_static[0], 0.0)

                txt = format_dynamic_results(mdl)
                rows = {l.split(",")[0]: l for l in txt.splitlines() if l[:1] == "W"}
                wmax = [float(v) for v in rows["WMAX"].split(",")[2:5]]
                self.assertAlmostEqual(wmax[0], res.wall_max[0] * 1e-3, places=3)
                kh = res.wall_stiffness[0] * res.wall_height[0]
                self.assertAlmostEqual(
                    wmax[2] * kh / max(res.wall_max[0], -res.wall_min[0]), 1.0, places=3)
                wcmb = [float(v) for v in rows["WCMB"].split(",")[2:]]
                self.assertAlmostEqual(wcmb[0], res.wall_static[0] * 1e-3, places=3)
                self.assertAlmostEqual(wcmb[1], wcmb[0] + wmax[0], places=3)
                self.assertEqual(txt.count("\nTHWL,"), res.num_steps + 1)

    def test_models_without_walls_and_unknown_walls(self):
        dt = 0.002
        t, ag = _pulse(dt, 0.2)
        wave = GroundMotion.from_samples(dt, ag)
        mdl = _tip_mass_cantilever()
        res = dynamic_model(mdl, waves={"y": wave})
        self.assertEqual(res.wall_ids, [])
        self.assertNotIn("WMAX", format_dynamic_results(mdl))
        with self.assertRaises(StbSolveError):
            dynamic_model(parse_input(_wall_frame(1)), waves={"x": wave}, out_walls=[9])

if __name__ == "__main__":
    unittest.main()
