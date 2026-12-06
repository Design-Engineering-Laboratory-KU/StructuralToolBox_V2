"""Beam spans for the deflection check: support to support, not element by element.

A beam that joists or posts split into several elements is put back together:
elements of one member class that share a node, have the same section and lie
on one straight line form a chain. Along the chain a node is a support when
the rest of the structure pushes the chain upward there under the long-term
load case (a column, a wall, or a girder below it).

* Span: between neighbouring supports. Its deflection is the displacement of a
  point of the chain measured from the straight line through the displaced
  supports. Between nodes the element's own bending is added.
* Cantilever: from the last support to a chain end that is not a support. Its
  deflection is the tip displacement relative to the support, and the limit is
  taken on twice its length.

Units are the solver's (N, m).
"""

from dataclasses import dataclass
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

    @property
    def limit_length(self):
        """Length the limit L/n is taken on."""

        return 2.0 * self.length if self.cantilever else self.length


def build_beam_spans(mdl, member_classes, support_clc, inertia_factor=None) -> Dict[int, BeamSpan]:
    """Return {element id: its span} for the beam member classes.

    support_clc is the index of the load case that decides which nodes are
    supports. inertia_factor(member_class) scales the moment of inertia used
    for the bending of an element between its nodes (default 1.0).
    """

    spans = {}
    for member_class in member_classes:
        if member_class.kind != "beam":
            continue
        elements = []
        for element_id in member_class.element_ids:
            e = mdl.FindElemFromEid(element_id)
            if e != -1 and getattr(e, "forces", None) is not None and e.n0.disps is not None and e.n1.disps is not None:
                elements.append(e)
        factor = inertia_factor(member_class) if inertia_factor is not None else 1.0
        for chain in _chains(elements):
            for span in _chain_spans(member_class.name, chain, support_clc, factor):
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


def _supports(chain, clc):
    forces = _upward_forces(chain, clc)
    largest = max(forces)
    threshold = max(MIN_SUPPORT_FORCE, SUPPORT_FORCE_FRACTION * largest)
    supports = [i for i, force in enumerate(forces) if force >= threshold]
    # Nothing holds the chain up (an unloaded case): take its ends.
    return supports or [0, len(chain)]


def _transverse(vectors, axis):
    """Length of each row's part perpendicular to axis; vectors is (3, load cases)."""

    along = axis @ vectors
    squared = np.sum(vectors * vectors, axis=0) - along * along
    return np.sqrt(np.maximum(squared, 0.0))


def _chain_spans(member_class, chain, clc, inertia_factor):
    nodes = [chain[0][1]] + [end for _e, _start, end in chain]
    stations = [0.0]
    for e, _start, _end in chain:
        stations.append(stations[-1] + float(e.len))
    displacements = [np.asarray(n.disps, dtype=np.float64)[:3, :] for n in nodes]
    load_cases = displacements[0].shape[1]
    own = [
        np.array([
            element_bending_deflection(e, lc, e.sec.Iy * inertia_factor, e.sec.Iz * inertia_factor)
            for lc in range(load_cases)
        ])
        for e, _start, _end in chain
    ]
    supports = _supports(chain, clc)

    def axis_between(i, j):
        vector = np.array([nodes[j].x - nodes[i].x, nodes[j].y - nodes[i].y, nodes[j].z - nodes[i].z])
        return vector / max(float(np.linalg.norm(vector)), MIN_LENGTH)

    def make(first, last, cantilever, relative):
        """relative(i) -> transverse displacement of node i from the reference line, per load case."""

        at_nodes = [relative(i) for i in range(first, last + 1)]
        worst = np.zeros(load_cases)
        for offset, own_bending in enumerate(own[first:last]):
            worst = np.maximum(worst, at_nodes[offset])
            worst = np.maximum(worst, at_nodes[offset + 1])
            # Mid-element: the nodal line at its middle plus the element's own sag.
            worst = np.maximum(worst, 0.5 * (at_nodes[offset] + at_nodes[offset + 1]) + own_bending)
        return BeamSpan(
            member_class=member_class,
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

        spans.append(make(first, last, True, relative))
    return spans
