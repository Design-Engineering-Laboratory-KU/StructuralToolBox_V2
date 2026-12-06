"""Japanese wording of the warnings the check modules emit in English.

The checks keep their English messages (the GUI and the tests read them); a
report with ``report.language == "ja"`` passes them through ``localize``.
A message with no entry here is returned unchanged.
"""

import re

_NUM = r"(-?[\d.]+)"

_PATTERNS = (
    # stb_checks.wood
    (r"Project building\.structure is not wood; wood checks were still evaluated\.",
     "building.structure が wood ではありませんが、木造部材の検定を行いました。"),
    (r"Member class (.+) references missing element (\d+)\.",
     r"部材分類 \1 が、モデルにない部材 \2 を参照しています。"),
    (r"Member class (.+) references missing elements: (.+)",
     r"部材分類 \1 が、モデルにない部材を参照しています: \2"),
    (r"Element (\d+) has no solved forces and was skipped\.",
     r"部材 \1 は解析結果の応力がないため、検定を省きました。"),
    (r"No beam, column, or brace member classes were available for wood checks\.",
     "検定の対象になる梁・柱・筋かいの部材分類がありません。"),
    (r"Load case (\d+) has no duration; long-term allowables were used\.",
     r"荷重ケース \1 は荷重継続期間の指定がないため、長期の許容応力度で検定しました。"),
    (r"Element (\d+): material (.+) has no base strengths and was not checked\.",
     r"部材 \1: 材料 \2 の基準強度が未設定のため、検定していません。"),
    (r"Element (\d+): only rectangular sections are supported and it was not checked\.",
     r"部材 \1: 矩形・鋼管以外の断面は未対応のため、検定していません。"),
    (r"Element (\d+): bearing material (.+) has no base strengths; the column's own was used\.",
     r"部材 \1: めり込みを受ける材 \2 の基準強度が未設定のため、柱の材の値を使いました。"),
    (r"No wood check load_cases were specified; all analysis load cases were checked\.",
     "検定用の荷重ケース（design_checks.wood.load_cases）が未指定のため、すべての荷重ケースで検定しました。"),
    (r"Wood check load case (\d+) is not in the solved model\.",
     r"検定用の荷重ケース \1 が解析モデルにありません。"),
    (r"No requested wood check load cases were available; all analysis load cases were checked\.",
     "指定した検定用の荷重ケースがモデルにないため、すべての荷重ケースで検定しました。"),
    (r"Element (\d+) has no configured wood allowables and material Fy is zero\.",
     r"部材 \1: 許容応力度が未設定で、材料の Fy も 0 です。"),
    (r"Wood allowables are incomplete; element (\d+) used material Fy with shear=0\.1\*Fy\.",
     r"許容応力度の設定が不足しているため、部材 \1 は材料の Fy（せん断は 0.1Fy）で検定しました。"),
    (r"WOOD_RATED_WALL (\d+) has non-positive Qa\.", r"耐力壁 \1 の許容せん断耐力 Qa が 0 以下です。"),
    (r"WOOD_RATED_WALL (\d+) has SHEAR_PANEL model but no panel object\.",
     r"耐力壁 \1 はせん断パネルの指定ですが、パネルが生成されていません。"),
    (r"WOOD_RATED_WALL (\d+) has no SHEAR_PANEL record\.", r"耐力壁 \1 のせん断パネルがありません。"),
    (r"WOOD_RATED_WALL (\d+) has no WALL_ELEMENT record\.", r"耐力壁 \1 の壁エレメントがありません。"),
    (r"WOOD_RATED_WALL (\d+) has no generated equivalent braces\.", r"耐力壁 \1 の等価ブレースが生成されていません。"),
    (r"Diaphragm (\d+) \((.*)\) has no floor multiplier and was not checked\.",
     r"床 \1（\2）は床倍率が未設定のため、検定していません。"),
    (r"Joint check skipped: element (\d+) has no solved forces\.",
     r"部材 \1 は解析結果の応力がないため、接合部の検定を省きました。"),
    # stb_practice
    (r"No stories are defined in project\.json\.", "project.json に階（stories）が定義されていません。"),
    (r"No vertical lateral members were available for structural indices\.",
     "層間変形角・偏心率の算定に使える鉛直部材がありません。"),
    (r"No X/Y lateral load cases were available for structural indices\.",
     "層間変形角・偏心率の算定に使える X・Y 方向の水平荷重ケースがありません。"),
    (r"Seismic direction (.+) references missing LC (\d+)\.", r"地震力の方向 \1 が、モデルにない荷重ケース \2 を参照しています。"),
    (r"No seismic directions were defined; lateral cases were inferred from DLOD/LNME\.",
     "地震力の方向（seismic.directions）が未定義のため、水平荷重ケースを DLOD・LNME から推定しました。"),
    (r"No lateral member classes were defined; vertical members were used as lateral members\.",
     "水平抵抗要素の部材分類がないため、鉛直部材をすべて対象にしました。"),
    (r"No lateral member class was defined; vertical members were used as rigidity sources\.",
     "水平抵抗要素の部材分類がないため、鉛直部材を剛性の算定に使いました。"),
    (r"Lateral member class references missing element (\d+)\.", r"水平抵抗要素の部材分類が、モデルにない部材 \1 を参照しています。"),
    (r"Story drift: (\d+) member\(s\) run through a floor level and were left out \(elements (.+)\)\.",
     r"層間変形角: 階をまたぐ部材 \1 本は対象から外しました（部材 \2）。"),
    (r"Story (.+) ([XY]) LC(\d+) drift angle exceeds 1/" + _NUM + r"\.",
     r"\1階 \2方向 荷重ケース \3 の層間変形角が 1/\4 を超えています。"),
    (r"Story (.+) ([XY]) LC(\d+) rigidity ratio is below 0\.6\.", r"\1階 \2方向 荷重ケース \3 の剛性率が 0.6 を下回っています。"),
    (r"Story (.+) Re([xy]) exceeds 0\.15\.", r"\1階の偏心率 Re\2 が 0.15 を超えています。"),
    (r"No positive member self-weight was available for center of mass\.", "重心の算定に使える部材自重がありません。"),
    (r"No ([XY])-direction lateral stiffness source was available for center of rigidity\.",
     r"剛心の算定に使える \1方向の水平剛性がありません。"),
    # stb_checks.foundation
    (r"Some supports are not at the foundation level and were ignored\.", "基礎レベルにない支点は、基礎の検討から除きました。"),
    (r"Supports outside every foundation panel were not counted in panel pressures: nodes (.+)",
     r"どの耐圧版にも入らない支点は、接地圧に算入していません: 節点 \1"),
    (r"No long-term load case; overturning was not checked\.", "長期の荷重ケースがないため、転倒は検討していません。"),
    (r"foundation\.first_floor_height and embedment_depth are 0; overturning excludes the foundation depth\.",
     "foundation.first_floor_height と embedment_depth が 0 のため、転倒モーメントに基礎の深さを含めていません。"),
    # stb_loads
    (r"Seismic load case LC(\d+) \((.*)\) is not in the model\.", r"地震用の荷重ケース \1（\2）がモデルにありません。"),
    (r"Design period was non-positive; Rt defaults to 1\.0\.", "設計用一次固有周期が 0 以下のため、Rt を 1.0 としました。"),
    (r"Rt was non-positive; 1\.0 was applied\.", "Rt が 0 以下のため、1.0 としました。"),
    # classes.solve
    (r"Model is unstable or ill-conditioned under load case\(s\) (\[.*?\]): weak stiffness mode detected "
     r"\(min eigenvalue=(\S+), relative=(\S+)\)\. Add lateral resistance/constraints or remove loads on the mechanism\.",
     r"荷重ケース \1 でモデルが不安定、または剛性が極端に小さいモードがあります（最小固有値 \2、相対値 \3）。"
     "水平抵抗要素・支点を追加するか、不安定な部分の荷重を外してください。"),
)

_COMPILED = tuple((re.compile("^" + pattern + "$"), text) for pattern, text in _PATTERNS)


def localize(message, language="ja"):
    """One warning in the report's language."""

    if language != "ja":
        return message
    for pattern, text in _COMPILED:
        if pattern.match(message):
            return pattern.sub(text, message)
    return message


def localize_all(messages, language="ja"):
    """The warnings in the report's language, without repeats."""

    return tuple(dict.fromkeys(localize(m, language) for m in messages))
