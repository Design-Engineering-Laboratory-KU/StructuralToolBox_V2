import io
"""Fixes asked for in the calculation-book review of 2026-12-06.

Every model here is a small synthetic one.
"""

import atexit
import dataclasses
import math
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime

_STB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _STB_ROOT not in sys.path:
    sys.path.insert(0, _STB_ROOT)

from classes.mat import Mat
from classes.sec import Sec
from stb_checks import build_wood_check_summary
from stb_checks import steel_standard
from stb_checks import wood as wood_checks
from stb_checks import wood_standard as ws
from stb_engine import parse_input, run_from_file
from stb_engine.errors import StbSolveError
from stb_practice import build_structural_indices
from stb_project import ProjectSchemaError, load_project_file, validate_project_dict
from stb_reports import build_wall_quantity_report
from stb_reports.calc_book import build_document
from stb_reports.calc_book.context import build_context
from stb_reports.calc_book.document import Heading, Table, Text
from stb_reports.warning_text import localize

HEADER = """MATE, 1, Wood, 12000, 800, 5.0, 3e-06, 0
MATE, 2, STK400, 205000, 79000, 77.0, 1.2e-05, 235
MATE, 3, Unused, 12000, 800, 5.0, 3e-06, 0
SECT, 1, C105, 1, 0, 105.0, 105.0
SECT, 2, B120, 1, 0, 120.0, 240.0
SECT, 3, P114, 2, 3, 114.3, 4.5
SECT, 4, R100, 2, 4, 100.0, 100.0, 3.2
SECT, 5, NotUsed, 3, 0, 90.0, 90.0
"""
MATERIAL = {"name": "Wood", "compression": 25.9, "tension": 22.4, "bending": 33.0, "shear": 3.0, "bearing": 6.0}
SOFT = {"name": "Soft", "compression": 20.0, "tension": 15.0, "bending": 25.0, "shear": 2.0, "bearing": 3.0}


_TMP = tempfile.TemporaryDirectory()          # the book reads the .dat again for the echo
atexit.register(_TMP.cleanup)


def _solve(body):
    folder = tempfile.mkdtemp(dir=_TMP.name)
    path = os.path.join(folder, "model.dat")
    with open(path, "w", encoding="utf-8") as f:
        f.write(HEADER + body)
    mdl, _txt = run_from_file(path)
    mdl.filepath = path
    return mdl


def _project(member_classes, wood=None, stories=None, **extra):
    design_checks = {"wood": dict({"enabled": True, "load_cases": [0], "materials": [MATERIAL]}, **(wood or {}))}
    design_checks.update(extra.pop("design_checks", {}))
    raw = {
        "schema": 1,
        "model": {"dat": "model.dat"},
        "building": dict({
            "name": "Test", "location": "", "use": "", "structure": "wood", "calculation_route": "",
            "designer": {"name": "", "qualification": "", "license_number": "", "contact": ""},
        }, **extra.pop("building", {})),
        "grids": [{"name": "X1", "direction": "x", "coordinate": 0.0}],
        "stories": stories or [{"name": "1", "elevation": 0.0, "height": 3.0}],
        "member_classes": member_classes,
        "design_checks": design_checks,
        "report": dict({
            "title": "Test", "mode": "practice", "language": "ja", "format": "markdown",
            "include_manual_items": True, "include_warnings": True,
        }, **extra.pop("report", {})),
    }
    raw.update(extra)
    return validate_project_dict(raw)


def _class(name, kind, ids, story="1"):
    return {"name": name, "kind": kind, "element_ids": list(ids), "story": story, "use": "", "notes": ""}


def _check_of(summary, element_id):
    return next(c for c in summary.element_checks if c.element_id == element_id)


# --- 1. story drift ----------------------------------------------------------

# Two stories (2.4 m and 3.2 m). Element 7 is a post that runs through the 2nd floor;
# element 8 is a short steel post under the 2nd floor beam.
FRAME = """NODE, 1, 0.0, 0.0, 0.0
NODE, 2, 0.0, 0.0, 2.4
NODE, 3, 0.0, 0.0, 5.6
NODE, 4, 4.0, 0.0, 0.0
NODE, 5, 4.0, 0.0, 2.4
NODE, 6, 4.0, 0.0, 5.6
NODE, 7, 2.0, 0.0, 0.0
NODE, 8, 2.0, 0.0, 5.6
NODE, 9, 2.0, 0.0, 1.2
NODE, 10, 2.0, 0.0, 2.4
NODE, 11, 3.0, 0.0, 1.2
ELEM, 1, 1, 2, 1, 0.0
ELEM, 2, 2, 3, 1, 0.0
ELEM, 3, 4, 5, 1, 0.0
ELEM, 4, 5, 6, 1, 0.0
ELEM, 5, 2, 10, 2, 0.0
ELEM, 6, 10, 5, 2, 0.0
ELEM, 7, 7, 8, 1, 0.0
ELEM, 8, 9, 10, 3, 0.0
ELEM, 9, 3, 8, 2, 0.0
ELEM, 10, 8, 6, 2, 0.0
ELEM, 11, 9, 11, 2, 0.0
CONS, 1, 1, 1, 1, 1, 1, 1
CONS, 4, 1, 1, 1, 1, 1, 1
CONS, 7, 1, 1, 1, 1, 1, 1
CONS, 11, 1, 1, 1, 1, 1, 1
LNME, 0, 1
LNME, 1, 6, EQX
PLOD, 5, 0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0
PLOD, 2, 1, 2.0, 0.0, 0.0, 0.0, 0.0, 0.0
PLOD, 3, 1, 3.0, 0.0, 0.0, 0.0, 0.0, 0.0
"""
FRAME_STORIES = [
    {"name": "1", "elevation": 0.0, "height": 2.4},
    {"name": "2", "elevation": 2.4, "height": 3.2},
]
FRAME_CLASSES = [
    _class("C1", "column", [1, 3]),
    _class("C2", "column", [2, 4], "2"),
    _class("through", "column", [7]),
    _class("steel-N1", "column", [8]),
    _class("G", "beam", [5, 6, 9, 10, 11]),
]


EQX = {"seismic": {"c0": 0.2, "directions": [{"name": "EQX", "axis": "x", "load_case": 1}]}}


def _frame_project(story_drift=None, **extra):
    if story_drift is not None:
        extra["design_checks"] = {"story_drift": story_drift}
    return _project(FRAME_CLASSES, {"load_cases": [0, 1]}, stories=FRAME_STORIES, load_conditions=EQX, **extra)


