"""Allowable-stress check for steel tube members (CHS and RHS).

Allowable stresses follow 建築基準法施行令第90条・平成13年国土交通省告示第1024号
and the 鋼構造許容応力度設計規準, from the design strength F:

* tension, bending   ft = fb = F / 1.5   (closed sections do not buckle laterally)
* shear              fs = F / (1.5 * sqrt(3))
* compression        Λ = sqrt(π²E / 0.6F)
                     λ ≤ Λ:  fc = (1 − 0.4(λ/Λ)²) F / ν,   ν = 3/2 + (2/3)(λ/Λ)²
                     λ > Λ:  fc = 0.277 F / (λ/Λ)²
* short term         1.5 times the long-term values

Combined check: σc/fc + σb/fb ≤ 1 in compression, (σt + σb)/ft ≤ 1 in tension.
A circular tube uses the resultant of My and Mz; a rectangular tube adds the
two bending terms.

The results reuse the wood check's result classes so the report lays both out
the same way. Units are the solver's (N, m, Pa) unless a name says otherwise.
"""

from dataclasses import dataclass
import math
from typing import Optional

from stb_checks.wood_standard import (
    LONG_TERM,
    LONG_TERM_SNOW,
    SHORT_TERM,
    SHORT_TERM_SNOW,
    DURATION_ORDER,
    STRESS_UNIT,
    WoodDurationResult,
    WoodStandardElement,
)

SECTION_TYPE_CHS = 3
SECTION_TYPE_RHS = 4
SUPPORTED_SECTION_TYPES = (SECTION_TYPE_CHS, SECTION_TYPE_RHS)

# Steel has one long-term and one short-term allowable; snow uses the same two.
DURATION_FACTORS = {
    LONG_TERM: 1.0,
    LONG_TERM_SNOW: 1.0,
    SHORT_TERM_SNOW: 1.5,
    SHORT_TERM: 1.5,
}
SAFETY_FACTOR = 1.5
COLUMN_SLENDERNESS_LIMIT = 200.0
MEMBER_SLENDERNESS_LIMIT = 250.0

MESSAGE_SLENDERNESS = "細長比が制限値を超えています"
MESSAGE_WIDTH_THICKNESS = "幅厚比（径厚比）が制限値を超えています"


@dataclass(frozen=True)
class SteelSectionProperties:
    """Named like WoodSectionProperties where the report reads the same value."""

    area: float
    section_modulus_y: float
    section_modulus_z: float
    shear_area_y: float
    shear_area_z: float
    radius_y: float
    radius_z: float
    buckling_length_y: float
    buckling_length_z: float
    slenderness_y: float
    slenderness_z: float
    critical_slenderness: float      # Λ
    design_strength: float           # F (Pa)
    allowable_compression: float     # long-term fc at the governing slenderness (Pa)
    width_thickness: float
    width_thickness_limit: float
    is_circular: bool
    lateral_ck: Optional[float] = None
    lateral_cs: Optional[float] = None
    lateral_cb: float = 1.0
    lateral_length: Optional[float] = None

    @property
    def slenderness(self):
        return max(self.slenderness_y, self.slenderness_z)

    @property
    def eta(self):
        """fc / ft: the share of the tension allowable left after buckling."""

        return self.allowable_compression / (self.design_strength / SAFETY_FACTOR)


def is_supported_section(section):
    return section.type in SUPPORTED_SECTION_TYPES


def critical_slenderness(young, design_strength):
    return math.sqrt(math.pi ** 2 * young / (0.6 * design_strength))


def allowable_compression(design_strength, slenderness, limit):
    """Long-term allowable compressive stress for a slenderness ratio."""

    ratio = slenderness / limit
    if ratio <= 1.0:
        safety = 1.5 + (2.0 / 3.0) * ratio * ratio
        return (1.0 - 0.4 * ratio * ratio) * design_strength / safety
    return 0.277 * design_strength / (ratio * ratio)


def _width_thickness(section, young, design_strength):
    """(ratio, limit): D/t for a circular tube, the flat width over t for a rectangular one."""

    if section.type == SECTION_TYPE_CHS:
        diameter, thickness = float(section.dims[0]), float(section.dims[1])
        return diameter / thickness, 0.114 * young / design_strength
    height, width, web, flange = (float(d) for d in section.dims[:4])
    ratio = max((height - 2.0 * flange) / web, (width - 2.0 * web) / flange)
    return ratio, 1.6 * math.sqrt(young / design_strength)


