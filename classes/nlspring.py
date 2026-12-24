"""Nonlinear springs: skeleton curves and the state of one spring.

A spring keeps the stiffness the model gives it up to the first force of its
skeleton curve, and follows the curve beyond. Three places in a model can
carry such a spring: the rotational springs at member ends (NLEJ), the axial
stiffness of a member (NLAX) and the shear spring of a rated wall (NLWW).

Units: forces in N or Nm, deformations in m or rad.
"""

import numpy as np

# Hysteresis rules (SKEL HYST).
HYST_ORIGIN_SLIP = 0     # unload at the initial stiffness, slide at zero force
HYST_SLIP = 1            # slip: reloading waits for the previous peak (timber)
HYST_BILINEAR = 2        # kinematic (Masing) rule on the skeleton (steel)
HYST_TAKEDA = 3          # degrading stiffness, peak oriented (reinforced concrete)
HYST_NAMES = {
    HYST_ORIGIN_SLIP: "elastic unloading",
    HYST_SLIP: "slip",
    HYST_BILINEAR: "bilinear (kinematic)",
    HYST_TAKEDA: "Takeda (degrading)",
}
# Takeda rule: the unloading stiffness falls with (peak / yield) ^ -index.
TAKEDA_UNLOAD_INDEX = 0.4

# Sides a skeleton acts on (SKEL SIDE).
SIDE_BOTH = 0
SIDE_POSITIVE = 1        # tension only, for an axial spring
SIDE_NEGATIVE = -1

# A member end that is rigid in the model gets this many times 6EI/L as the
# stiffness of its hinge before yielding.
RIGID_HINGE_FACTOR = 1.0e6

# A deformation counts as beyond a break point when it passes it by this ratio.
YIELD_TOL = 1.0e-9


class Skeleton:
    """A skeleton curve as read from a SKEL record.

    values: [F1, A2, F2, A3, ...]. The spring keeps its initial stiffness up
    to F1, then has A2 times the reference stiffness up to F2, then A3 times,
    and so on; the last ratio holds from there on. A negative ratio is a
    falling branch (the following force is then lower), which stops at zero
    force.
    """

    def __init__(self, _id, _name="", _hyst=HYST_ORIGIN_SLIP, _side=SIDE_BOTH, _values=()):

        self.id = int(_id)
        self.name = str(_name)
        self.hyst = int(_hyst)
        self.side = int(_side)
        values = [float(v) for v in _values]

        if self.hyst not in HYST_NAMES:
            raise ValueError("SKEL {0}: unknown HYST {1}".format(self.id, self.hyst))
        if self.side not in (SIDE_BOTH, SIDE_POSITIVE, SIDE_NEGATIVE):
            raise ValueError("SKEL {0}: SIDE must be 0, 1 or -1".format(self.id))
        if len(values) < 2 or len(values) % 2 != 0:
            raise ValueError(
                "SKEL {0}: give F1, A2[, F2, A3, ...] (a force, then the stiffness "
                "ratio beyond it)".format(self.id))

        self.forces = values[0::2]
        self.ratios = values[1::2]
        if not self.forces[0] > 0.0:
            raise ValueError("SKEL {0}: F1 must be positive".format(self.id))
        for i in range(1, len(self.forces)):
            rise = self.forces[i] - self.forces[i - 1]
            ratio = self.ratios[i - 1]
            if self.forces[i] < 0.0:
                raise ValueError("SKEL {0}: forces must not be negative".format(self.id))
            if rise == 0.0 or ratio == 0.0 or (rise > 0.0) != (ratio > 0.0):
                raise ValueError(
                    "SKEL {0}: F{1} cannot be reached from F{2} with stiffness ratio {3}"
                    .format(self.id, i + 1, i, ratio))

    def curve(self, _k0, _k_ref=None):
        """The curve of a spring with initial stiffness k0; the ratios refer to k_ref."""
        return SkeletonCurve(self, _k0, _k0 if _k_ref is None else _k_ref)


