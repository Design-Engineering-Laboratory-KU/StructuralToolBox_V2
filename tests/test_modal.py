import math
import os
import sys
import unittest
import unittest.mock

import numpy as np

_STB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _STB_ROOT not in sys.path:
    sys.path.insert(0, _STB_ROOT)

from stb_engine import (
    StbSolveError,
    format_modal_results,
    modal_model,
    parse_input,
    solve_model,
)
from stb_engine.run import format_results

E = 205000.0e6      # N/m2
G = 79000.0e6
B = 0.2             # section width  [m] (DIM1)
D = 0.3             # section depth  [m] (DIM2)

HEADER = [
    "MATE, 0, STEEL, 205000, 79000, 78.5, 1.2e-05, 235",
    "SECT, 0, RECT, 0, 0, 200.0, 300.0",
]


def _cantilever(length=2.0, extra=()):
    return HEADER + [
        "NODE, 0, 0.0, 0.0, 0.0",
        "NODE, 1, {0}, 0.0, 0.0".format(length),
        "ELEM, 0, 0, 1, 0, 0.0",
        "CONS, 0, 1, 1, 1, 1, 1, 1",
    ] + list(extra)


def _two_story_column(extra=()):
    """Vertical cantilever column with a mass at each of two levels."""
    return HEADER + [
        "NODE, 0, 0.0, 0.0, 0.0",
        "NODE, 1, 0.0, 0.0, 3.0",
        "NODE, 2, 0.0, 0.0, 6.0",
        "ELEM, 0, 0, 1, 0, 0.0",
        "ELEM, 1, 1, 2, 0, 0.0",
        "CONS, 0, 1, 1, 1, 1, 1, 1",
        "NMAS, 1, 3.0",
        "NMAS, 2, 2.0",
    ] + list(extra)


def _tip_stiffness(mdl, dof):
    """Stiffness of a unit load at the cantilever tip, from the static solve."""
    lines = _cantilever(extra=["PLOD, 1, 0, {0}, {1}, {2}, 0, 0, 0".format(
        *[1.0 if i == dof else 0.0 for i in range(3)])])
    static = solve_model(parse_input(lines))
    return 1.0e3 / float(np.asarray(static.nodes_by_id[1].disps)[dof, 0])


class TestNodalMassRecord(unittest.TestCase):

    def test_nmas_is_parsed_in_tonnes(self):
        mdl = parse_input(_cantilever(extra=["NMAS, 1, 2.5"]))
        self.assertEqual(len(mdl.nmass), 1)
        self.assertEqual(mdl.nmass[0].nid, 1)
        self.assertAlmostEqual(mdl.nmass[0].mass, 2500.0)
        self.assertIs(mdl.nmass[0].nd, mdl.nodes_by_id[1])

    def test_nmas_missing_node_is_an_input_error(self):
        from stb_engine import StbParseError
        with self.assertRaises(StbParseError):
            parse_input(_cantilever(extra=["NMAS, 99, 1.0"]))

    def test_negative_nmas_is_an_input_error(self):
        from stb_engine import StbParseError
        with self.assertRaises(StbParseError):
            parse_input(_cantilever(extra=["NMAS, 1, -1.0"]))

    def test_nmas_does_not_change_the_static_solve(self):
        load = ["PLOD, 1, 0, 0, 0, -5.0, 0, 0, 0"]
        plain = solve_model(parse_input(_cantilever(extra=load)))
        with_mass = solve_model(parse_input(_cantilever(extra=load + ["NMAS, 1, 4.0"])))
        np.testing.assert_allclose(
            np.asarray(with_mass.nodes_by_id[1].disps),
            np.asarray(plain.nodes_by_id[1].disps),
        )

    def test_nmas_is_echoed_only_when_present(self):
        from classes.io import RegisterInputData
        self.assertNotIn("NMAS", RegisterInputData(parse_input(_cantilever())))
        txt = RegisterInputData(parse_input(_cantilever(extra=["NMAS, 1, 2.5"])))
        self.assertIn("NMAS,      1,     2.5000", txt)


