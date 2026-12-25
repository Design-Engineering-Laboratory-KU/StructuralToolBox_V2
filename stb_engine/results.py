"""Readers for solved results, for scripts and the check modules.

``e.forces`` holds section forces: rows 0-5 are N, Qy, Qz, Mx, My, Mz at the i
end, rows 6-11 the same at the j end, rows 12-13 My and Mz at mid-span, one
column per load case (N, N*m; tension positive). One sign convention runs
along the member, so the i and j rows of an unloaded member are equal. They
are not the forces a node applies to the member; use
``member_end_forces_global`` for those.
"""

import numpy as np


def _solver_signs(e):
    from classes.solve import _FORCE_SIGN_FLAT, _FORCE_SIGN_VERT

    vertical = bool(e.isVxZ) and e.pln.vx.v[2] > 0
    return _FORCE_SIGN_VERT if vertical else _FORCE_SIGN_FLAT


def member_end_forces_local(e):
    """Forces the nodes apply to the member ends, in member axes.

    Returns a (12, load cases) array: Fx, Fy, Fz, Mx, My, Mz at the i end, then
    at the j end (N, N*m).
    """

    forces = np.asarray(e.forces, dtype=np.float64)[:12, :]
    return forces * _solver_signs(e)[:, None]


def member_end_forces_global(e):
    """Forces the nodes apply to the member ends, in global axes (same layout)."""

    return np.asarray(e.tm, dtype=np.float64).T @ member_end_forces_local(e)


def support_reaction(node, load_case_index):
    """Reaction of a supported node as (Rx, Ry, Rz, Mx, My, Mz) in N and N*m."""

    return tuple(float(v) for v in node.reacts[load_case_index, :6])


def shell_resultants(shell, load_case_index):
    """Stress resultants of a shell element (SHEL) at its centre, in its local axes.

    Returns (Nx, Ny, Nxy, Mx, My, Mxy, Qx, Qy): N and Q in N/m, M in N*m/m.
    Mx bends the local x direction; positive = tension on the top (+z) face.
    """

    return tuple(float(v) for v in shell.forces[:8, load_case_index])


def membrane_shear_flow(membrane, load_case_index):
    """In-plane shear of a diaphragm triangle (DMEM) in N/m, in its local axes."""

    return float(membrane.mforces[2, load_case_index])