class SkeletonCurve:
    """One side of a skeleton curve in force and deformation."""

    def __init__(self, _skel, _k0, _k_ref):

        if not _k0 > 0.0 or not _k_ref > 0.0:
            raise ValueError("SKEL {0}: the spring has no stiffness".format(_skel.id))
        self.skel = _skel
        self.k0 = float(_k0)
        self.k_ref = float(_k_ref)

        # Break points (d, f) and the slope after each of them.
        d = _skel.forces[0] / self.k0
        self.d = [d]
        self.f = [_skel.forces[0]]
        self.slope = []
        for i, ratio in enumerate(_skel.ratios):
            slope = ratio * self.k_ref
            self.slope.append(slope)
            if i + 1 < len(_skel.forces):
                d = d + (_skel.forces[i + 1] - _skel.forces[i]) / slope
                self.d.append(d)
                self.f.append(_skel.forces[i + 1])
        self.d_yield = self.d[0]

        # A falling last branch ends at zero force.
        self.d_zero = None
        if self.slope[-1] < 0.0:
            self.d_zero = self.d[-1] - self.f[-1] / self.slope[-1]

    def value(self, _d):
        """(force, slope, segment) at deformation d >= 0; segment 0 is the initial one."""
        if _d <= self.d[0]:
            return self.k0 * _d, self.k0, 0
        seg = len(self.d)
        for i in range(1, len(self.d)):
            if _d <= self.d[i]:
                seg = i
                break
        if self.d_zero is not None and seg == len(self.d) and _d >= self.d_zero:
            return 0.0, 0.0, seg
        return self.f[seg - 1] + self.slope[seg - 1] * (_d - self.d[seg - 1]), self.slope[seg - 1], seg

    def segment(self, _d):
        """Number of break points passed at deformation d >= 0."""
        n = 0
        for d in self.d:
            if _d > d * (1.0 + YIELD_TOL):
                n += 1
        return n


class SpringState:
    """State of one nonlinear spring: committed point and largest deformations.

    force(d) evaluates a trial deformation without changing the state;
    commit(d) accepts it. Dropping a trial needs no action.

    Rule HYST 0: the spring unloads at its initial stiffness. The force never
    passes the skeleton of the side the deformation is on, and never changes
    sign on that side, so after unloading to zero force the spring slides
    back to the origin (and a tension-only spring goes slack in compression).
    """

    def __init__(self, _skel, _k0, _k_ref=None):
        self.skel = _skel
        self.curve = _skel.curve(_k0, _k_ref)
        self.k0 = float(_k0)
        self.pos = _skel.side in (SIDE_BOTH, SIDE_POSITIVE)
        self.neg = _skel.side in (SIDE_BOTH, SIDE_NEGATIVE)
        self.d = 0.0
        self.f = 0.0
        self.d_max = 0.0     # largest deformation reached on the positive side
        self.d_min = 0.0     # on the negative side (<= 0)

    def is_virgin(self):
        return self.d_max <= self.curve.d_yield and -self.d_min <= self.curve.d_yield

    def force(self, _d):
        """(force, tangent stiffness) at deformation d from the committed state."""
        trial = self.f + self.k0 * (_d - self.d)

        if _d > 0.0 and self.pos:
            upper, upper_slope, _ = self.curve.value(_d)
        else:
            upper, upper_slope = 0.0, 0.0
        if _d < 0.0 and self.neg:
            lower, lower_slope, _ = self.curve.value(-_d)
            lower = -lower
        else:
            lower, lower_slope = 0.0, 0.0

        if trial > upper:
            return upper, upper_slope
        if trial < lower:
            return lower, lower_slope
        return trial, self.k0

    def commit(self, _d):
        self.f, _ = self.force(_d)
        self.d = float(_d)
        self.d_max = max(self.d_max, self.d)
        self.d_min = min(self.d_min, self.d)

    def elastic_limit(self):
        """(lowest, highest) deformation that stays elastic from the virgin state."""
        dy = self.curve.d_yield
        return (-dy if self.neg else 0.0), (dy if self.pos else 0.0)

    def yield_deformation(self):
        """Deformation at the first force of the skeleton, by the reference stiffness.

        For a hinge at a rigid member end the reference is 6EI/L, so this is
        the end rotation of the member in double curvature at the yield moment.
        """
        return self.curve.f[0] / self.curve.k_ref

    def ductility(self):
        """Largest deformation reached over the yield deformation.

        Up to yield it is force / yield force. Beyond, the deformation past
        the yield point is measured against yield_deformation(), which makes
        it 1 + plastic rotation / yield rotation for a hinge at a rigid end.
        """
        reached = max(self.d_max, -self.d_min)
        dy = self.curve.d_yield
        if reached <= dy:
            return reached / dy
        return 1.0 + (reached - dy) / self.yield_deformation()

    def segment(self):
        """Number of break points of the skeleton passed so far."""
        reached = 0.0
        if self.pos:
            reached = max(reached, self.d_max)
        if self.neg:
            reached = max(reached, -self.d_min)
        return self.curve.segment(reached)

    def snapshot(self):
        return (self.d, self.f, self.d_max, self.d_min)

    def restore(self, _snap):
        self.d, self.f, self.d_max, self.d_min = _snap