class TestStoryDrift(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.mdl = _solve(FRAME)

    def test_angle_uses_the_height_between_the_nodes(self):
        result = build_structural_indices(self.mdl, _frame_project())
        for row in result.story_drifts:
            e = self.mdl.FindElemFromEid(row.element_id)
            self.assertAlmostEqual(row.height_m, abs(e.n1.z - e.n0.z))
            self.assertAlmostEqual(row.drift_angle, abs(row.drift_m) / row.height_m)
            self.assertAlmostEqual(row.upper_z - row.lower_z, row.height_m)
        short = [r for r in result.story_drifts if r.element_id == 8]
        self.assertEqual(len(short), 1)
        self.assertAlmostEqual(short[0].height_m, 1.2)       # not the 2.4 m story height

    def test_split_column_is_one_line_cut_at_the_floor(self):
        # One column in three elements: 0 - 1.0 - 2.4 (floor) - 5.6.
        mdl = _solve("""NODE, 1, 0.0, 0.0, 0.0
NODE, 2, 0.0, 0.0, 1.0
NODE, 3, 0.0, 0.0, 2.4
NODE, 4, 0.0, 0.0, 5.6
ELEM, 1, 1, 2, 1, 0.0
ELEM, 2, 2, 3, 1, 0.0
ELEM, 3, 3, 4, 1, 0.0
CONS, 1, 1, 1, 1, 1, 1, 1
PLOD, 4, 1, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0
PLOD, 4, 0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0
""")
        project = _project([_class("C", "column", [1, 2, 3])], {"load_cases": [0, 1]},
                           stories=FRAME_STORIES, load_conditions=EQX)
        rows = {r.story: r for r in build_structural_indices(mdl, project).story_drifts}
        self.assertEqual(rows["1"].element_ids, (1, 2))
        self.assertEqual((rows["1"].lower_node, rows["1"].upper_node), (1, 3))
        self.assertAlmostEqual(rows["1"].height_m, 2.4)
        self.assertEqual(rows["2"].element_ids, (3,))
        self.assertAlmostEqual(rows["2"].height_m, 3.2)
        node = {n.id: n for n in mdl.nds}
        clc = [int(lc) for lc in mdl.lcs].index(1)
        self.assertAlmostEqual(rows["1"].drift_m, float(node[3].disps[0, clc]) - float(node[1].disps[0, clc]))

    def test_member_through_a_floor_is_left_out(self):
        result = build_structural_indices(self.mdl, _frame_project())
        self.assertNotIn(7, {r.element_id for r in result.story_drifts})
        self.assertTrue(any("run through a floor level" in w for w in result.warnings))

    def test_member_classes_can_be_excluded(self):
        result = build_structural_indices(self.mdl, _frame_project({"exclude_member_classes": ["steel-*"]}))
        self.assertNotIn(8, {r.element_id for r in result.story_drifts})
        only = build_structural_indices(self.mdl, _frame_project({"include_member_classes": ["C1"]}))
        self.assertEqual({r.element_id for r in only.story_drifts}, {1, 3})

    def test_short_pieces_can_be_left_out(self):
        result = build_structural_indices(self.mdl, _frame_project({"min_height_m": 2.0}))
        self.assertNotIn(8, {r.element_id for r in result.story_drifts})      # the 1.2 m post
        self.assertEqual({r.element_id for r in result.story_drifts}, {1, 2, 3, 4})

    def test_no_verdict_without_a_limit(self):
        result = build_structural_indices(self.mdl, _frame_project())
        self.assertEqual({r.status for r in result.story_drifts}, {"-"})
        self.assertTrue(all(r.limit is None for r in result.story_drifts))

    def test_limit_gives_the_verdict(self):
        loose = build_structural_indices(self.mdl, _frame_project({"limit": 1.0}))
        self.assertEqual({r.status for r in loose.story_drifts}, {"OK"})
        tight = build_structural_indices(self.mdl, _frame_project({"limit": 1.0e9}))
        self.assertIn("NG", {r.status for r in tight.story_drifts})
        self.assertTrue(any("drift angle exceeds 1/" in w for w in tight.warnings))

    def test_book_shows_position_heights_and_limit(self):
        project = _frame_project({"limit": 200, "exclude_member_classes": ["steel-*"]})
        doc = build_document(build_context(self.mdl, project, program_version="9.9"))
        blocks = list(doc.blocks)
        index = next(i for i, b in enumerate(blocks) if isinstance(b, Heading) and b.text == "9.1 層間変形角")
        table = next(b for b in blocks[index:] if isinstance(b, Table))
        cells = [str(getattr(c, "text", c)) for row in table.rows for c in row]
        self.assertIn("1/200", cells)
        self.assertTrue(any("N2 2.400" in c and "N1 0.000" in c for c in cells))
        texts = [b.text for b in blocks[index:index + 4] if isinstance(b, Text)]
        self.assertTrue(any("steel-*" in t for t in texts))

    def test_rejects_a_negative_limit(self):
        with self.assertRaises(ProjectSchemaError):
            _frame_project({"limit": -200})


# --- 2. deflection over the span between supports ---------------------------

# A 4 m beam on two posts, split into four elements by joists, with a 1 m overhang.
SPAN_BEAM = """NODE, 1, 0.0, 0.0, 0.0
NODE, 2, 0.0, 0.0, 3.0
NODE, 3, 1.0, 0.0, 3.0
NODE, 4, 2.0, 0.0, 3.0
NODE, 5, 3.0, 0.0, 3.0
NODE, 6, 4.0, 0.0, 3.0
NODE, 7, 4.0, 0.0, 0.0
NODE, 8, 5.0, 0.0, 3.0
ELEM, 1, 1, 2, 1, 0.0
ELEM, 2, 7, 6, 1, 0.0
ELEM, 11, 2, 3, 2, 0.0
ELEM, 12, 3, 4, 2, 0.0
ELEM, 13, 4, 5, 2, 0.0
ELEM, 14, 5, 6, 2, 0.0
ELEM, 15, 6, 8, 2, 0.0
CONS, 1, 1, 1, 1, 1, 1, 1
CONS, 7, 1, 1, 1, 1, 1, 1
CONS, 2, 0, 1, 0, 1, 0, 1
PLOD, 3, 0, 0.0, 0.0, -2.0, 0.0, 0.0, 0.0
PLOD, 4, 0, 0.0, 0.0, -2.0, 0.0, 0.0, 0.0
PLOD, 5, 0, 0.0, 0.0, -2.0, 0.0, 0.0, 0.0
PLOD, 8, 0, 0.0, 0.0, -0.5, 0.0, 0.0, 0.0
"""
SPAN_CLASSES = [_class("posts", "column", [1, 2]), _class("G1", "beam", [11, 12, 13, 14, 15])]
SPAN_CONDITION = {"kind": "beam", "deflection_ratio_long_term": 250.0}

# A Gerber beam: G-A runs from the left post over the middle post and 1 m beyond
# (nodes 2-3-4); G-B drops in from its tip to the right post (nodes 4-5), pinned.
GERBER = """NODE, 1, 0.0, 0.0, 0.0
NODE, 2, 0.0, 0.0, 3.0
NODE, 3, 3.0, 0.0, 3.0
NODE, 4, 4.0, 0.0, 3.0
NODE, 5, 8.0, 0.0, 3.0
NODE, 6, 3.0, 0.0, 0.0
NODE, 7, 8.0, 0.0, 0.0
ELEM, 1, 1, 2, 1, 0.0
ELEM, 2, 6, 3, 1, 0.0
ELEM, 3, 7, 5, 1, 0.0
ELEM, 11, 2, 3, 2, 0.0
ELEM, 12, 3, 4, 2, 0.0
ELEM, 13, 4, 5, 2, 0.0
CONS, 1, 1, 1, 1, 1, 1, 1
CONS, 6, 1, 1, 1, 1, 1, 1
CONS, 7, 1, 1, 1, 1, 1, 1
CONS, 2, 0, 1, 0, 1, 0, 1
ELOD, 11, 0, 1, 0.0, 0.0, -4.0, 0.0, 0.0, -4.0
ELOD, 13, 0, 1, 0.0, 0.0, -2.0, 0.0, 0.0, -2.0
"""
GERBER_CLASSES = [_class("posts", "column", [1, 2, 3]), _class("G-A", "beam", [11, 12]), _class("G-B", "beam", [13])]


class TestSpanGroups(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.mdl = _solve(GERBER)

    def _spans(self, **wood):
        wood = dict({"conditions": [SPAN_CONDITION], "deflection_method": "span"}, **wood)
        return build_wood_check_summary(self.mdl, _project(GERBER_CLASSES, wood)).beam_spans

    def test_without_a_group_the_tip_is_a_cantilever(self):
        spans = self._spans()
        tip = next(s for s in spans if s.cantilever)
        self.assertEqual(tip.element_ids, (12,))
        self.assertAlmostEqual(tip.limit_length, 2.0)
        drop_in = next(s for s in spans if s.element_ids == (13,))
        self.assertAlmostEqual(drop_in.length, 4.0)

    def test_grouped_classes_are_one_span_between_the_posts(self):
        spans = self._spans(deflection_span_groups=[["G-A", "G-B"]])
        self.assertFalse(any(s.cantilever for s in spans))
        main = next(s for s in spans if 13 in s.element_ids)
        self.assertEqual(main.element_ids, (12, 13))                 # post to post, the splice inside
        self.assertEqual((main.node_ids[0], main.node_ids[-1]), (3, 5))
        self.assertAlmostEqual(main.length, 5.0)
        self.assertEqual(main.member_class, "G-A + G-B")
        self.assertEqual(main.member_classes, ("G-A", "G-B"))

    def test_group_needs_two_classes(self):
        with self.assertRaises(ProjectSchemaError):
            _project(GERBER_CLASSES, {"deflection_span_groups": [["G-A"]]})


class TestBeamSpanDeflection(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.mdl = _solve(SPAN_BEAM)

    def _summary(self, **wood):
        conditions = wood.pop("conditions", [SPAN_CONDITION])
        wood.setdefault("deflection_method", "span")
        return build_wood_check_summary(self.mdl, _project(SPAN_CLASSES, dict({"conditions": conditions}, **wood)))

    def test_chain_is_split_at_the_supports(self):
        spans = self._summary().beam_spans
        self.assertEqual(len(spans), 2)
        main = next(s for s in spans if not s.cantilever)
        self.assertEqual(main.element_ids, (11, 12, 13, 14))
        self.assertEqual((main.node_ids[0], main.node_ids[-1]), (2, 6))
        self.assertAlmostEqual(main.length, 4.0)
        overhang = next(s for s in spans if s.cantilever)
        self.assertEqual(overhang.element_ids, (15,))
        self.assertAlmostEqual(overhang.length, 1.0)
        self.assertAlmostEqual(overhang.limit_length, 2.0)     # twice the overhang

    def test_deflection_is_measured_from_the_line_between_supports(self):
        main = next(s for s in self._summary().beam_spans if not s.cantilever)
        node = lambda i: self.mdl.FindNodeFromNid(i) if hasattr(self.mdl, "FindNodeFromNid") else next(
            n for n in self.mdl.nds if n.id == i)
        z = lambda i: float(node(i).disps[2, 0])
        expected = abs(z(4) - 0.5 * (z(2) + z(6)))
        self.assertGreater(expected, 1.0e-5)
        self.assertAlmostEqual(main.deflection, expected, delta=expected * 0.02)
        self.assertAlmostEqual(main.ratio, main.deflection / (4.0 / 250.0), places=6)

    def test_every_element_of_the_span_carries_the_span_result(self):
        summary = self._summary()
        main = next(s for s in summary.beam_spans if not s.cantilever)
        for element_id in (11, 12, 13, 14):
            long_term = _check_of(summary, element_id).standard.results[0]
            self.assertAlmostEqual(long_term.deflection, main.deflection)
            self.assertAlmostEqual(long_term.deflection_span, 4.0)
            self.assertFalse(long_term.deflection_cantilever)
        tip = _check_of(summary, 15).standard.results[0]
        self.assertTrue(tip.deflection_cantilever)
        self.assertAlmostEqual(tip.deflection_span, 2.0)

    def test_amplification_factor_multiplies_the_long_term_deflection(self):
        plain = next(s for s in self._summary().beam_spans if not s.cantilever)
        doubled = next(
            s for s in self._summary(
                conditions=[dict(SPAN_CONDITION, deflection_amplification_long_term=2.0)]
            ).beam_spans if not s.cantilever
        )
        self.assertAlmostEqual(doubled.deflection, plain.deflection)
        self.assertAlmostEqual(doubled.ratio, 2.0 * plain.ratio, places=6)

    def test_element_method_keeps_the_old_check(self):
        summary = self._summary(deflection_method="element")
        self.assertEqual(summary.beam_spans, ())
        long_term = _check_of(summary, 12).standard.results[0]
        self.assertAlmostEqual(long_term.deflection_span, 1.0)      # the element's own length

    def test_book_lists_the_spans_and_states_the_rule(self):
        project = _project(SPAN_CLASSES, {"conditions": [SPAN_CONDITION], "deflection_method": "span"})
        doc = build_document(build_context(self.mdl, project, program_version="9.9"))
        titles = [b.text for b in doc.blocks if isinstance(b, Heading)]
        self.assertIn("7.12 梁のたわみの検定（支点間のスパン）", titles)
        texts = " ".join(b.text for b in doc.blocks if isinstance(b, Text))
        self.assertIn("スパン L は跳ね出し長さの 2 倍", texts)
        index = next(i for i, b in enumerate(doc.blocks) if isinstance(b, Heading) and b.text.startswith("7.12"))
        table = next(b for b in doc.blocks[index:] if isinstance(b, Table))
        cells = [str(getattr(c, "text", c)) for row in table.rows for c in row]
        self.assertIn("跳ね出し", cells)                              # the overhang governs this class
        self.assertIn("N6\n(4.000, 0.000, 3.000)", cells)          # support and tip, with their coordinates
        self.assertIn("N8\n(5.000, 0.000, 3.000)", cells)

    def test_element_method_is_the_default(self):
        project = _project(SPAN_CLASSES, {"conditions": [SPAN_CONDITION]})
        self.assertEqual(project.design_checks.wood.deflection_method, "element")
        self.assertNotIn("deflection_method", project.to_dict()["design_checks"]["wood"])
        summary = build_wood_check_summary(self.mdl, project)
        self.assertEqual(summary.beam_spans, ())
        doc = build_document(build_context(self.mdl, project, program_version="9.9"))
        self.assertFalse(any(isinstance(b, Heading) and b.text.startswith("7.12") for b in doc.blocks))

    def test_method_can_be_chosen_per_member_class(self):
        summary = self._summary(
            deflection_method="element",
            conditions=[SPAN_CONDITION, {"member_class": "G1", "deflection_method": "span"}],
        )
        self.assertEqual(len(summary.beam_spans), 2)
        other = self._summary(conditions=[SPAN_CONDITION, {"member_class": "G1", "deflection_method": "element"}])
        self.assertEqual(other.beam_spans, ())

    def test_short_cantilever_can_be_left_unchecked(self):
        summary = self._summary(deflection_min_cantilever_mm=1500.0)
        self.assertEqual([s.cantilever for s in summary.beam_spans], [False])
        tip = _check_of(summary, 15).standard.results[0]
        self.assertIsNone(tip.deflection)
        kept = self._summary(deflection_min_cantilever_mm=1000.0)
        self.assertEqual(len(kept.beam_spans), 2)                    # exactly the minimum is still checked

    def test_cantilever_from_the_tangent_leaves_out_the_support_rotation(self):
        from_support = next(s for s in self._summary().beam_spans if s.cantilever)
        from_tangent = next(
            s for s in self._summary(deflection_cantilever_reference="tangent").beam_spans if s.cantilever
        )
        node = {n.id: n for n in self.mdl.nds}
        dz = float(node[8].disps[2, 0]) - float(node[6].disps[2, 0])
        theta_y = float(node[6].disps[4, 0])                         # rotation about Y at the support
        self.assertAlmostEqual(from_support.deflection, abs(dz), delta=1.0e-7)
        # From the tangent: the overhang's own bending under its 0.5 kN tip load, P L^3 / 3EI.
        inertia = 0.12 * 0.24 ** 3 / 12.0
        own = 500.0 * 1.0 ** 3 / (3.0 * 12000.0e6 * inertia)
        self.assertAlmostEqual(from_tangent.deflection, own, delta=own * 0.001)
        # The nodes agree: tip minus support minus the support's rotation, less the shear deformation.
        shear = 500.0 * 1.0 / (800.0e6 * 0.12 * 0.24 / 1.2)
        self.assertAlmostEqual(abs(dz + theta_y * 1.0) - shear, own, delta=own * 0.02)
        self.assertNotAlmostEqual(from_tangent.deflection, from_support.deflection, delta=own * 0.1)


# --- 4. steel tubes -----------------------------------------------------------

STEEL_POST = """NODE, 1, 0.0, 0.0, 0.0
NODE, 2, 0.0, 0.0, 3.0
NODE, 3, 1.0, 0.0, 0.0
NODE, 4, 1.0, 0.0, 3.0
ELEM, 1, 1, 2, 3, 0.0
ELEM, 2, 3, 4, 4, 0.0
CONS, 1, 1, 1, 1, 1, 1, 1
CONS, 3, 1, 1, 1, 1, 1, 1
PLOD, 2, 0, 0.0, 0.0, -50.0, 0.0, 0.0, 0.0
PLOD, 4, 0, 0.5, 0.0, -20.0, 0.0, 0.0, 0.0
"""
STEEL_CLASSES = [_class("steel-N1", "column", [1]), _class("steel-W1", "column", [2])]


class TestSteelTubeCheck(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.mdl = _solve(STEEL_POST)

    def test_allowable_compression_follows_the_buckling_formula(self):
        limit = steel_standard.critical_slenderness(205000.0, 235.0)
        self.assertAlmostEqual(limit, math.sqrt(math.pi ** 2 * 205000.0 / (0.6 * 235.0)), places=9)
        self.assertAlmostEqual(limit, 119.8, delta=0.1)
        self.assertAlmostEqual(steel_standard.allowable_compression(235.0, 0.0, limit), 235.0 / 1.5)
        at_limit = steel_standard.allowable_compression(235.0, limit, limit)
        self.assertAlmostEqual(at_limit, 0.6 * 235.0 / (13.0 / 6.0))
        self.assertAlmostEqual(steel_standard.allowable_compression(235.0, 2.0 * limit, limit), 0.277 * 235.0 / 4.0)
        # continuous at Λ
        self.assertAlmostEqual(steel_standard.allowable_compression(235.0, limit * 1.000001, limit), at_limit, delta=0.05)

    def test_tube_members_are_checked_with_fy_of_the_material(self):
        summary = build_wood_check_summary(self.mdl, _project(STEEL_CLASSES))
        chs = _check_of(summary, 1)
        self.assertEqual(chs.method, wood_checks.CHECK_STEEL)
        self.assertEqual(chs.status, "OK")
        props = chs.standard.properties
        self.assertAlmostEqual(props.design_strength, 235.0e6)
        e = self.mdl.FindElemFromEid(1)
        slenderness = 3.0 / math.sqrt(e.sec.Iy / e.sec.A)
        self.assertAlmostEqual(props.slenderness, slenderness)
        fc = steel_standard.allowable_compression(235.0e6, slenderness, props.critical_slenderness)
        result = chs.standard.results[0]
        self.assertAlmostEqual(result.allowable_compression, fc)
        self.assertAlmostEqual(result.axial_ratio, 50000.0 / e.sec.A / fc, places=6)
        self.assertEqual(summary.status, "OK")
        self.assertFalse(any("not checked" in w for w in summary.warnings))

    def test_rhs_adds_bending_and_checks_shear(self):
        summary = build_wood_check_summary(self.mdl, _project(STEEL_CLASSES))
        result = _check_of(summary, 2).standard.results[0]
        self.assertGreater(result.bending_ratio, 0.0)
        self.assertGreater(result.shear_ratio, 0.0)
        self.assertAlmostEqual(result.allowable_shear, 235.0e6 / 1.5 / math.sqrt(3.0))
        self.assertAlmostEqual(result.combined_stress_ratio, result.axial_ratio + result.bending_ratio)

    def test_project_strength_overrides_the_material(self):
        project = _project(STEEL_CLASSES, design_checks={"steel": {"materials": [{"name": "STK400", "f": 100.0}]}})
        summary = build_wood_check_summary(self.mdl, project)
        self.assertAlmostEqual(_check_of(summary, 1).standard.properties.design_strength, 100.0e6)

    def test_short_term_allowables_are_one_and_a_half_times(self):
        project = _project(STEEL_CLASSES, {"load_case_durations": [{"load_case": 0, "duration": "SHORT_TERM"}]})
        short = _check_of(build_wood_check_summary(self.mdl, project), 1).standard.results[0]
        long_term = _check_of(build_wood_check_summary(self.mdl, _project(STEEL_CLASSES)), 1).standard.results[0]
        self.assertAlmostEqual(short.allowable_tension, 1.5 * long_term.allowable_tension)
        self.assertAlmostEqual(short.allowable_compression, 1.5 * long_term.allowable_compression)

    def test_members_checked_in_an_attachment_are_not_counted(self):
        project = _project(
            STEEL_CLASSES + [_class("posts", "column", [])],
            {"attachment_checks": [{"member_class": "steel-*", "reference": "別添 鋼管柱の検討"}]},
        )
        summary = build_wood_check_summary(self.mdl, project)
        self.assertEqual({c.status for c in summary.element_checks}, {wood_checks.STATUS_ATTACHMENT})
        self.assertEqual({c.reference for c in summary.element_checks}, {"別添 鋼管柱の検討"})
        self.assertNotEqual(summary.status, "NG")
        self.assertNotEqual(summary.status, "WARN")

    def test_book_has_the_steel_card_and_the_attachment_list(self):
        project = _project(
            STEEL_CLASSES,
            {"attachment_checks": [{"member_class": "steel-W1", "reference": "別添 A"}]},
        )
        doc = build_document(build_context(self.mdl, project, program_version="9.9"))
        titles = [b.text for b in doc.blocks if isinstance(b, Heading)]
        self.assertIn("7.13 別添による部材", titles)
        self.assertTrue(any("鋼材の許容応力度" in t for t in titles))
        self.assertNotIn("7.11 未検定の部材", titles)

    def test_attachment_check_needs_a_reference(self):
        with self.assertRaises(ProjectSchemaError):
            _project(STEEL_CLASSES, {"attachment_checks": [{"member_class": "steel-*", "reference": ""}]})


# --- 6. RHS section ------------------------------------------------------------

class TestRhsSection(unittest.TestCase):

    MAT = Mat(1, "S", 205000.0e6, 79000.0e6, 77000.0, 1.2e-5, 235.0e6)

    def test_section_modulus_uses_the_width_for_the_weak_axis(self):
        sec = Sec(1, "R", self.MAT, 4, [0.2, 0.1, 0.006, 0.006])
        self.assertAlmostEqual(sec.Wy, sec.Iy / 0.1)
        self.assertAlmostEqual(sec.Wz, sec.Iz / 0.05)

    def test_three_values_mean_one_thickness(self):
        three = Sec(1, "R", self.MAT, 4, [0.2, 0.1, 0.006])
        four = Sec(1, "R", self.MAT, 4, [0.2, 0.1, 0.006, 0.006])
        self.assertAlmostEqual(three.A, four.A)
        self.assertAlmostEqual(three.Iz, four.Iz)

    def test_wrong_number_of_values_is_named_in_the_error(self):
        with self.assertRaises(ValueError) as caught:
            Sec(7, "R-bad", self.MAT, 4, [0.2, 0.1])
        self.assertIn("R-bad", str(caught.exception))
        self.assertIn("TYPE 4", str(caught.exception))


# --- 7. report inputs ----------------------------------------------------------

class TestReportInputs(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.mdl = _solve(STEEL_POST)

    def _document(self, **extra):
        project = _project(STEEL_CLASSES, **extra)
        return build_document(build_context(self.mdl, project, program_version="9.9")), project

    def _cells(self, doc):
        return [str(getattr(c, "text", c)) for b in doc.blocks if isinstance(b, Table) for row in b.rows for c in row]

    def test_standards_and_free_tables_are_printed(self):
        doc, _project_ = self._document(report={
            "standards": [{"category": "規準", "name": "木質構造設計規準・同解説", "usage": "部材の検定"}],
            "material_tables": [{
                "title": "接合金物", "columns": ["記号", "耐力 (kN)"], "rows": [["HD-15", "15.0"]], "note": "メーカー資料",
            }],
            "section_marks": {"P114": "鋼管柱 N1"},
            "chapter_notes": [{"chapter": 12, "text": "基礎の検討は別添「基礎計算書」による。"}],
        })
        cells = self._cells(doc)
        for expected in ("木質構造設計規準・同解説", "HD-15", "鋼管柱 N1"):
            self.assertIn(expected, cells)
        self.assertTrue(any("接合金物" in b.text for b in doc.blocks if isinstance(b, Heading)))
        self.assertTrue(any(b.text == "基礎の検討は別添「基礎計算書」による。" for b in doc.blocks if isinstance(b, Text)))

    def test_unused_sections_and_materials_are_not_listed(self):
        doc, _project_ = self._document()
        cells = self._cells(doc)
        self.assertNotIn("NotUsed", cells)
        self.assertNotIn("Unused", cells)
        self.assertIn("P114", cells)

    def test_structure_label_and_empty_designer(self):
        doc, project = self._document(building={"structure_label": "木造（一部 鉄骨造）"})
        self.assertEqual(project.building.structure, "wood")
        self.assertIn("木造（一部 鉄骨造）", self._cells(doc))
        self.assertEqual({f.value for f in doc.cover_fields if f.label in ("設計者", "資格", "登録番号", "連絡先")}, {"-"})

    def test_new_keys_round_trip_and_defaults_are_not_written(self):
        plain = _project(STEEL_CLASSES).to_dict()
        self.assertNotIn("standards", plain["report"])
        self.assertNotIn("include_echo", plain["report"])
        self.assertNotIn("story_drift", plain["design_checks"])
        self.assertNotIn("steel", plain["design_checks"])
        self.assertNotIn("structure_label", plain["building"])
        project = _project(
            STEEL_CLASSES,
            {"conditions": [{"kind": "column", "bearing_material": "Soft"},
                            {"member_class": "steel-*", "buckling_factor_y": 2.0, "reduction_at": "ends"}],
             "materials": [MATERIAL, SOFT], "deflection_method": "span",
             "deflection_span_groups": [["steel-N1", "steel-W1"]], "deflection_cantilever_reference": "tangent",
             "deflection_min_cantilever_mm": 500.0,
             "attachment_checks": [{"member_class": "steel-W1", "reference": "A"}]},
            design_checks={"steel": {"materials": [{"name": "STK400", "f": 235.0}]},
                           "story_drift": {"limit": 200, "exclude_member_classes": ["steel-*"], "min_height_m": 1.0}},
            report={"include_echo": False, "echo_comments": False,
                    "figures": {"labels": "none", "elevation_frames": ["X1"]},
                    "chapter_notes": [{"chapter": 8, "text": "壁量計算書は別冊。"}]},
        )
        again = validate_project_dict(project.to_dict())
        self.assertEqual(again.to_dict(), project.to_dict())
        self.assertEqual(again.design_checks.story_drift.limit, 200.0)
        self.assertEqual(again.report.figures.elevation_frames, ("X1",))
        self.assertEqual(again.design_checks.wood.conditions[1].explicit_keys, project.design_checks.wood.conditions[1].explicit_keys)


# --- 8, 9. bearing material and condition overlay ---------------------------------

POSTS = """NODE, 1, 0.0, 0.0, 0.0
NODE, 2, 0.0, 0.0, 3.0
NODE, 3, 1.0, 0.0, 0.0
NODE, 4, 1.0, 0.0, 3.0
ELEM, 1, 1, 2, 1, 0.0
ELEM, 2, 3, 4, 1, 0.0
CONS, 1, 1, 1, 1, 1, 1, 1
CONS, 3, 1, 1, 1, 1, 1, 1
PLOD, 2, 0, 0.0, 0.0, -10.0, 0.0, 0.0, 0.0
PLOD, 4, 0, 0.0, 0.0, -10.0, 0.0, 0.0, 0.0
"""
POST_CLASSES = [_class("C1", "column", [1]), _class("R-C1-a", "column", [2])]
SIMPLE_BEAM = """NODE, 1, 0.0, 0.0, 3.0
NODE, 2, 4.0, 0.0, 3.0
ELEM, 1, 1, 2, 2, 0.0
CONS, 1, 1, 1, 1, 1, 0, 0
CONS, 2, 0, 1, 1, 0, 0, 0
ELOD, 1, 0, 1, 0.0, 0.0, -2.0, 0.0, 0.0, -2.0
"""


class TestConditions(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.mdl = _solve(POSTS)

    def test_member_class_condition_overlays_the_kind(self):
        project = _project(POST_CLASSES, {"conditions": [
            {"kind": "column", "area_reduction_percent": 20.0, "buckling_factor_y": 1.5, "biaxial_bending": False},
            {"member_class": "R-C1-*", "buckling_factor_y": 2.0},
        ]})
        settings = project.design_checks.wood
        plain = wood_checks._condition_for(settings, project.member_classes[0])
        overlaid = wood_checks._condition_for(settings, project.member_classes[1])
        self.assertEqual(plain.buckling_factor_y, 1.5)
        self.assertEqual(overlaid.buckling_factor_y, 2.0)           # written in the class condition
        self.assertEqual(overlaid.area_reduction_percent, 20.0)      # kept from the kind
        self.assertFalse(overlaid.biaxial_bending)
        summary = build_wood_check_summary(self.mdl, project)
        self.assertAlmostEqual(
            _check_of(summary, 2).standard.properties.buckling_length_y,
            2.0 / 1.5 * _check_of(summary, 1).standard.properties.buckling_length_y,
        )

    def test_exact_name_wins_over_a_pattern(self):
        project = _project(POST_CLASSES, {"conditions": [
            {"member_class": "R-C1-*", "buckling_factor_y": 2.0},
            {"member_class": "R-C1-a", "buckling_factor_y": 3.0},
        ]})
        condition = wood_checks._condition_for(project.design_checks.wood, project.member_classes[1])
        self.assertEqual(condition.buckling_factor_y, 3.0)

    def test_bearing_uses_the_strength_of_the_member_below(self):
        own = build_wood_check_summary(self.mdl, _project(POST_CLASSES, {"conditions": [{"kind": "column"}]}))
        soft = build_wood_check_summary(self.mdl, _project(POST_CLASSES, {
            "materials": [MATERIAL, SOFT], "conditions": [{"kind": "column", "bearing_material": "Soft"}],
        }))
        a = _check_of(own, 1).standard.results[0]
        b = _check_of(soft, 1).standard.results[0]
        self.assertAlmostEqual(b.allowable_bearing, a.allowable_bearing * 3.0 / 6.0)
        self.assertAlmostEqual(b.bearing_ratio, 2.0 * a.bearing_ratio)

    def test_reduction_at_the_ends_leaves_the_middle_whole(self):
        mdl = _solve(SIMPLE_BEAM)
        classes = [_class("G", "beam", [1])]
        reduced = {"kind": "beam", "section_modulus_reduction_percent": 20.0}
        everywhere = build_wood_check_summary(mdl, _project(classes, {"conditions": [reduced]}))
        at_ends = build_wood_check_summary(mdl, _project(classes, {"conditions": [dict(reduced, reduction_at="ends")]}))
        a = _check_of(everywhere, 1).standard.results[0]
        b = _check_of(at_ends, 1).standard.results[0]
        self.assertEqual((a.location, b.location), ("mid", "mid"))
        self.assertAlmostEqual(b.sigma_by, 0.8 * a.sigma_by)        # the joint cut is not at midspan
        with self.assertRaises(ProjectSchemaError):
            _project(classes, {"conditions": [dict(reduced, reduction_at="nowhere")]})


# --- 10, 14. foundation reactions, echo, warnings ----------------------------------

class TestBookChapters(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.mdl = _solve(FRAME)

    def _blocks(self, **report):
        project = _frame_project(report=report)
        return list(build_document(build_context(self.mdl, project, program_version="9.9")).blocks)

    def _table_after(self, blocks, title):
        index = next(i for i, b in enumerate(blocks) if isinstance(b, Heading) and b.text == title)
        return next(b for b in blocks[index:] if isinstance(b, Table))

    def test_reaction_totals_balance_the_loads(self):
        blocks = self._blocks()
        totals = self._table_after(blocks, "12.1.1 荷重ケースごとの支点反力の合計")
        rows = {str(getattr(r[0], "text", r[0])): [str(getattr(c, "text", c)) for c in r] for r in totals.rows}
        self.assertEqual(len(rows), 2)
        vertical = [v for v in rows.values() if abs(float(v[3])) > 0.5]
        self.assertAlmostEqual(float(vertical[0][3]), 1.0, delta=0.05)      # ΣRz carries the 1 kN of LC0
        self.assertAlmostEqual(float(vertical[0][4]), 4.0, delta=0.05)      # the resultant acts where the load is
        lateral = [v for v in rows.values() if abs(float(v[1])) > 0.5]
        self.assertAlmostEqual(abs(float(lateral[0][1])), 5.0, delta=0.05)  # ΣRx balances the 5 kN of LC1

    def test_support_table_marks_uplift(self):
        blocks = self._blocks()
        table = self._table_after(blocks, "12.1.2 支点ごとの鉛直反力の最大・最小")
        self.assertEqual(len(table.rows), 4)
        smallest = [str(getattr(row[6], "text", row[6])) for row in table.rows]
        self.assertTrue(any(v.endswith("*") for v in smallest))    # the windward support lifts under LC1

    def test_echo_can_be_left_out_or_stripped_of_comments(self):
        self.assertTrue(any(isinstance(b, Heading) and "エコーデータ" in b.text for b in self._blocks()))
        self.assertFalse(any(isinstance(b, Heading) and "エコーデータ" in b.text
                             for b in self._blocks(include_echo=False)))

    def test_one_line_chapters_do_not_take_a_page(self):
        headings = {b.text: b for b in self._blocks() if isinstance(b, Heading) and b.level == 1}
        self.assertFalse(headings["§９．層間変形角・剛性率"].new_page)
        self.assertFalse(headings["§１１．保有水平耐力"].new_page)
        self.assertFalse(headings["§１３．その他の部材"].new_page)
        self.assertTrue(headings["§１２．基礎・地盤"].new_page)

    def test_warnings_are_japanese(self):
        self.assertEqual(
            localize("Element 12: material STK400 has no base strengths and was not checked."),
            "部材 12: 材料 STK400 の基準強度が未設定のため、検定していません。",
        )
        self.assertEqual(localize("Something new."), "Something new.")
        self.assertEqual(localize("No stories are defined in project.json.", "en"), "No stories are defined in project.json.")
        ctx = build_context(self.mdl, _frame_project(), program_version="9.9")
        self.assertTrue(any(w.startswith("層間変形角: 階をまたぐ部材") for w in ctx.warnings))


class TestEchoComments(unittest.TestCase):

    def test_comment_lines_can_be_hidden(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "model.dat")
            with open(path, "w", encoding="utf-8") as f:
                f.write("# history of the work\n" + HEADER + POSTS)
            mdl, _txt = run_from_file(path)
            mdl.filepath = path
            project = _project(POST_CLASSES, report={"echo_comments": False})
            blocks = list(build_document(build_context(mdl, project, program_version="9.9")).blocks)
        index = next(i for i, b in enumerate(blocks) if isinstance(b, Heading) and "エコーデータ" in b.text)
        table = next(b for b in blocks[index:] if isinstance(b, Table))
        lines = [str(getattr(row[1], "text", row[1])) for row in table.rows]
        self.assertFalse(any(line.startswith("#") for line in lines))
        self.assertEqual(str(getattr(table.rows[0][0], "text", table.rows[0][0])), "2")   # the file's line number


# --- 13. figures -----------------------------------------------------------------

# A beam on three posts with a splice 1 m past the middle post (node 4).
HINGED = SPAN_BEAM.split("PLOD")[0].replace("CONS, 2, 0, 1, 0, 1, 0, 1\n", "") + """NODE, 9, 1.0, 0.0, 0.0
ELEM, 3, 9, 3, 1, 0.0
CONS, 9, 1, 1, 1, 1, 1, 1
EJNT, 11, 0.0, , 5.0,
EJNT, 13, 0.0, , ,
PLOD, 5, 0, 0.0, 0.0, -2.0, 0.0, 0.0, 0.0
"""
HINGED_CLASSES = [_class("posts", "column", [1, 2, 3]), _class("G1", "beam", [11, 12, 13, 14, 15])]


# A mono-pitch roof: two rafters (x = 0 and 2) rising from y = 0 to the eaves beyond the far wall at y = 5.
ROOF = """NODE, 1, 0.0, 0.0, 0.0
NODE, 2, 2.0, 0.0, 0.0
NODE, 3, 0.0, 0.0, 3.0
NODE, 4, 2.0, 0.0, 3.0
NODE, 5, 0.0, 2.5, 3.5
NODE, 6, 2.0, 2.5, 3.5
NODE, 7, 0.0, 5.0, 4.0
NODE, 8, 2.0, 5.0, 4.0
NODE, 9, 1.0, 5.0, 4.0
NODE, 10, 0.0, 2.5, 0.0
NODE, 12, 2.0, 2.5, 0.0
NODE, 13, 0.0, 2.5, 1.5
NODE, 14, 2.0, 2.5, 1.5
ELEM, 1, 1, 3, 1, 0.0
ELEM, 2, 2, 4, 1, 0.0
ELEM, 3, 10, 13, 1, 0.0
ELEM, 4, 12, 14, 1, 0.0
ELEM, 5, 13, 5, 1, 0.0
ELEM, 6, 14, 6, 1, 0.0
ELEM, 11, 3, 5, 2, 0.0
ELEM, 12, 5, 7, 2, 0.0
ELEM, 13, 4, 6, 2, 0.0
ELEM, 14, 6, 8, 2, 0.0
ELEM, 21, 5, 6, 2, 0.0
ELEM, 22, 7, 9, 2, 0.0
ELEM, 23, 9, 8, 2, 0.0
ELEM, 31, 3, 4, 2, 0.0
ELEM, 41, 13, 14, 2, 0.0
CONS, 1, 1, 1, 1, 1, 1, 1
CONS, 2, 1, 1, 1, 1, 1, 1
CONS, 10, 1, 1, 1, 1, 1, 1
CONS, 12, 1, 1, 1, 1, 1, 1
PLOD, 9, 0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0
"""
ROOF_CLASSES = [
    _class("posts", "column", [1, 2, 3, 4, 5, 6]),
    _class("roof", "beam", [11, 12, 13, 14, 21, 22, 23, 31, 41]),
]


class TestFigures(unittest.TestCase):

    def test_one_label_per_straight_run(self):
        from stb_reports.calc_book.figures import representative_members

        mdl = _solve(SPAN_BEAM)
        beams = [mdl.FindElemFromEid(i) for i in (11, 12, 13, 14, 15)]
        posts = [mdl.FindElemFromEid(i) for i in (1, 2)]
        chosen = representative_members(beams + posts)
        self.assertEqual(sum(1 for e in beams if id(e) in chosen), 1)
        self.assertEqual(sum(1 for e in posts if id(e) in chosen), 2)
        self.assertIn(id(mdl.FindElemFromEid(13)), chosen)       # the one at the middle of the 5 m run

    def test_frames_can_be_chosen(self):
        from stb_reports.calc_book.figures import elevation_views

        mdl = _solve(FRAME)
        every = _project(FRAME_CLASSES, {"load_cases": [0, 1]}, stories=FRAME_STORIES)
        ctx = build_context(mdl, every, program_version="9.9")
        names = [name for _y, name in ctx.naming.y_grids] + [name for _x, name in ctx.naming.x_grids]
        self.assertGreater(len(elevation_views(ctx)), 1)
        chosen = _project(FRAME_CLASSES, {"load_cases": [0, 1]}, stories=FRAME_STORIES,
                          report={"figures": {"elevation_frames": [names[0]]}})
        self.assertEqual(len(elevation_views(build_context(mdl, chosen, program_version="9.9"))), 1)

    def test_roof_plane_plan_shows_its_horizontal_members(self):
        from stb_reports.calc_book.figures import plan_views

        mdl = _solve(ROOF)
        project = _project(ROOF_CLASSES, stories=[{"name": "1", "elevation": 0.0, "height": 3.0}])
        views = {v.title: v for v in plan_views(build_context(mdl, project, program_version="9.9"))}
        roof = next(v for title, v in views.items() if title.startswith("屋根面"))
        # Rafters 11-14, the header between them at mid-slope (21), the trimmer at the eaves (22, 23:
        # split at a node no rafter meets), and the level-3 beam that joins the rafter feet (31).
        self.assertEqual(sorted(e.id for e in roof.members), [11, 12, 13, 14, 21, 22, 23, 31])
        self.assertAlmostEqual(max(n.y for n in roof.nodes), 5.0)        # out to the eaves
        # A horizontal member on no level and off the roof plane is still shown somewhere.
        self.assertEqual([e.id for e in views["層の高さにない梁"].members], [41])

    def test_hinges_inside_a_run_are_marked(self):
        from stb_reports.calc_book.figures import elevation_views, member_hinges, plan_chapter, plan_views

        mdl = _solve(HINGED)

        def hinges(view_of, **figures):
            project = _project(HINGED_CLASSES, report={"figures": figures})
            ctx = build_context(mdl, project, program_version="9.9")
            view = next(v for v in view_of(ctx) if any(e.id == 13 for e in v.members))
            return ctx, sorted((h.element.id, h.at_start, h.pinned) for h in member_hinges(ctx, view))

        # 13 starts with a pin at the splice (12 runs on). 11 starts with a pin on the end post
        # (nothing runs on) and ends in a 5 kNm/rad spring where 12 runs on: semi-rigid.
        ctx, inline = hinges(plan_views)
        self.assertEqual(inline, [(11, False, False), (13, True, True)])
        self.assertEqual(hinges(plan_views, hinges="all")[1], [(11, False, False), (11, True, True), (13, True, True)])
        self.assertEqual(hinges(plan_views, hinges="none")[1], [])
        self.assertEqual(hinges(plan_views, hinge_spring_max=10.0)[1], [(11, False, True), (13, True, True)])
        self.assertEqual(hinges(elevation_views)[1], inline)     # the same release, seen in the frame
        with self.assertRaises(ProjectSchemaError):
            _project(HINGED_CLASSES, report={"figures": {"hinges": "some"}})

        from reportlab.pdfgen.canvas import Canvas
        from stb_reports.calc_book.render_pdf import register_fonts

        register_fonts()

        class Recorder(Canvas):
            circles = 0

            def circle(self, *args, **kwargs):
                Recorder.circles += 1
                return Canvas.circle(self, *args, **kwargs)

        for figure in plan_chapter(ctx):
            if hasattr(figure, "draw"):
                figure.draw(Recorder(io.BytesIO()), 480.0, 330.0)
        # Two marks on the beam's plan (the semi-rigid one has a dot inside) and two in the legend.
        self.assertEqual(Recorder.circles, 6)


# --- 15. design period -------------------------------------------------------------

class TestDesignPeriod(unittest.TestCase):

    def test_text_names_the_source_of_t_and_h(self):
        from stb_loads.seismic import design_period_text

        project = _project(FRAME_CLASSES, stories=FRAME_STORIES)
        seismic = project.load_conditions.seismic
        auto = design_period_text(seismic, project.stories)
        self.assertIn("略算", auto)
        self.assertIn("5.600", auto)
        self.assertIn("階高の合計", auto)
        self.assertIn("{0:.4f}".format(0.02 * 5.6), auto)                    # structure unknown: α = 0
        wood = design_period_text(seismic, project.stories, "wood")
        self.assertIn("= {0:.4f} 秒".format(0.03 * 5.6), wood)               # wood: α = 1 without any input
        self.assertIn("構造種別による既定値", wood)
        self.assertNotIn("steel_ratio_alpha", wood)
        entered_zero = design_period_text(
            dataclasses.replace(seismic, steel_ratio_alpha=0.0), project.stories, "wood")
        self.assertIn("{0:.4f}".format(0.02 * 5.6), entered_zero)            # an entered value wins, with a caution
        self.assertIn("steel_ratio_alpha", entered_zero)
        entered = design_period_text(dataclasses.replace(seismic, height_m=6.3), project.stories)
        self.assertIn("6.300", entered)
        self.assertIn("入力値", entered)
        fixed = design_period_text(dataclasses.replace(seismic, design_period_s=0.25), project.stories)
        self.assertIn("0.2500", fixed)

    def test_alpha_default_follows_the_structure(self):
        from stb_loads.seismic import resolve_non_modal_rt
        from stb_project import resolve_seismic_alpha

        project = _project(FRAME_CLASSES, stories=FRAME_STORIES)
        seismic = project.load_conditions.seismic
        self.assertIsNone(seismic.steel_ratio_alpha)
        self.assertNotIn("steel_ratio_alpha", project.to_dict()["load_conditions"]["seismic"])
        self.assertEqual(resolve_seismic_alpha(seismic, "wood"), 1.0)
        self.assertEqual(resolve_seismic_alpha(seismic, "鉄骨造"), 1.0)
        self.assertEqual(resolve_seismic_alpha(seismic, "木造軸組構法"), 1.0)
        self.assertEqual(resolve_seismic_alpha(seismic, "rc"), 0.0)
        self.assertEqual(resolve_seismic_alpha(seismic, "鉄骨鉄筋コンクリート造"), 0.0)
        self.assertEqual(resolve_seismic_alpha(seismic, ""), 0.0)
        self.assertEqual(resolve_seismic_alpha(dataclasses.replace(seismic, steel_ratio_alpha=0.4), "wood"), 0.4)
        self.assertAlmostEqual(resolve_non_modal_rt(seismic, project.stories, [], "wood")[1], 0.03 * 5.6)
        self.assertAlmostEqual(resolve_non_modal_rt(seismic, project.stories, [], "rc")[1], 0.02 * 5.6)


# --- 16. scripting ----------------------------------------------------------------

class TestScripting(unittest.TestCase):

    def test_classes_solve_can_be_imported_first(self):
        code = "import classes.solve, stb_engine.run; print('ok')"
        done = subprocess.run([sys.executable, "-c", code], cwd=_STB_ROOT, capture_output=True, text=True)
        self.assertEqual(done.stdout.strip(), "ok", done.stderr)

    def test_end_forces_balance_the_load(self):
        from stb_engine.results import member_end_forces_global, support_reaction

        mdl = _solve(POSTS)
        e = mdl.FindElemFromEid(1)
        forces = member_end_forces_global(e)[:, 0]
        self.assertAlmostEqual(forces[2], 10000.0, delta=1.0)      # the support pushes the post up
        self.assertAlmostEqual(forces[8], -10000.0, delta=1.0)     # the loaded node pushes it down
        self.assertAlmostEqual(support_reaction(e.n0, 0)[2], forces[2], delta=1.0e-3)

    def test_unstable_model_can_be_solved_with_a_warning(self):
        # A loaded node on a hair-thin member: far softer than the rest, but not singular.
        body = POSTS + """SECT, 9, TINY, 1, 0, 0.06, 0.06
NODE, 9, 0.0, 0.0, 9.0
ELEM, 9, 9, 2, 9, 0.0
PLOD, 9, 0, 100.0, 0.0, 0.0, 0.0, 0.0, 0.0
"""
        path = os.path.join(tempfile.mkdtemp(dir=_TMP.name), "model.dat")
        with open(path, "w", encoding="utf-8") as f:
            f.write(HEADER + body)
        with self.assertRaises(StbSolveError):
            run_from_file(path)
        mdl, _txt = run_from_file(path, stability="warn")
        self.assertTrue(any("unstable or ill-conditioned" in w for w in mdl.input_warnings))
        self.assertIsNotNone(mdl.FindElemFromEid(1).forces)
        with self.assertRaises(ValueError):
            run_from_file(path, stability="ignore")


# --- 5, 11. wall quantity report ----------------------------------------------------

SAMPLE_PROJECT = os.path.join(_STB_ROOT, "data", "sample_wall_quantity_2f.project.json")
SAMPLE_DAT = os.path.join(_STB_ROOT, "data", "sample_wall_quantity_2f.dat")


def _wall_sample(change=None):
    project = load_project_file(SAMPLE_PROJECT)
    if change is not None:
        raw = project.to_dict()
        change(raw["wall_quantity"])
        source = project.source_path
        project = dataclasses.replace(validate_project_dict(raw), source_path=source)
    with open(SAMPLE_DAT, encoding="utf-8") as fh:
        mdl = parse_input(fh.read().splitlines())
    mdl.filepath = SAMPLE_DAT
    return mdl, project


def _report(change=None):
    mdl, project = _wall_sample(change)
    return build_wall_quantity_report(mdl, project, generated_at=datetime(2026, 12, 6))


def _too_large(wq):
    for story in wq["stories"]:
        story["floor_area_m2"] = 200.0


class TestWallQuantityFixes(unittest.TestCase):

    def test_applicability_is_part_of_the_overall_verdict(self):
        report = _report(_too_large)
        self.assertEqual(report.summary.applicability_status, "NG")
        self.assertEqual(report.summary.overall_status, "NG")
        self.assertIn("適用範囲（階数・延べ面積・高さ）", report.html)

    def test_structural_calculation_replaces_the_ng(self):
        def change(wq):
            _too_large(wq)
            wq["structural_calculation"] = True

        summary = _report(change).summary
        self.assertEqual(summary.applicability_status, "構造計算による")
        self.assertNotIn("NG", [row["status"] for row in summary.applicability])
        ok = _report().summary
        self.assertEqual(ok.applicability_status, "OK")
        self.assertEqual(ok.overall_status, "OK")

    def test_column_size_by_structural_calculation(self):
        def change(wq):
            wq["column_size"]["structural_calculation"] = True

        report = _report(change)
        self.assertIsNone(report.summary.column_size)
        self.assertTrue(report.summary.column_size_by_calculation)
        self.assertIn("第43条第1項ただし書", report.html)
        self.assertNotIn("未検討", report.html)
        self.assertEqual(report.status, "OK")

    def test_basis_texts_are_printed(self):
        def change(wq):
            wq["seismic"]["weight_basis"] = "荷重表_重量集計.pdf"
            wq["wind"]["area_basis"] = "立面図 A-301"

        html = _report(change).html
        self.assertIn("Σwi の根拠: 荷重表_重量集計.pdf", html)
        self.assertIn("見付面積の根拠: 立面図 A-301", html)

    def test_joint_plan_is_black_and_white_without_negative_n(self):
        from stb_reports.wall_quantity_figures import Circle, Label, Line, Polygon, n_value_plan_scene

        report = _report()
        columns = report.summary.n_values.columns
        story = columns[0].story
        here = [c for c in columns if c.story == story]
        self.assertTrue(any(c.n <= 0.0 for c in here) and any(c.n > 0.0 for c in here))
        scene = n_value_plan_scene(_wall_sample()[1], report.summary, story)
        colors = set()
        for item in scene.items:
            if isinstance(item, (Line, Label)):
                colors.add(item.color)
            elif isinstance(item, (Polygon, Circle)):
                colors.update(v for v in (item.stroke, item.fill) if v)
        self.assertEqual(colors - {"#000000", "#ffffff"}, set())
        texts = [item.text for item in scene.items if isinstance(item, Label)]
        self.assertEqual(sum(1 for t in texts if t.startswith("N=")), sum(1 for c in here if c.n > 0.0))
        self.assertFalse(any(t.startswith("N=-") or t == "N=0.00" for t in texts))
        self.assertEqual(sum(1 for t in texts if t == "(い)"), sum(1 for c in here if c.joint == "い"))

    def test_analysis_uplift_governs_when_larger(self):
        base = _report().summary.n_values.columns
        target = min(base, key=lambda c: c.required_kN)
        other = max(base, key=lambda c: c.required_kN)

        def change(wq):
            wq["columns"] = [c for c in wq["columns"]
                             if not (c["story"] in (target.story, other.story))]
            wq["columns"].append({"story": target.story, "x": target.x, "y": target.y, "uplift_kN": 12.0})
            wq["columns"].append({"story": other.story, "x": other.x, "y": other.y, "uplift_kN": 0.0})

        report = _report(change)
        columns = report.summary.n_values.columns
        raised = next(c for c in columns if (c.story, c.x, c.y) == (target.story, target.x, target.y))
        self.assertTrue(raised.governed_by_analysis)
        self.assertEqual((raised.joint, raised.required_kN), ("と", 15.0))     # the lightest joint over 12 kN
        kept = next(c for c in columns if (c.story, c.x, c.y) == (other.story, other.x, other.y))
        self.assertFalse(kept.governed_by_analysis)
        self.assertEqual(kept.analysis_uplift_kN, 0.0)
        self.assertIn("解析の引抜き (kN)", report.html)

    def test_attachments_are_appended_to_the_pdf(self):
        from pypdf import PdfReader
        from reportlab.pdfgen import canvas

        from stb_reports import generate_wall_quantity_report

        with tempfile.TemporaryDirectory() as tmp:
            extra = os.path.join(tmp, "note.pdf")
            c = canvas.Canvas(extra)
            c.drawString(100, 100, "x")
            c.showPage()
            c.save()
            raw = load_project_file(SAMPLE_PROJECT).to_dict()
            raw["model"]["dat"] = SAMPLE_DAT
            project_path = os.path.join(tmp, "w.project.json")
            import json

            plain = os.path.join(tmp, "plain.pdf")
            with open(project_path, "w", encoding="utf-8") as fh:
                json.dump(raw, fh, ensure_ascii=False)
            generate_wall_quantity_report(project_path, plain)
            raw["wall_quantity"]["attachments"] = ["note.pdf"]
            with open(project_path, "w", encoding="utf-8") as fh:
                json.dump(raw, fh, ensure_ascii=False)
            joined = os.path.join(tmp, "joined.pdf")
            generate_wall_quantity_report(project_path, joined)
            self.assertEqual(len(PdfReader(joined).pages), len(PdfReader(plain).pages) + 1)


if __name__ == "__main__":
    unittest.main()
