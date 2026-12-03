"""§4.6 地震力: the seismic loads the analysis applies, and load_conditions.seismic.method."""

import dataclasses
import os
import sys
import tempfile
import unittest

_STB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _STB_ROOT not in sys.path:
    sys.path.insert(0, _STB_ROOT)

from stb_engine import run_from_file
from stb_loads import compute_seismic_distribution
from stb_loads import applied_seismic as aps
from stb_project import ProjectSchemaError, SeismicDesignValue, load_project_file, validate_project_dict
from stb_reports.calc_book.chapters_general import _seismic_section
from stb_reports.calc_book.context import build_context
from stb_reports.calc_book.document import Table, Text

TWO_LEVELS = """MATE, 1, Wood, 12000, 800, 5.0, 3e-06, 0
SECT, 1, S, 1, 0, 120.0, 240.0
NODE, 1, 0.0, 0.0, 0.0
NODE, 2, 0.0, 0.0, 3.0
NODE, 3, 0.0, 0.0, 6.0
ELEM, 1, 1, 2, 1, 0.0
ELEM, 2, 2, 3, 1, 0.0
CONS, 1, 1, 1, 1, 1, 1, 1
LNME, 2, 6, EQX
PLOD, 2, 2, 10.0, 0.0, 0.0, 0.0, 0.0, 0.0
PLOD, 3, 2, 5.0, 0.0, 0.0, 0.0, 0.0, 0.0
"""


def _practice():
    project = load_project_file(os.path.join(_STB_ROOT, "data", "practice_wood_single_story.project.json"))
    mdl, _txt = run_from_file(os.path.join(_STB_ROOT, "data", project.dat_path))
    mdl.filepath = os.path.join(_STB_ROOT, "data", project.dat_path)
    return mdl, project


def _with_seismic(project, **changes):
    seismic = dataclasses.replace(project.load_conditions.seismic, **changes)
    return dataclasses.replace(project, load_conditions=dataclasses.replace(project.load_conditions, seismic=seismic))


def _texts(blocks):
    return [b.text for b in blocks if isinstance(b, Text)]


class TestAppliedSeismicLoads(unittest.TestCase):

    def test_levels_and_cumulative_shear(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "model.dat")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(TWO_LEVELS)
            mdl, _txt = run_from_file(path)
        cases, _warnings = aps.summarize_applied_seismic_loads(mdl, None)
        self.assertEqual(len(cases), 1)
        case = cases[0]
        self.assertEqual((case.load_case, case.axis), (2, "x"))
        self.assertEqual([lv.z for lv in case.levels], [6.0, 3.0])
        self.assertAlmostEqual(case.levels[0].fi_kN, 5.0, places=6)
        self.assertAlmostEqual(case.levels[1].cumulative_kN, 15.0, places=6)
        self.assertAlmostEqual(case.total_kN, 15.0, places=6)
        headers, rows = aps.applied_table(cases)
        self.assertEqual(headers[2], "LC2（EQX） Fi (kN)")
        self.assertEqual(rows[-1][0], "合計")
        self.assertEqual(rows[-1][2], "15.00")

    def test_tool_dlod_matches_the_ai_distribution(self):
        mdl, project = _practice()
        result = compute_seismic_distribution(mdl, project)
        cases, _warnings = aps.summarize_applied_seismic_loads(mdl, project)
        self.assertTrue(cases)
        for case in cases:
            self.assertAlmostEqual(abs(case.total_kN), result.q1_kN, delta=result.q1_kN * 0.005)
        self.assertEqual(aps.mismatch_text(result, cases), "")


class TestSeismicSection(unittest.TestCase):

    def setUp(self):
        self.mdl, self.project = _practice()

    def test_ai_distribution_section_ends_with_applied_loads(self):
        blocks = _seismic_section(build_context(self.mdl, self.project))
        tables = [b for b in blocks if isinstance(b, Table)]
        self.assertEqual(tables[-1].title, aps.APPLIED_TABLE_TITLE)
        self.assertFalse(any(t.startswith("注：") for t in _texts(blocks)))

    def test_mismatch_is_noted(self):
        result = compute_seismic_distribution(self.mdl, self.project)
        cases, _warnings = aps.summarize_applied_seismic_loads(self.mdl, self.project)
        doubled = [dataclasses.replace(c, levels=tuple(
            dataclasses.replace(lv, fi_kN=lv.fi_kN * 2.0) for lv in c.levels)) for c in cases]
        self.assertIn("一致しない", aps.mismatch_text(result, doubled))

    def test_direct_dat_quotes_ai_only_as_reference(self):
        project = _with_seismic(
            self.project, method="direct_dat", note="重量は壁量計算と同じ値とする。",
            design_values=(SeismicDesignValue("1", weight_kN=100.0, ai=1.0, shear_kN=20.0),),
        )
        blocks = _seismic_section(build_context(self.mdl, project))
        texts = _texts(blocks)
        self.assertTrue(texts[0].startswith("地震力は、入力データの荷重ケース LC2（EQX）・LC3（EQY）"))
        self.assertIn("重量は壁量計算と同じ値とする。", texts)
        self.assertTrue(texts[-1].startswith("参考：ツールの重量集計による Ai 分布"))
        titles = [b.title for b in blocks if isinstance(b, Table)]
        self.assertEqual(titles, [aps.DESIGN_TABLE_TITLE, aps.APPLIED_TABLE_TITLE])


class TestSeismicSchema(unittest.TestCase):

    def _raw(self, **seismic):
        with open(os.path.join(_STB_ROOT, "data", "practice_wood_single_story.project.json"), encoding="utf-8") as fh:
            import json
            raw = json.load(fh)
        raw["load_conditions"]["seismic"].update(seismic)
        return raw

    def test_method_note_and_design_values_round_trip(self):
        raw = self._raw(method="direct_dat", note="根拠", design_values=[{"story": "1", "shear_kN": 20.0}])
        project = validate_project_dict(raw)
        seismic = project.load_conditions.seismic
        self.assertTrue(seismic.is_direct_dat)
        self.assertEqual(seismic.design_values, (SeismicDesignValue("1", shear_kN=20.0),))
        again = validate_project_dict(project.to_dict()).load_conditions.seismic
        self.assertEqual(again, seismic)

    def test_unknown_method_is_rejected(self):
        with self.assertRaises(ProjectSchemaError):
            validate_project_dict(self._raw(method="manual"))


if __name__ == "__main__":
    unittest.main()