def _both_sides(_skel, _rule):
    if _skel.side != SIDE_BOTH:
        raise ValueError("SKEL {0}: the {1} rule needs SIDE 0 (both sides)".format(_skel.id, _rule))


class SlipState(SpringState):
    """Rule HYST 1, slip.

    Each side remembers its peak on the skeleton. Below the peak the force is
    on the line of the initial stiffness through the peak, and zero where
    that line is below zero: after an excursion the spring carries nothing
    until the deformation comes back near the peak. Loading and unloading
    below the peak follow the same line, so a cycle inside the peaks absorbs
    no energy; energy is absorbed only while the peaks grow.
    """

    def _side(self, _x, _peak):
        fs, ks, _ = self.curve.value(_x)
        if _x >= _peak:
            return fs, ks
        fp, _, _ = self.curve.value(_peak)
        slack = _peak - fp / self.k0
        if _x <= slack:
            return 0.0, 0.0
        line = self.k0 * (_x - slack)
        if line < fs:
            return line, self.k0
        return fs, ks

    def force(self, _d):
        if _d > 0.0 and self.pos:
            return self._side(_d, self.d_max)
        if _d < 0.0 and self.neg:
            f, k = self._side(-_d, -self.d_min)
            return -f, k
        return 0.0, (self.k0 if _d == 0.0 and self.is_virgin() else 0.0)


class BilinearState(SpringState):
    """Rule HYST 2, kinematic hardening on a bilinear or multi-linear skeleton.

    The skeleton is split into elastic-perfectly-plastic springs in parallel
    (one for each break point) and an elastic one with the last slope. The
    first loading then follows the skeleton, and unloading and reloading
    follow the same curve at twice the scale (Masing's rule): the usual
    bilinear rule of steel, with the Bauschinger effect for more break points.
    """

    def __init__(self, _skel, _k0, _k_ref=None):
        SpringState.__init__(self, _skel, _k0, _k_ref)
        _both_sides(_skel, "bilinear")
        slopes = [self.k0] + list(self.curve.slope)
        for i in range(1, len(slopes)):
            if slopes[i] < 0.0 or slopes[i] > slopes[i - 1] * (1.0 + 1.0e-9):
                raise ValueError(
                    "SKEL {0}: the bilinear rule needs stiffness ratios that do not "
                    "rise and are not negative".format(_skel.id))
        self.k_last = slopes[-1]
        self.parts = []                      # (stiffness, yield deformation)
        for i, d in enumerate(self.curve.d):
            k = slopes[i] - slopes[i + 1]
            if k > 0.0:
                self.parts.append((k, d))
        self.q = [0.0] * len(self.parts)     # plastic deformation of each part

    def force(self, _d):
        f = self.k_last * _d
        kt = self.k_last
        for (k, dy), q in zip(self.parts, self.q):
            e = _d - q
            if e > dy:
                f += k * dy
            elif e < -dy:
                f -= k * dy
            else:
                f += k * e
                kt += k
        return f, kt

    def commit(self, _d):
        self.f, _ = self.force(_d)
        for i, (k, dy) in enumerate(self.parts):
            e = _d - self.q[i]
            if e > dy:
                self.q[i] = _d - dy
            elif e < -dy:
                self.q[i] = _d + dy
        self.d = float(_d)
        self.d_max = max(self.d_max, self.d)
        self.d_min = min(self.d_min, self.d)

    def snapshot(self):
        return (self.d, self.f, self.d_max, self.d_min, list(self.q))

    def restore(self, _snap):
        self.d, self.f, self.d_max, self.d_min, q = _snap
        self.q = list(q)