class TestCantileverTipMass(unittest.TestCase):

    def setUp(self):
        self.mass = 2000.0
        self.mdl = parse_input(_cantilever(extra=["NMAS, 1, 2.0"]))
        self.res = modal_model(self.mdl, mass_load_cases=None, vertical=True)

    def test_three_modes_for_three_mass_dof(self):
        self.assertEqual(self.res.num_modes, 3)
        self.assertTrue(any("Only 3 mode" in w for w in self.res.warnings))

    def test_frequencies_match_the_static_tip_stiffness(self):
        # omega^2 = k / m with k from the static solve of the same model, so
        # shear deformation is on both sides. Modes: weak axis (Y), strong
        # axis (Z), axial (X).
        expected = sorted(
            math.sqrt(_tip_stiffness(self.mdl, dof) / self.mass) for dof in range(3)
        )
        np.testing.assert_allclose(self.res.omegas, expected, rtol=1.0e-9)

    def test_first_mode_is_close_to_bernoulli(self):
        iz = D * B ** 3 / 12.0
        omega = math.sqrt(3.0 * E * iz / 2.0 ** 3 / self.mass)
        self.assertAlmostEqual(self.res.omegas[0] / omega, 1.0, delta=0.01)

    def test_axial_mode_is_exact(self):
        omega = math.sqrt(E * B * D / 2.0 / self.mass)
        self.assertAlmostEqual(self.res.omegas[2] / omega, 1.0, places=9)

    def test_period_frequency_relation(self):
        np.testing.assert_allclose(self.res.periods * self.res.frequencies, 1.0)
        np.testing.assert_allclose(self.res.omegas, 2.0 * math.pi * self.res.frequencies)

    def test_shapes_are_scaled_to_unit_translation(self):
        tip = self.res.node_shape(0, 1)
        self.assertAlmostEqual(tip[1], 1.0)
        np.testing.assert_allclose(self.res.node_shape(0, 0), 0.0, atol=1.0e-12)
        for i in range(3):
            self.assertAlmostEqual(np.max(np.abs(self.res.shapes[i, :, 0:3])), 1.0)

    def test_each_mode_takes_all_mass_of_its_direction(self):
        np.testing.assert_allclose(
            self.res.effective_mass_ratio,
            [[0.0, 1.0, 0.0], [0.0, 0.0, 1.0], [1.0, 0.0, 0.0]],
            atol=1.0e-9,
        )
        np.testing.assert_allclose(self.res.total_mass_kg, self.mass)

    def test_horizontal_only_by_default(self):
        res = modal_model(parse_input(_cantilever(extra=["NMAS, 1, 2.0"])), mass_load_cases=None)
        self.assertEqual(res.directions, (0, 1))
        self.assertEqual(res.num_modes, 2)


class TestTwoMassColumn(unittest.TestCase):
    """Two masses on a column, checked against an independent 2x2 solution."""

    def _flexibility(self):
        cols = []
        for nid in (1, 2):
            static = solve_model(parse_input(_two_story_column(
                extra=["PLOD, {0}, 0, 1.0, 0, 0, 0, 0, 0".format(nid)]
            )))
            cols.append([
                float(np.asarray(static.nodes_by_id[1].disps)[0, 0]) / 1.0e3,
                float(np.asarray(static.nodes_by_id[2].disps)[0, 0]) / 1.0e3,
            ])
        return np.array(cols).T

    def test_x_modes_match_flexibility_solution(self):
        res = modal_model(parse_input(_two_story_column()), mass_load_cases=None)
        masses = np.array([3000.0, 2000.0])
        root = np.sqrt(masses)
        # mu = 1 / omega^2 are the eigenvalues of M^1/2 F M^1/2.
        mu, vec = np.linalg.eigh(root[:, None] * self._flexibility() * root[None, :])
        omega = np.sort(1.0 / np.sqrt(mu))
        x_modes = [i for i in range(res.num_modes) if res.effective_mass_ratio[i, 0] > 1.0e-6]
        self.assertEqual(len(x_modes), 2)
        np.testing.assert_allclose(res.omegas[x_modes], omega, rtol=1.0e-8)

        # First-mode shape and participation factor.
        phi = vec[:, np.argmax(mu)] / root
        phi = phi / phi[np.argmax(np.abs(phi))]
        beta = float(phi @ masses) / float(phi @ (masses * phi))
        first = x_modes[0]
        shape = [res.node_shape(first, 1)[0], res.node_shape(first, 2)[0]]
        np.testing.assert_allclose(shape, phi, rtol=1.0e-8)
        self.assertAlmostEqual(res.participation[first, 0], beta, places=8)

    def test_effective_mass_sums_to_one(self):
        res = modal_model(parse_input(_two_story_column()), mass_load_cases=None)
        np.testing.assert_allclose(res.cumulative_mass_ratio()[-1, 0:2], 1.0, rtol=1.0e-9)

    def test_modes_are_sorted_by_period(self):
        res = modal_model(parse_input(_two_story_column()), mass_load_cases=None)
        self.assertTrue(np.all(np.diff(res.periods) <= 0.0))

    def test_number_of_modes_is_limited(self):
        res = modal_model(parse_input(_two_story_column()), num_modes=2, mass_load_cases=None)
        self.assertEqual(res.num_modes, 2)
        self.assertEqual(res.warnings, [])

    def test_iterative_solver_matches_dense(self):
        dense = modal_model(parse_input(_two_story_column()), num_modes=2, mass_load_cases=None)
        with unittest.mock.patch("classes.modal.DENSE_EIGEN_MAX_DOF", 0):
            sparse = modal_model(parse_input(_two_story_column()), num_modes=2, mass_load_cases=None)
        np.testing.assert_allclose(sparse.omegas, dense.omegas, rtol=1.0e-7)
        np.testing.assert_allclose(
            sparse.effective_mass_ratio, dense.effective_mass_ratio, atol=1.0e-6
        )


