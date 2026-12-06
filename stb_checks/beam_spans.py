"""Beam spans for the deflection check: support to support, not element by element.

A beam that joists or posts split into several elements is put back together:
elements of one member class that share a node, have the same section and lie
on one straight line form a chain. Along the chain a node is a support when
the rest of the structure pushes the chain upward there under the long-term
load case (a column, a wall, or a girder below it).

* Span: between neighbouring supports. Its deflection is the displacement of a
  point of the chain measured from the straight line through the displaced
  supports. Between nodes the element's own bending is added.
* Cantilever: from the last support to a chain end that is not a support. The
  limit is taken on twice its length. Its deflection is the displacement
  relative to the support ("support"), or the tip deflection measured from
  the tangent at the support ("tangent"): on a short overhang most of the tip
  movement is the back span turning the support, not the overhang bending.
  The tangent value is the overhang's own bending, integrated from the
  moments of its elements, so it does not depend on the rotation of a node
  (which says nothing at a pinned joint).
  Overhangs shorter than a given length can be left unchecked.

A chain end is a support when something holds it up, and also when other
members or a restraint meet it and it is not pushed down: a lightly loaded
end bearing is still a bearing. A free end, or an end another beam loads
from above, is the tip of a cantilever.

Member classes named together as a group form one beam, so a girder with a
pinned splice (a Gerber beam) is judged over its real span.

Units are the solver's (N, m).
"""

from dataclasses import dataclass
from fnmatch import fnmatchcase
import math
from typing import Dict, Tuple

import numpy as np

from stb_checks.wood_standard import element_bending_deflection
from stb_engine.results import member_end_forces_global

# Two elements continue each other when the angle between them is below this.
STRAIGHT_COSINE = math.cos(math.radians(1.0))
# A node counts as a support when it pushes the chain up with at least this
# share of the chain's largest support force; smaller forces come from members
# that merely touch the beam.
SUPPORT_FORCE_FRACTION = 0.05
MIN_SUPPORT_FORCE = 1.0
MIN_LENGTH = 1.0e-9


@dataclass(frozen=True)
class BeamSpan:
    member_class: str
    element_ids: Tuple[int, ...]
    node_ids: Tuple[int, ...]       # from one support to the other (or to the tip)
    length: float                   # support to support, or the overhang
    cantilever: bool
    deflections: Tuple[float, ...]  # largest deflection, one value per load case index
    checked: bool = True            # False: a cantilever below the minimum length
    member_classes: Tuple[str, ...] = ()

    @property
    def limit_length(self):
        """Length the limit L/n is taken on."""

        return 2.0 * self.length if self.cantilever else self.length


def build_beam_spans(mdl, member_classes, support_clc, inertia_factor=None, groups=(),
                     cantilever_reference="support", min_cantilever=0.0, free_nodes=None) -> Dict[int, BeamSpan]:
    """Return {element id: its span} for the beam member classes.

    support_clc is the index of the load case that decides which nodes are
    supports. inertia_factor(member_class) scales the moment of inertia used
    for the bending of an element between its nodes (default 1.0). groups are
    tuples of member class names or patterns whose elements chain together.
    min_cantilever is in metres. free_nodes holds id(node) of the nodes that
    nothing else meets; None treats every chain end by its force alone.
    """

    beams = [c for c in member_classes if c.kind == "beam"]
    units = []
    grouped = set()
    for group in groups:
        members = [c for c in beams if c.name not in grouped
                   and any(c.name == name or fnmatchcase(c.name, name) for name in group)]
        if len(members) > 1:
            units.append(members)
            grouped.update(c.name for c in members)
    units.extend([c] for c in beams if c.name not in grouped)

    spans = {}
    for unit in units:
        elements = []
        owner = {}
        factors = {}
        for member_class in unit:
            factor = inertia_factor(member_class) if inertia_factor is not None else 1.0
            for element_id in member_class.element_ids:
                e = mdl.FindElemFromEid(element_id)
                if e != -1 and getattr(e, "forces", None) is not None and e.n0.disps is not None and e.n1.disps is not None:
                    elements.append(e)
                    owner[id(e)] = member_class.name
                    factors[id(e)] = factor
        for chain in _chains(elements):
            for span in _chain_spans(
                owner, chain, support_clc, factors, cantilever_reference, min_cantilever, free_nodes
            ):
                for element_id in span.element_ids:
                    spans[element_id] = span
    return spans


