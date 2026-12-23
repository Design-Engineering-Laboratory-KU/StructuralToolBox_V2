"""Ground acceleration records (.acc files).

A record is a text file:

    # comment
    NAME = El Centro 1940 NS
    DT   = 0.02          (s; omit for "time, acceleration" pairs)
    UNIT = gal           (gal = cm/s2, m/s2 or g; default gal)
    0.0  1.2  -3.4 ...   (any number of values per line, blank or comma separated)

Without DT every data line holds a time and an acceleration.
Accelerations are returned in m/s2.
"""

import os

import numpy as np

import common

UNIT_FACTORS = {
    "gal": 0.01,
    "cm/s2": 0.01,
    "cm/s/s": 0.01,
    "m/s2": 1.0,
    "m/s/s": 1.0,
    "g": common.GRAVITY,
}


class GroundMotion:
    """One component of ground acceleration, sampled at ``times`` [s], in m/s2."""

    def __init__(self, _times, _acc, _name="", _path=""):
        self.times = np.asarray(_times, dtype=np.float64)
        self.acc = np.asarray(_acc, dtype=np.float64)
        self.name = _name
        self.path = _path
        self.uniform_dt = None   # set for evenly sampled records
        if self.times.ndim != 1 or self.times.shape != self.acc.shape:
            raise ValueError("Ground motion needs one acceleration per time")
        if len(self.times) < 2:
            raise ValueError("Ground motion needs two or more samples")
        if np.any(np.diff(self.times) <= 0.0):
            raise ValueError("Ground motion times must increase")
        if not np.all(np.isfinite(self.acc)):
            raise ValueError("Ground motion has a non-numeric acceleration")

    @property
    def duration(self):
        if self.uniform_dt is not None:
            return self.uniform_dt * (len(self.times) - 1)
        return float(self.times[-1] - self.times[0])

    @property
    def dt(self):
        """Smallest sampling interval [s]."""
        if self.uniform_dt is not None:
            return self.uniform_dt
        return float(np.min(np.diff(self.times)))

    @property
    def peak(self):
        return float(np.max(np.abs(self.acc)))

    def sample(self, _times):
        """Acceleration at the given times, linear between samples, zero outside."""
        t = np.asarray(_times, dtype=np.float64) + self.times[0]
        return np.interp(t, self.times, self.acc, left=0.0, right=0.0)

    @staticmethod
    def from_samples(_dt, _acc, _name=""):
        acc = np.asarray(_acc, dtype=np.float64)
        if not float(_dt) > 0.0:
            raise ValueError("Ground motion DT must be positive")
        gm = GroundMotion(np.arange(len(acc)) * float(_dt), acc, _name)
        # Kept as given: differences of the time axis carry round-off.
        gm.uniform_dt = float(_dt)
        return gm


def read_ground_motion(_path):
    """Read an .acc file."""

    try:
        with open(_path, "r", encoding="utf-8-sig") as fh:
            lines = fh.read().splitlines()
    except (IOError, OSError) as ex:
        raise ValueError("Cannot read ground motion file {0}: {1}".format(_path, ex))
    except UnicodeDecodeError:
        raise ValueError("Ground motion file {0} is not UTF-8 text".format(_path))

    name = os.path.splitext(os.path.basename(_path))[0]
    dt = None
    unit = "gal"
    rows = []
    for no, raw in enumerate(lines, start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if "=" in line:
            key, _, value = line.partition("=")
            key = key.strip().upper()
            value = value.strip()
            if key == "DT":
                try:
                    dt = float(value)
                except ValueError:
                    raise ValueError("{0}:{1}: DT is not a number".format(_path, no))
            elif key == "UNIT":
                unit = value.lower().replace(" ", "")
            elif key == "NAME":
                name = value
            else:
                raise ValueError("{0}:{1}: unknown key {2}".format(_path, no, key))
            continue
        try:
            rows.append([float(v) for v in line.replace(",", " ").split()])
        except ValueError:
            raise ValueError("{0}:{1}: not a number: {2}".format(_path, no, line))

    if unit not in UNIT_FACTORS:
        raise ValueError(
            "{0}: unknown UNIT {1} (use gal, m/s2 or g)".format(_path, unit)
        )
    factor = UNIT_FACTORS[unit]

    try:
        if dt is not None:
            acc = np.array([v for row in rows for v in row], dtype=np.float64) * factor
            gm = GroundMotion.from_samples(dt, acc, name)
        else:
            if any(len(row) != 2 for row in rows):
                raise ValueError(
                    "without DT every line must hold a time and an acceleration"
                )
            arr = np.array(rows, dtype=np.float64).reshape(-1, 2)
            gm = GroundMotion(arr[:, 0], arr[:, 1] * factor, name)
    except ValueError as ex:
        raise ValueError("{0}: {1}".format(_path, ex))
    gm.path = _path
    return gm