class TestMassFromLoadCases(unittest.TestCase):

    def test_dead_load_becomes_mass(self):
        lines = _cantilever(extra=["LNME, 0, 1", "PLOD, 1, 0, 0, 0, -19.6133, 0, 0, 0"])
        by_load = modal_model(parse_input(lines))
        by_mass = modal_model(parse_input(_cantilever(extra=["NMAS, 1, 2.0"])), mass_load_cases=None)
        self.assertEqual(by_load.mass_load_cases, {0: 1.0})
        np.testing.assert_allclose(by_load.node_mass_kg, [0.0, 2000.0], rtol=1.0e-9)
        np.testing.assert_allclose(by_load.omegas, by_mass.omegas, rtol=1.0e-9)

    def test_load_mass_and_nmas_add_up(self):
        lines = _cantilever(extra=[
            "LNME, 0, 1", "PLOD, 1, 0, 0, 0, -19.6133, 0, 0, 0", "NMAS, 1, 1.0",
        ])
        res = modal_model(parse_input(lines))
        np.testing.assert_allclose(res.node_mass_kg, [0.0, 3000.0], rtol=1.0e-9)

    def test_explicit_factor(self):
        lines = _cantilever(extra=["PLOD, 1, 5, 0, 0, -19.6133, 0, 0, 0"])
        res = modal_model(parse_input(lines), mass_load_cases={5: 0.5})
        np.testing.assert_allclose(res.node_mass_kg, [0.0, 1000.0], rtol=1.0e-9)

    def test_live_load_is_not_mass_by_default(self):
        lines = _cantilever(extra=[
            "LNME, 0, 1", "LNME, 1, 2",
            "PLOD, 1, 0, 0, 0, -19.6133, 0, 0, 0",
            "PLOD, 1, 1, 0, 0, -100.0, 0, 0, 0",
        ])
        res = modal_model(parse_input(lines))
        np.testing.assert_allclose(res.node_mass_kg, [0.0, 2000.0], rtol=1.0e-9)

    def test_self_weight_is_lumped_to_the_nodes(self):
        lines = _cantilever(extra=["LNME, 0, 1", "GLOD, 0, 0, 0, -9.80665"])
        res = modal_model(parse_input(lines))
        total = 78.5e3 / 9.80665 * B * D * 2.0
        self.assertAlmostEqual(float(np.sum(res.node_mass_kg)), total, places=6)

    def test_upward_load_is_ignored_with_a_warning(self):
        lines = _cantilever(extra=[
            "LNME, 0, 1", "PLOD, 1, 0, 0, 0, 10.0, 0, 0, 0", "NMAS, 1, 1.0",
        ])
        res = modal_model(parse_input(lines))
        np.testing.assert_allclose(res.node_mass_kg, [0.0, 1000.0])
        self.assertTrue(any("negative mass" in w for w in res.warnings))

    def test_unknown_mass_load_case(self):
        with self.assertRaises(StbSolveError):
            modal_model(parse_input(_cantilever(extra=["NMAS, 1, 1.0"])), mass_load_cases={7: 1.0})

    def test_static_solve_still_works_after_modal(self):
        lines = _cantilever(extra=["LNME, 0, 1", "GLOD, 0, 0, 0, -9.80665"])
        expected = format_results(solve_model(parse_input(lines))).split("\n", 2)[2]
        mdl = parse_input(lines)
        modal_model(mdl)
        self.assertEqual(format_results(solve_model(mdl)).split("\n", 2)[2], expected)