# --- chains ------------------------------------------------------------------


def _direction(e, node):
    """Unit vector along the element, pointing away from node."""

    other = e.n1 if node is e.n0 else e.n0
    vector = np.array([other.x - node.x, other.y - node.y, other.z - node.z], dtype=np.float64)
    return vector / max(float(np.linalg.norm(vector)), MIN_LENGTH)


def _continuations(elements):
    """{(id(element), id(node)): the element that continues it past that node}."""

    at_node = {}
    for e in elements:
        for node in (e.n0, e.n1):
            at_node.setdefault(id(node), []).append((e, node))

    links = {}
    for members in at_node.values():
        candidates = []
        for i, (a, node) in enumerate(members):
            for b, _node in members[i + 1:]:
                if a.sec is not b.sec:
                    continue
                cosine = float(np.dot(_direction(a, node), _direction(b, node)))
                if cosine < -STRAIGHT_COSINE:
                    candidates.append((cosine, a, b, node))
        # The straightest pair first, so a crossing keeps each beam with itself.
        for _cosine, a, b, node in sorted(candidates, key=lambda c: c[0]):
            if (id(a), id(node)) in links or (id(b), id(node)) in links:
                continue
            links[(id(a), id(node))] = b
            links[(id(b), id(node))] = a
    return links


def _chains(elements):
    """Lists of (element, start node, end node), ordered along each straight run."""

    links = _continuations(elements)
    seen = set()
    chains = []
    for first in elements:
        if id(first) in seen:
            continue
        # Walk back to the start of the run, then forward to its end.
        e, node = first, first.n0
        visited = {id(e)}
        while (id(e), id(node)) in links:
            previous = links[(id(e), id(node))]
            if id(previous) in visited:
                break                    # a closed ring: start anywhere
            visited.add(id(previous))
            node = previous.n1 if previous.n0 is node else previous.n0
            e = previous
        chain = []
        start = node
        while e is not None and id(e) not in seen:
            end = e.n1 if e.n0 is start else e.n0
            chain.append((e, start, end))
            seen.add(id(e))
            e = links.get((id(e), id(end)))
            start = end
        chains.append(chain)
    return chains


# --- spans -------------------------------------------------------------------


def _upward_forces(chain, clc):
    """Vertical force each chain node applies to the chain (N, up positive)."""

    forces = [0.0] * (len(chain) + 1)
    for index, (e, start, _end) in enumerate(chain):
        end_forces = member_end_forces_global(e)[:, clc]
        at_i, at_j = float(end_forces[2]), float(end_forces[8])
        if start is e.n0:
            forces[index] += at_i
            forces[index + 1] += at_j
        else:
            forces[index] += at_j
            forces[index + 1] += at_i
    return forces


def _supports(chain, clc, free_nodes=None):
    forces = _upward_forces(chain, clc)
    largest = max(forces)
    threshold = max(MIN_SUPPORT_FORCE, SUPPORT_FORCE_FRACTION * largest)
    supports = [i for i, force in enumerate(forces) if force >= threshold]
    if free_nodes is not None:
        # An end that other members meet and that is not pushed down bears on them,
        # however small its share of the load.
        nodes = [chain[0][1]] + [end for _e, _start, end in chain]
        for index in (0, len(chain)):
            if index not in supports and id(nodes[index]) not in free_nodes and forces[index] > -threshold:
                supports.append(index)
        supports.sort()
    # Nothing holds the chain up (an unloaded case): take its ends.
    return supports or [0, len(chain)]


def _tip_deflection_from_tangent(chain, first, last, tip, stations, factors, load_cases):
    """Deflection of a cantilever's tip from the tangent at its support, per load case.

    The integral of curvature times the distance to the tip, over the elements
    between support and tip. Each element's moment diagram is the parabola
    through its end and middle values, so Simpson's rule is exact.
    """

    total_y = np.zeros(load_cases)
    total_z = np.zeros(load_cases)
    for index in range(first, last):
        e, start, _end = chain[index]
        forces = np.asarray(e.forces, dtype=np.float64)
        length = stations[index + 1] - stations[index]
        middle = 0.5 * (stations[index] + stations[index + 1])
        at_start, at_end = (4, 10) if start is e.n0 else (10, 4)
        arms = [abs(stations[tip] - s) for s in (stations[index], middle, stations[index + 1])]
        for rows, inertia, total in (
            ((at_start, 12, at_end), e.sec.Iy, total_y),
            ((at_start + 1, 13, at_end + 1), e.sec.Iz, total_z),
        ):
            rigidity = e.sec.mat.E * inertia * factors[id(e)]
            total += length / 6.0 * (
                forces[rows[0]] * arms[0] + 4.0 * forces[rows[1]] * arms[1] + forces[rows[2]] * arms[2]
            ) / rigidity
    return np.hypot(total_y, total_z)