class TakedaState(SpringState):
    """Rule HYST 3, a Takeda-type rule for reinforced concrete.

    Skeleton: F1 is the cracking force, F2 the yield force (with F1 alone,
    cracking and yielding coincide).

      - Loading beyond the largest deformation of a side follows the skeleton.
      - Unloading goes down a line of stiffness
          (Fm + Fc) / (dm + dc)                         before yielding,
          (Fy + Fc) / (dy + dc) x (dm / dy) ^ -0.4      after,
        with (dm, Fm) the peak of that side.
      - From zero force, loading the other way aims at the peak of that side
        (its cracking point at first; its yield point once either side has
        yielded), then follows the skeleton.
      - Reloading after a partial unloading goes back up the unloading line
        to where the unloading began, and continues from there.
    """

    def __init__(self, _skel, _k0, _k_ref=None):
        SpringState.__init__(self, _skel, _k0, _k_ref)
        _both_sides(_skel, "Takeda")
        c = self.curve
        self.dc, self.fc = c.d[0], c.f[0]
        self.dy, self.fy = (c.d[1], c.f[1]) if len(c.d) > 1 else (c.d[0], c.f[0])
        self.xm = {1: 0.0, -1: 0.0}   # largest deformation on the skeleton, by side
        self.mode = "E"               # E elastic, S skeleton, R reloading line, U unloading line
        self.sigma = 1                # side of the branch the point is on
        self.k_line = self.k0         # slope of the R or U line
        self.A = None                 # (d, f, branch) where the unloading began

    def _peak(self, _s):
        return max(self.xm[_s], self.dc)

    def _target(self, _s):
        x = self._peak(_s)
        if max(self.xm[1], self.xm[-1]) > self.dy * (1.0 + YIELD_TOL):
            x = max(x, self.dy)
        return _s * x, _s * self.curve.value(x)[0]

    def _k_unload(self, _s):
        x = self._peak(_s)
        if x <= self.dy:
            k = (self.curve.value(x)[0] + self.fc) / (x + self.dc)
        else:
            k = (self.fy + self.fc) / (self.dy + self.dc) * (x / self.dy) ** (-TAKEDA_UNLOAD_INDEX)
        return min(k, self.k0)

    def _eval(self, _d):
        """(force, tangent, branch, side) at deformation d from the committed state."""
        c = self.curve
        if self.mode == "E":
            s = 1 if _d >= 0.0 else -1
            f, k, seg = c.value(abs(_d))
            return s * f, k, ("S" if seg > 0 else "E"), s

        s = 1 if _d >= self.d else -1
        sigma = self.sigma
        knots = []                      # (d, f, branch, side)
        if s == sigma:
            tail = sigma
            if self.mode == "U":
                knots.append((self.A[0], self.A[1], "B", sigma))
                if self.A[2] == "R":
                    knots.append(self._target(sigma) + ("R", sigma))
            elif self.mode == "R":
                knots.append(self._target(sigma) + ("R", sigma))
        else:
            tail = s
            if self.mode == "S":
                ku = self._k_unload(sigma)
            elif self.mode == "R":
                ku = max(self._k_unload(sigma), self.k_line)
            else:
                ku = self.k_line
            d0 = self.d - self.f / ku
            knots.append((d0, 0.0, "U", sigma))
            dt, ft = self._target(s)
            if s * (dt - d0) <= 1.0e-9 * self.dc:
                # The peak of that side is already behind: aim at the skeleton ahead.
                dt = s * (abs(d0) + self.dc)
                ft = s * c.value(abs(dt))[0]
            knots.append((dt, ft, "R", s))

        pd, pf = self.d, self.f
        for kd, kf, branch, side in knots:
            if s * (_d - kd) <= 0.0:
                if kd == pd:
                    return kf, self.k0, branch, side
                slope = (kf - pf) / (kd - pd)
                return pf + slope * (_d - pd), slope, branch, side
            pd, pf = kd, kf
        f, k, _ = c.value(abs(_d))
        return tail * f, k, "S", tail

    def force(self, _d):
        f, k, _, _ = self._eval(_d)
        return f, k

    def commit(self, _d):
        f, k, branch, side = self._eval(_d)
        if branch == "S":
            self.mode, self.sigma, self.A, self.k_line = "S", side, None, k
            self.xm[side] = max(self.xm[side], abs(_d))
        elif branch == "R":
            self.mode, self.sigma, self.A, self.k_line = "R", side, None, k
        elif branch == "U":
            if self.mode in ("S", "R"):
                self.A = (self.d, self.f, self.mode)
                self.k_line = k
            self.mode = "U"
        # "B" stays on the unloading line, "E" stays elastic.
        self.f = f
        self.d = float(_d)
        self.d_max = max(self.d_max, self.d)
        self.d_min = min(self.d_min, self.d)

    def snapshot(self):
        return (self.d, self.f, self.d_max, self.d_min, dict(self.xm), self.mode,
                self.sigma, self.k_line, self.A)

    def restore(self, _snap):
        (self.d, self.f, self.d_max, self.d_min, xm, self.mode,
         self.sigma, self.k_line, self.A) = _snap
        self.xm = dict(xm)


_STATE_CLASSES = {
    HYST_ORIGIN_SLIP: SpringState,
    HYST_SLIP: SlipState,
    HYST_BILINEAR: BilinearState,
    HYST_TAKEDA: TakedaState,
}


def make_state(_skel, _k0, _k_ref=None):
    """The state of a spring that follows skeleton _skel by its hysteresis rule."""
    return _STATE_CLASSES[_skel.hyst](_skel, _k0, _k_ref)