class TestErrors(unittest.TestCase):

    def test_no_mass(self):
        with self.assertRaises(StbSolveError) as ctx:
            modal_model(parse_input(_cantilever()))
        self.assertIn("no mass", str(ctx.exception))

    def test_mass_only_on_supports(self):
        with self.assertRaises(StbSolveError) as ctx:
            modal_model(parse_input(_cantilever(extra=["NMAS, 0, 1.0"])), mass_load_cases=None)
        self.assertIn("supported", str(ctx.exception))

    def test_mechanism_carrying_mass(self):
        lines = HEADER + [
            "NODE, 0, 0.0, 0.0, 0.0",
            "NODE, 1, 2.0, 0.0, 0.0",
            "ELEM, 0, 0, 1, 0, 0.0",
            "CONS, 0, 1, 1, 1, 0, 0, 0",   # pinned: the beam can swing
            "NMAS, 1, 1.0",
        ]
        with self.assertRaises(StbSolveError):
            modal_model(parse_input(lines), mass_load_cases=None)

    def test_invalid_number_of_modes(self):
        with self.assertRaises(StbSolveError):
            modal_model(parse_input(_cantilever(extra=["NMAS, 1, 1.0"])), num_modes=0, mass_load_cases=None)


class TestSampleModels(unittest.TestCase):

    def _eigen_residual(self, name):
        """Check K phi = omega^2 M phi against matrices assembled here."""
        from classes.modal import ModalSolve
        from stb_engine.run import read_input_file, resolve_mass_load_cases

        mdl = parse_input(read_input_file(os.path.join(_STB_ROOT, "data", name)))
        factors, _ = resolve_mass_load_cases(mdl)
        solver = ModalSolve(mdl, 4, factors)
        res = mdl.modal

        kG = solver.CreateGlobalStiffMX(apply_constraints=False)
        diag = np.zeros(kG.shape[0])
        for d in (0, 1):
            diag[d::6] = res.node_mass_kg
        phi = res.shapes.reshape(res.num_modes, -1).T
        if mdl.mpcs:
            T, reduced = solver.BuildMPCTransformation()
            kG = T.T @ kG @ T
            mass = T.T @ (diag[:, None] * T.toarray())
            phi = phi[reduced, :]
            rows = solver.ConstrainedRows(reduced)
        else:
            mass = np.diag(diag)
            rows = solver.ConstrainedRows()
        free = np.ones(kG.shape[0], dtype=bool)
        free[rows] = False
        k_free = kG.toarray()[np.ix_(free, free)]
        m_free = np.asarray(mass)[np.ix_(free, free)]
        for i in range(res.num_modes):
            v = phi[free, i]
            lhs = k_free @ v
            rhs = res.omegas[i] ** 2 * (m_free @ v)
            self.assertLess(np.linalg.norm(lhs - rhs), 1.0e-6 * np.linalg.norm(rhs))
        return res

    def test_frame_without_diaphragm(self):
        res = self._eigen_residual("building_2f_x1y2.dat")
        self.assertGreater(res.periods[0], 0.0)

    def test_rigid_diaphragm_model(self):
        res = self._eigen_residual("UK_240416_floors_1to3_rigid_diaphragm.dat")
        self.assertEqual(res.mass_load_cases, {0: 1.0, 3: 1.0})
        self.assertTrue(np.all(res.cumulative_mass_ratio()[-1] <= 1.0 + 1.0e-9))