def _transverse(vectors, axis):
    """Length of each row's part perpendicular to axis; vectors is (3, load cases)."""

    along = axis @ vectors
    squared = np.sum(vectors * vectors, axis=0) - along * along
    return np.sqrt(np.maximum(squared, 0.0))


def _chain_spans(owner, chain, clc, factors, cantilever_reference="support", min_cantilever=0.0, free_nodes=None):
    """owner and factors map id(element) to its member class name and inertia factor."""

    nodes = [chain[0][1]] + [end for _e, _start, end in chain]
    stations = [0.0]
    for e, _start, _end in chain:
        stations.append(stations[-1] + float(e.len))
    displacements = [np.asarray(n.disps, dtype=np.float64)[:3, :] for n in nodes]
    load_cases = displacements[0].shape[1]
    own = [
        np.array([
            element_bending_deflection(e, lc, e.sec.Iy * factors[id(e)], e.sec.Iz * factors[id(e)])
            for lc in range(load_cases)
        ])
        for e, _start, _end in chain
    ]
    supports = _supports(chain, clc, free_nodes)

    def axis_between(i, j):
        vector = np.array([nodes[j].x - nodes[i].x, nodes[j].y - nodes[i].y, nodes[j].z - nodes[i].z])
        return vector / max(float(np.linalg.norm(vector)), MIN_LENGTH)

    def make(first, last, cantilever, relative, checked=True, deflections=None):
        """relative(i) -> transverse displacement of node i from the reference line, per load case."""

        worst = np.zeros(load_cases) if deflections is None else deflections
        at_nodes = [relative(i) for i in range(first, last + 1)] if deflections is None else []
        for offset, own_bending in enumerate(own[first:last] if deflections is None else ()):
            worst = np.maximum(worst, at_nodes[offset])
            worst = np.maximum(worst, at_nodes[offset + 1])
            # Mid-element: the nodal line at its middle plus the element's own sag.
            worst = np.maximum(worst, 0.5 * (at_nodes[offset] + at_nodes[offset + 1]) + own_bending)
        classes = tuple(dict.fromkeys(owner[id(e)] for e, _s, _e in chain[first:last]))
        return BeamSpan(
            member_class=" + ".join(classes),
            member_classes=classes,
            checked=checked,
            element_ids=tuple(int(e.id) for e, _s, _e in chain[first:last]),
            node_ids=tuple(int(n.id) for n in nodes[first:last + 1]),
            length=stations[last] - stations[first],
            cantilever=cantilever,
            deflections=tuple(float(v) for v in worst),
        )

    spans = []
    for a, b in zip(supports, supports[1:]):
        axis = axis_between(a, b)
        length = max(stations[b] - stations[a], MIN_LENGTH)

        def relative(i, a=a, b=b, axis=axis, length=length):
            r = (stations[i] - stations[a]) / length
            return _transverse(displacements[i] - ((1.0 - r) * displacements[a] + r * displacements[b]), axis)

        spans.append(make(a, b, False, relative))

    for tip, support in ((0, supports[0]), (len(chain), supports[-1])):
        if tip == support:
            continue
        first, last = min(tip, support), max(tip, support)
        axis = axis_between(first, last)

        def relative(i, support=support, axis=axis):
            return _transverse(displacements[i] - displacements[support], axis)

        from_tangent = None
        if cantilever_reference == "tangent":
            from_tangent = _tip_deflection_from_tangent(chain, first, last, tip, stations, factors, load_cases)
        long_enough = stations[last] - stations[first] >= min_cantilever - MIN_LENGTH
        spans.append(make(first, last, True, relative, checked=long_enough, deflections=from_tangent))
    return spans
