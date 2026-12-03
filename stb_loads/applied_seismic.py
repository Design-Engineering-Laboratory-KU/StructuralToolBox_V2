"""Seismic loads as the analysis applies them: the load cases of the seismic directions.

The totals come from the solver's own load matrix, so every load kind (PLOD,
DLOD, ELOD, ALOD, ...) is counted exactly as in the analysis.
"""

from dataclasses import dataclass
from typing import List, Tuple

from stb_loads.load_cases import resolve_seismic_directions

LEVEL_ROUND = 3          # group nodes by z to the millimetre
SMALL_FORCE_KN = 1.0e-6


@dataclass(frozen=True)
class AppliedLevel:
    z: float
    fi_kN: float          # horizontal load on the nodes at this level
    cumulative_kN: float  # this level and every level above it


@dataclass(frozen=True)
class AppliedSeismicCase:
    load_case: int
    name: str
    axis: str
    sign: int
    levels: Tuple[AppliedLevel, ...]   # top to bottom

    @property
    def total_kN(self) -> float:
        return sum(level.fi_kN for level in self.levels)


def summarize_applied_seismic_loads(mdl, project) -> Tuple[List[AppliedSeismicCase], List[str]]:
    """Return the horizontal loads of each seismic direction load case, by node level."""

    from stb_loads.equilibrium import _lc_column, _load_matrix_kN

    seismic = project.load_conditions.seismic if project is not None else None
    directions, warnings = resolve_seismic_directions(mdl, seismic.directions if seismic is not None else ())
    if not directions:
        return [], warnings
    lm, ndof = _load_matrix_kN(mdl)
    cases = []
    for d in directions:
        col = _lc_column(mdl, d.load_case)
        if col is None:
            warnings.append("Seismic load case LC{0} ({1}) is not in the model.".format(d.load_case, d.name))
            continue
        dof = 0 if d.axis == "x" else 1
        by_z = {}
        for n in mdl.nds:
            value = float(lm[n.cid * ndof + dof, col])
            if abs(value) > SMALL_FORCE_KN:
                z = round(float(n.z), LEVEL_ROUND)
                by_z[z] = by_z.get(z, 0.0) + value
        levels = []
        cumulative = 0.0
        for z in sorted(by_z, reverse=True):
            cumulative += by_z[z]
            levels.append(AppliedLevel(z=z, fi_kN=by_z[z], cumulative_kN=cumulative))
        cases.append(AppliedSeismicCase(
            load_case=int(d.load_case), name=str(d.name), axis=d.axis, sign=int(d.sign), levels=tuple(levels),
        ))
    return cases, warnings


# ---------------------------------------------------------------------------
# Report text and tables, shared by the calculation book (PDF) and the HTML draft

MISMATCH_RATIO = 0.005
MISMATCH_KN = 0.01
APPLIED_TABLE_TITLE = "解析に用いた地震用荷重（入力データの荷重ケースの集計）"
APPLIED_TABLE_NOTE = ("Fi はそのレベルの節点に作用する水平荷重の合計、ΣFi はそのレベル以上の合計。"
                      "合計が基底せん断力 Q1 に当たる。")
DESIGN_TABLE_TITLE = "設計用地震力（設計者の入力値）"
NO_CASES_TEXT = "地震用の荷重ケース（load_conditions.seismic.directions または LNME TYPE 6）が見つからない。"


def _num(value, places=2):
    if value is None:
        return "-"
    text = "{0:,.{1}f}".format(float(value), places)
    return text[1:] if text.startswith("-") and float(value) == 0.0 else text


def case_label(case) -> str:
    return "LC{0}（{1}）".format(case.load_case, case.name)


def direct_dat_sentence(applied) -> str:
    cases = "・".join(case_label(c) for c in applied) or "地震用の荷重ケース"
    return ("地震力は、入力データの荷重ケース " + cases + " に直接与えた荷重による。"
            "ツールの Ai 分布による荷重は用いていない。")


def reference_text(result) -> str:
    return ("参考：ツールの重量集計による Ai 分布では ΣWi = {0} kN、Q1 = {1} kN となる。"
            "この値は解析・検定には用いていない。").format(_num(result.total_weight_kN), _num(result.q1_kN))


def mismatch_text(result, applied) -> str:
    """A caution when the Ai table of the tool differs from the loads of the analysis; "" when they agree."""

    if result is None or not applied:
        return ""
    q1 = result.q1_kN
    differing = [c for c in applied if abs(abs(c.total_kN) - q1) > max(MISMATCH_KN, q1 * MISMATCH_RATIO)]
    if not differing:
        return ""
    totals = "、".join("{0} の合計 {1} kN".format(case_label(c), _num(abs(c.total_kN))) for c in differing)
    return ("注：上の Ai 分布の表はツールの算定値（Q1 = {0} kN）で、解析に用いた地震用荷重（{1}）と一致しない。"
            "設計用の地震力は「{2}」の表による。").format(_num(q1), totals, APPLIED_TABLE_TITLE)


def design_value_table(seismic):
    """(headers, rows) of load_conditions.seismic.design_values, or None."""

    if not seismic.design_values:
        return None
    rows = [(v.story, _num(v.weight_kN), _num(v.ai, 3), _num(v.shear_kN)) for v in seismic.design_values]
    return ("階", "Wi (kN)", "Ai", "Qi (kN)"), rows


def applied_table(applied, level_name=None):
    """(headers, rows) of the applied seismic loads: one row per level, top to bottom, then the totals."""

    zs = sorted({level.z for c in applied for level in c.levels}, reverse=True)
    headers = ["Z (m)", "レベル"]
    for c in applied:
        headers.extend([case_label(c) + " Fi (kN)", case_label(c) + " ΣFi (kN)"])
    rows = []
    for z in zs:
        name = level_name(z) if level_name is not None else ""
        row = [_num(z, 3), name or "-"]
        for c in applied:
            found = [lv for lv in c.levels if lv.z == z]
            row.append(_num(found[0].fi_kN) if found else "-")
            row.append(_num(found[0].cumulative_kN) if found else "-")
        rows.append(row)
    total = ["合計", ""]
    for c in applied:
        total.extend([_num(c.total_kN), ""])
    rows.append(total)
    return tuple(headers), rows