class TestOutputAndCli(unittest.TestCase):

    def test_text_output(self):
        mdl = parse_input(_two_story_column())
        modal_model(mdl, mass_load_cases=None)
        txt = format_modal_results(mdl)
        self.assertIn("# TYPE OF ANALYSIS: EIGENVALUE", txt)
        self.assertIn("# MASS SOURCE: NMAS (2)", txt)
        self.assertEqual(sum(1 for l in txt.splitlines() if l.startswith("MODE,")), 4)
        self.assertEqual(sum(1 for l in txt.splitlines() if l.startswith("MSHP,")), 12)
        self.assertEqual(sum(1 for l in txt.splitlines() if l.startswith("MASS,")), 2)

    def test_cli_modal_writes_file(self):
        from stb_cli.main import main

        out_dir = os.path.join(_STB_ROOT, "tests", "_tmp_out")
        os.makedirs(out_dir, exist_ok=True)
        dat = os.path.join(out_dir, "modal_cli.dat")
        out = os.path.join(out_dir, "modal_cli.eig")
        with open(dat, "w", encoding="utf-8") as fh:
            fh.write("\n".join(_two_story_column()) + "\n")
        if os.path.isfile(out):
            os.remove(out)

        self.assertEqual(main(["modal", dat, "-o", out, "-n", "2", "--mass-lc", "none", "-q"]), 0)
        with open(out, encoding="utf-8") as fh:
            txt = fh.read()
        self.assertEqual(sum(1 for l in txt.splitlines() if l.startswith("MODE,")), 2)

    def test_sample_labels_its_dead_load(self):
        """UK_240416.dat gets its self weight without a project file (Simple edition)."""
        src = os.path.join(_STB_ROOT, "data", "UK_240416.dat")
        with open(src, encoding="utf-8") as fh:
            mdl = parse_input(fh.read().splitlines())
        res = modal_model(mdl, num_modes=1)
        self.assertEqual(res.mass_load_cases, {0: 1.0, 1: 1.0})
        self.assertFalse(any("Self weight" in w for w in res.warnings))

    def test_auto_mass_follows_project_file(self):
        """The sidecar project names the weight cases, as for the seismic loads."""
        import json
        import shutil

        out_dir = os.path.join(_STB_ROOT, "tests", "_tmp_out", "modal_project")
        shutil.rmtree(out_dir, ignore_errors=True)
        os.makedirs(out_dir)
        src = os.path.join(_STB_ROOT, "data", "UK_240416.dat")
        dat = os.path.join(out_dir, "UK_240416.dat")
        # The sample labels its dead load (LNME, 0, 1). Take that label away,
        # to have a model whose weight cases only the project file names.
        with open(src, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        kept = [l for l in lines if [v.strip() for v in l.split(",")[:3]] != ["LNME", "0", "1"]]
        self.assertEqual(len(kept), len(lines) - 1)
        with open(dat, "w", encoding="utf-8") as fh:
            fh.write("\n".join(kept) + "\n")

        def run():
            with open(dat, encoding="utf-8") as fh:
                mdl = parse_input(fh.read().splitlines())
            mdl.filepath = dat
            res = modal_model(mdl, num_modes=1)
            top = max(n.z for n in mdl.nds)
            roof = sum(res.node_mass_kg[n.cid] for n in mdl.nds if n.z > top - 1.5)
            return res, roof

        # Only LC 1 is labelled (LNME TYPE 3): the self weight in LC 0 is left
        # out, the roof has no mass, and that is reported.
        res, roof = run()
        self.assertEqual(res.mass_load_cases, {1: 1.0})
        self.assertEqual(roof, 0.0)
        self.assertTrue(any("Self weight (GLOD) load case 0" in w for w in res.warnings))

        shutil.copy(os.path.splitext(src)[0] + ".project.json",
                    os.path.splitext(dat)[0] + ".project.json")
        res, roof = run()
        self.assertEqual(res.mass_load_cases, {0: 1.0, 1: 1.0})
        self.assertGreater(roof, 1000.0)
        self.assertFalse(any("Self weight" in w for w in res.warnings))

        # A broken project file does not stop the analysis.
        with open(os.path.splitext(dat)[0] + ".project.json", "w", encoding="utf-8") as fh:
            fh.write("{not json")
        res, roof = run()
        self.assertEqual(res.mass_load_cases, {1: 1.0})

    def test_cli_exit_codes(self):
        from stb_cli.main import main

        out_dir = os.path.join(_STB_ROOT, "tests", "_tmp_out")
        os.makedirs(out_dir, exist_ok=True)
        dat = os.path.join(out_dir, "modal_cli_nomass.dat")
        with open(dat, "w", encoding="utf-8") as fh:
            fh.write("\n".join(_cantilever()) + "\n")
        with unittest.mock.patch("sys.stderr"):
            self.assertEqual(main(["modal", dat, "-q"]), 2)
            self.assertEqual(main(["modal", dat, "--mass-lc", "abc"]), 1)
            self.assertEqual(main(["modal", os.path.join(out_dir, "missing.dat")]), 1)

    def test_gui_view(self):
        from stb_gui.modal_view import build_modal_view, parse_mass_load_cases

        self.assertEqual(parse_mass_load_cases("1, 3:0.5"), {1: 1.0, 3: 0.5})
        self.assertEqual(parse_mass_load_cases("none"), {})
        self.assertEqual(parse_mass_load_cases(None), "auto")
        with self.assertRaises(ValueError):
            parse_mass_load_cases("abc")

        data = build_modal_view("data/UK_240416_floors_1to3_rigid_diaphragm.dat", modes=3)
        self.assertEqual(len(data["modes"]), 3)
        self.assertEqual(len(data["shapes"]), 3)
        self.assertEqual(len(data["shapes"][0]), len(data["nodes"]))
        # [node index, node index, element id]: the main view filters by id
        self.assertEqual(len(data["elements"][0]), 3)
        self.assertEqual(data["directions"], ["X", "Y"])
        self.assertGreater(data["modes"][0]["period_s"], data["modes"][2]["period_s"])
        with self.assertRaises(ValueError):
            build_modal_view("examples/cantilever.dat")


if __name__ == "__main__":
    unittest.main()