def section_properties(e, design_strength, condition):
    section = e.sec
    young = section.mat.E
    radius_y = math.sqrt(section.Iy / section.A)
    radius_z = math.sqrt(section.Iz / section.A)
    length_y = condition.buckling_factor_y * e.len
    length_z = condition.buckling_factor_z * e.len
    slenderness_y = length_y / radius_y
    slenderness_z = length_z / radius_z
    limit = critical_slenderness(young, design_strength)
    ratio, ratio_limit = _width_thickness(section, young, design_strength)
    return SteelSectionProperties(
        area=section.A,
        section_modulus_y=section.Wy,
        section_modulus_z=section.Wz,
        shear_area_y=section.Asy,
        shear_area_z=section.Asz,
        radius_y=radius_y,
        radius_z=radius_z,
        buckling_length_y=length_y,
        buckling_length_z=length_z,
        slenderness_y=slenderness_y,
        slenderness_z=slenderness_z,
        critical_slenderness=limit,
        design_strength=design_strength,
        allowable_compression=allowable_compression(design_strength, max(slenderness_y, slenderness_z), limit),
        width_thickness=ratio,
        width_thickness_limit=ratio_limit,
        is_circular=section.type == SECTION_TYPE_CHS,
    )


def check_element(e, design_strength_n_mm2, condition, kind, load_cases, load_case_indices, durations):
    """Check one tube member over the load cases; the worst result per duration is kept."""

    props = section_properties(e, design_strength_n_mm2 * STRESS_UNIT, condition)
    worst = {}
    for load_case in load_cases:
        result = _check_load_case(e, props, kind, load_case, load_case_indices[load_case], durations[load_case])
        current = worst.get(result.duration)
        if current is None or result.ratio > current.ratio:
            worst[result.duration] = result
    results = tuple(worst[d] for d in DURATION_ORDER if d in worst)
    return WoodStandardElement(
        properties=props,
        results=results,
        governing=max(results, key=lambda r: r.ratio),
        messages=_section_messages(props, kind),
    )


def _section_messages(props, kind):
    messages = []
    limit = COLUMN_SLENDERNESS_LIMIT if kind == "column" else MEMBER_SLENDERNESS_LIMIT
    if props.slenderness > limit:
        messages.append(MESSAGE_SLENDERNESS)
    if props.width_thickness > props.width_thickness_limit:
        messages.append(MESSAGE_WIDTH_THICKNESS)
    return tuple(messages)


def _check_load_case(e, props, kind, load_case, clc, duration):
    forces = e.forces[:, clc]
    factor = DURATION_FACTORS[duration]
    ft = props.design_strength / SAFETY_FACTOR * factor
    fb = ft
    fs = ft / math.sqrt(3.0)
    fc = props.allowable_compression * factor

    locations = (
        ("i", float(forces[0]), float(forces[4]), float(forces[5])),
        ("mid", 0.5 * (float(forces[0]) + float(forces[6])), float(forces[12]), float(forces[13])),
        ("j", float(forces[6]), float(forces[10]), float(forces[11])),
    )
    best = None
    for location, axial, moment_y, moment_z in locations:
        sigma_n = abs(axial) / props.area
        if kind == "brace":
            sigma_by = sigma_bz = 0.0
        elif props.is_circular:
            sigma_by = math.hypot(moment_y, moment_z) / props.section_modulus_y
            sigma_bz = 0.0
        else:
            sigma_by = abs(moment_y) / props.section_modulus_y
            sigma_bz = abs(moment_z) / props.section_modulus_z
        axial_ratio = sigma_n / ft if axial > 0.0 else sigma_n / fc
        bending_ratio = (sigma_by + sigma_bz) / fb
        total = axial_ratio + bending_ratio
        if best is None or total > best[0]:
            best = (total, location, axial, moment_y, moment_z, axial_ratio, bending_ratio, sigma_n, sigma_by, sigma_bz)
    total, location, axial, moment_y, moment_z, axial_ratio, bending_ratio, sigma_n, sigma_by, sigma_bz = best

    shear_y = max(abs(float(forces[1])), abs(float(forces[7])))
    shear_z = max(abs(float(forces[2])), abs(float(forces[8])))
    if props.is_circular:
        shear = math.hypot(shear_y, shear_z)
        tau = shear / props.shear_area_y
    else:
        shear = max(shear_y, shear_z)
        tau = max(shear_y / props.shear_area_y, shear_z / props.shear_area_z)
    shear_ratio = tau / fs

    return WoodDurationResult(
        duration=duration,
        load_case=load_case,
        location=location,
        axial=axial,
        moment_y=moment_y,
        moment_z=moment_z,
        shear=shear,
        allowable_compression=fc,
        allowable_tension=ft,
        allowable_bending_y=fb,
        allowable_bending_z=fb,
        allowable_shear=fs,
        allowable_bearing=0.0,
        sigma_n=sigma_n,
        sigma_by=sigma_by,
        sigma_bz=sigma_bz,
        tau=tau,
        sigma_cv=0.0,
        axial_ratio=axial_ratio,
        bending_ratio=bending_ratio,
        combined_stress_ratio=total,
        shear_ratio=shear_ratio,
        bearing_ratio=0.0,
        deflection=None,
        deflection_ratio=None,
        ratio=max(total, shear_ratio),
    )
